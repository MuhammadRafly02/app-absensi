import base64
import csv
import io
import json
import os
import secrets
import sqlite3
from datetime import timedelta

import qrcode
from flask import Blueprint, Response, g, request, send_file
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from werkzeug.security import generate_password_hash

import config
import facedb
import photostore
import selfiestore
from core import (GPS_FLAG_LABELS, ApiError, approved_leave_on, audit, auth_required, body, check_login_identifiers,
                  daterange, get_settings, get_shift, month_range, normalize_photo, notify, now, now_iso, ok,
                  parse_date, parse_dt, public_user, qr_payload, read_upload, require_fields, save_data_url, setting,
                  shift_for)
from dataset_sync import clean_text, normalize_id, remove_employee, remove_photo, save_photo, upsert_employee
from db import DEFAULT_SETTINGS, get_db, one, rows
from recap import STATUS_LABELS, attendance_on, day_status, leave_balance

bp = Blueprint("admin", __name__, url_prefix="/api")


def _team_filter(alias="u"):
    if g.user["role"] == "atasan":
        return f" AND {alias}.supervisor_id=?", [g.user["id"]]
    return "", []


# ---------------------------------------------------------------- dashboard
@bp.get("/admin/dashboard")
@auth_required("atasan", "admin")
def dashboard():
    db = get_db()
    d = parse_date(request.args["date"]) if request.args.get("date") else now().date()
    extra, params = _team_filter()
    users = rows(db.execute(
        f"SELECT * FROM users u WHERE active=1 AND role!='admin' {extra} ORDER BY name", params))
    counts = {k: 0 for k in ("hadir", "terlambat", "cuti", "izin", "sakit", "libur", "alpha", "belum_absen",
                             "terjadwal", "tidak_terdaftar")}
    people = []
    for u in users:
        att = attendance_on(u["id"], d)
        sh = shift_for(u, d)
        st = day_status(u, d, att=att or {}, shift=sh)
        counts[st] = counts.get(st, 0) + 1
        people.append({
            "user": public_user(u), "status": st, "status_label": STATUS_LABELS.get(st, st), "shift": sh,
            "attendance": att, "flag_labels": [GPS_FLAG_LABELS.get(f, f) for f in (att or {}).get("flags", [])],
        })
    pend = {}
    for k, t in (("leave", "leave_requests"), ("overtime", "overtime_requests"), ("correction", "correction_requests")):
        ex, pr = _team_filter("emp")
        pend[k] = db.execute(f"SELECT COUNT(*) FROM {t} r JOIN users emp ON emp.id=r.user_id WHERE r.status='pending' {ex}",
                             pr).fetchone()[0]
    # tren 7 hari terakhir
    trend = []
    for i in range(6, -1, -1):
        day = d - timedelta(days=i)
        ex, pr = _team_filter()
        r = db.execute(f"""SELECT SUM(a.status='hadir'), SUM(a.status='terlambat') FROM attendance a
                           JOIN users u ON u.id=a.user_id WHERE a.work_date=? AND a.clock_in IS NOT NULL {ex}""",
                       [day.isoformat(), *pr]).fetchone()
        trend.append({"date": day.isoformat(), "hadir": r[0] or 0, "terlambat": r[1] or 0})
    return ok({"date": d.isoformat(), "server_time": now_iso(), "counts": counts, "total": len(users),
               "people": people, "pending": pend, "trend": trend,
               "location_configured": setting("location_configured", "0") == "1"})


@bp.get("/admin/attendance")
@auth_required("atasan", "admin")
def attendance_list():
    db = get_db()
    extra, params = _team_filter()
    where, p = ["1=1"], []
    if request.args.get("date"):
        where.append("a.work_date=?")
        p.append(request.args["date"])
    if request.args.get("month"):
        s, e = month_range(request.args["month"])
        where.append("a.work_date BETWEEN ? AND ?")
        p += [s.isoformat(), e.isoformat()]
    if request.args.get("user_id"):
        where.append("a.user_id=?")
        p.append(request.args["user_id"])
    if request.args.get("flagged") == "1":
        where.append("a.flags!='[]'")
    data = rows(db.execute(
        f"""SELECT a.*, u.name, u.nip, u.face_ref_path, s.name AS shift_name, l.name AS location_name
            FROM attendance a JOIN users u ON u.id=a.user_id LEFT JOIN shifts s ON s.id=a.shift_id
            LEFT JOIN locations l ON l.id=a.location_id
            WHERE {' AND '.join(where)} {extra} ORDER BY a.work_date DESC, a.clock_in DESC LIMIT 500""",
        [*p, *params]))
    for a in data:
        a["flags"] = json.loads(a["flags"] or "[]")
        a["flag_labels"] = [GPS_FLAG_LABELS.get(f, f) for f in a["flags"]]
    return ok(data)


# ---------------------------------------------------------------- riwayat absensi (admin)
HISTORY_SKIP = {"tidak_terdaftar", "terjadwal", "libur"}
HISTORY_COLUMNS = [
    ("id_absensi", "ID Absensi"), ("id_pegawai", "ID Pegawai"), ("nama_pegawai", "Nama Pegawai"),
    ("departemen", "Departemen"), ("jabatan", "Jabatan"), ("tanggal", "Tanggal"), ("jam_masuk", "Jam Masuk"),
    ("jam_keluar", "Jam Keluar"), ("status_kehadiran", "Status Kehadiran"), ("terlambat_menit", "Terlambat (menit)"),
    ("keterangan", "Keterangan"),
]
SUMMARY_KEYS = ("hadir", "terlambat", "cuti", "izin", "sakit", "belum_absen", "alpha")


def _hhmm(iso):
    return parse_dt(iso).strftime("%H:%M") if iso else ""


def _history(args):
    """Riwayat kehadiran semua pegawai per hari pada rentang tanggal (maks. 93 hari)."""
    today = now().date()
    try:
        end = parse_date(args["end"]) if args.get("end") else today
        start = parse_date(args["start"]) if args.get("start") else end - timedelta(days=6)
    except ValueError:
        raise ApiError("Format tanggal tidak valid (gunakan YYYY-MM-DD)")
    if start > end:
        raise ApiError("Tanggal mulai tidak boleh setelah tanggal akhir")
    if (end - start).days > 92:
        raise ApiError("Rentang riwayat maksimal 93 hari")
    q = clean_text(args.get("q")).lower()
    dept = clean_text(args.get("department"))
    db = get_db()
    users = rows(db.execute("SELECT * FROM users WHERE role!='admin' ORDER BY name"))
    departments = sorted({clean_text(u["unit"]) for u in users if clean_text(u["unit"])})
    out, per_emp = [], []
    for u in users:
        if dept and clean_text(u["unit"]) != dept:
            continue
        if q and q not in f"{u['nip']} {u['name']}".lower():
            continue
        atts = {a["work_date"]: a for a in rows(db.execute(
            "SELECT * FROM attendance WHERE user_id=? AND work_date BETWEEN ? AND ?",
            (u["id"], start.isoformat(), end.isoformat())))}
        counts = dict.fromkeys(SUMMARY_KEYS, 0)
        for d in daterange(start, end):
            a = atts.get(d.isoformat())
            if not a and not u["active"]:
                continue
            sh = get_shift(a["shift_id"]) if a and a.get("shift_id") else shift_for(u, d)
            st = day_status(u, d, att=a or {}, shift=sh, today=today)
            if st in HISTORY_SKIP and not (a and a.get("clock_in")):
                continue
            notes = []
            if a:
                if a.get("note"):
                    notes.append(a["note"])
                notes += [GPS_FLAG_LABELS.get(f, f) for f in json.loads(a["flags"] or "[]")]
            elif st in ("cuti", "izin", "sakit"):
                lv = approved_leave_on(u["id"], d)
                if lv:
                    notes.append(lv["reason"])
            if st in counts:
                counts[st] += 1
            out.append({
                "id_absensi": a["id"] if a else None, "id_pegawai": u["nip"], "nama_pegawai": u["name"],
                "departemen": clean_text(u["unit"]), "jabatan": clean_text(u["position"]), "tanggal": d.isoformat(),
                "jam_masuk": _hhmm(a.get("clock_in")) if a else "", "jam_keluar": _hhmm(a.get("clock_out")) if a else "",
                "status": st, "status_kehadiran": STATUS_LABELS.get(st, st),
                "terlambat_menit": a["late_minutes"] if a else 0, "keterangan": "; ".join(notes),
            })
        per_emp.append({"id_pegawai": u["nip"], "nama_pegawai": u["name"], "departemen": clean_text(u["unit"]), **counts})
    out.sort(key=lambda r: r["nama_pegawai"])
    out.sort(key=lambda r: r["tanggal"], reverse=True)
    total = {k: sum(e[k] for e in per_emp) for k in SUMMARY_KEYS}
    return {"start": start.isoformat(), "end": end.isoformat(), "rows": out, "summary": total,
            "per_employee": per_emp, "departments": departments}


@bp.get("/admin/history")
@auth_required("admin")
def history_list():
    return ok(_history(request.args))


@bp.get("/admin/history/export.<fmt>")
@auth_required("admin")
def history_export(fmt):
    if fmt not in ("xlsx", "csv"):
        raise ApiError("Format tidak didukung", 404)
    h = _history(request.args)
    audit("ekspor_riwayat", "attendance", None, after={"start": h["start"], "end": h["end"], "format": fmt,
                                                       "rows": len(h["rows"])})
    get_db().commit()
    name = f"riwayat_absensi_{h['start']}_{h['end']}"
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow([c[0] for c in HISTORY_COLUMNS])
        for r in h["rows"]:
            w.writerow(["" if r[k] is None else r[k] for k, _ in HISTORY_COLUMNS])
        return Response("\ufeff" + buf.getvalue(), mimetype="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})
    return send_file(_history_workbook(h), as_attachment=True, download_name=f"{name}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def _history_workbook(h):
    wb = Workbook()
    ws = wb.active
    ws.title = "Riwayat Absensi"
    head_fill, head_font = PatternFill("solid", fgColor="0F2A44"), Font(bold=True, color="FFFFFF")

    def sheet(ws, headers, data):
        ws.append(headers)
        for c in ws[1]:
            c.fill, c.font, c.alignment = head_fill, head_font, Alignment(horizontal="center", wrap_text=True)
        for row in data:
            ws.append(row)
        for i, hd in enumerate(headers, 1):
            width = max([len(str(hd))] + [len(str(r[i - 1])) for r in data]) + 3
            ws.column_dimensions[get_column_letter(i)].width = min(max(width, 10), 50)
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions

    sheet(ws, [c[0] for c in HISTORY_COLUMNS],
          [["" if r[k] is None else r[k] for k, _ in HISTORY_COLUMNS] for r in h["rows"]])
    labels = ["Hadir", "Terlambat", "Cuti", "Izin", "Sakit", "Belum Absen", "Tanpa Keterangan"]
    sheet(wb.create_sheet("Ringkasan"), ["id_pegawai", "nama_pegawai", "departemen", *labels],
          [[e["id_pegawai"], e["nama_pegawai"], e["departemen"], *[e[k] for k in SUMMARY_KEYS]]
           for e in h["per_employee"]])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


# ---------------------------------------------------------------- pegawai
USER_EDITABLE = ("nip", "username", "email", "name", "role", "phone", "position", "unit", "supervisor_id",
                 "default_shift_id", "location_id", "base_salary", "leave_quota", "active")


@bp.get("/admin/users")
@auth_required("atasan", "admin")
def users_list():
    extra, params = _team_filter()
    data = rows(get_db().execute(
        f"""SELECT u.*, s.name AS supervisor_name, sh.name AS shift_name, l.name AS location_name
            FROM users u LEFT JOIN users s ON s.id=u.supervisor_id LEFT JOIN shifts sh ON sh.id=u.default_shift_id
            LEFT JOIN locations l ON l.id=u.location_id WHERE 1=1 {extra} ORDER BY u.role, u.name""", params))
    out = []
    for u in data:
        pu = public_user(u)
        pu.update(supervisor_name=u["supervisor_name"], shift_name=u["shift_name"], location_name=u["location_name"],
                  leave_balance=leave_balance(u)["remaining"])
        out.append(pu)
    return ok(out)


def _clean_user(d):
    out = {k: d.get(k) for k in USER_EDITABLE if k in d}
    for k in ("supervisor_id", "default_shift_id", "location_id"):
        if k in out:
            out[k] = int(out[k]) if out[k] not in (None, "", "null") else None
    for k in ("base_salary", "leave_quota", "active"):
        if k in out and out[k] not in (None, ""):
            out[k] = int(out[k])
    if "role" in out and out["role"] not in ("satpam", "atasan", "admin"):
        raise ApiError("Peran tidak valid")
    for k in ("username", "email", "nip"):
        if out.get(k):
            out[k] = out[k].strip()
    if out.get("nip"):
        out["nip"] = normalize_id(out["nip"])
    if out.get("name"):
        out["name"] = clean_text(out["name"])
    if out.get("username"):
        out["username"] = out["username"].lower()
    if out.get("email"):
        out["email"] = out["email"].lower()
    elif "email" in out:
        out["email"] = None
    return out


@bp.post("/admin/users")
@auth_required("admin")
def users_create():
    d = body()
    d["nip"] = normalize_id(d.get("nip"))
    d["name"] = clean_text(d.get("name"))
    if not d.get("username"):
        d["username"] = d["nip"].lower()  # ID pegawai dipakai sebagai username bila tidak diisi
    d.setdefault("role", "satpam")
    require_fields(d, "nip", "username", "name", "role", "password")
    if len(d["password"]) < 8:
        raise ApiError("Password minimal 8 karakter")
    pin = str(d.get("pin") or "")
    if pin and (not pin.isdigit() or len(pin) != 6):
        raise ApiError("PIN harus 6 digit angka")
    u = _clean_user(d)
    u.update(password_hash=generate_password_hash(d["password"]),
             pin_hash=generate_password_hash(pin) if pin else None, created_at=now_iso())
    db = get_db()
    if db.execute("SELECT 1 FROM users WHERE upper(nip)=?", (u["nip"],)).fetchone():
        raise ApiError(f"ID pegawai {u['nip']} sudah terdaftar", 409)
    check_login_identifiers(db, None, u.get("username"), u.get("email"), u.get("nip"))
    try:
        cur = db.execute(f"INSERT INTO users({', '.join(u)}) VALUES ({', '.join('?' * len(u))})", list(u.values()))
    except Exception as e:
        raise ApiError("NIP / username / email sudah digunakan" if "UNIQUE" in str(e) else str(e))
    audit("tambah_pegawai", "users", cur.lastrowid, after=u)
    db.commit()
    return ok({"id": cur.lastrowid, "dataset": sync_dataset(cur.lastrowid)})


def sync_dataset(uid, old_nip=None, photo=None):
    """Cerminkan data pegawai (termasuk status pendaftaran wajah) ke dataset/pegawai.xlsx. Kegagalan
    (mis. file sedang dibuka di Excel) tidak membatalkan penyimpanan pegawai di database."""
    db = get_db()
    u = one(db.execute("SELECT * FROM users WHERE id=?", (uid,)))
    if u["role"] == "admin":  # akun admin bukan pegawai: tidak dicatat di dataset/pegawai.xlsx
        return {"synced": True, "action": "dilewati (akun admin)"}
    samples = facedb.counts(db).get(uid, 0)
    try:
        act = upsert_employee(u["nip"], u["name"], u["unit"], u["position"], "aktif" if u["active"] else "nonaktif",
                              photo, old_id=old_nip,
                              face_status=f"terdaftar ({samples} sampel)" if samples else "belum terdaftar")
        return {"synced": True, "action": act}
    except Exception as e:
        return {"synced": False, "error": f"Dataset Excel belum terbarui: {e}"}


@bp.put("/admin/users/<int:uid>")
@auth_required("admin")
def users_update(uid):
    db = get_db()
    before = one(db.execute("SELECT * FROM users WHERE id=?", (uid,)))
    if not before:
        raise ApiError("Pegawai tidak ditemukan", 404)
    d = body()
    u = _clean_user(d)
    if uid == g.user["id"] and (u.get("role", "admin") != "admin" or u.get("active", 1) == 0):
        raise ApiError("Tidak dapat menurunkan peran / menonaktifkan akun sendiri")
    if d.get("password"):
        if len(d["password"]) < 8:
            raise ApiError("Password minimal 8 karakter")
        u["password_hash"] = generate_password_hash(d["password"])
    if d.get("pin"):
        pin = str(d["pin"])
        if not pin.isdigit() or len(pin) != 6:
            raise ApiError("PIN harus 6 digit angka")
        u["pin_hash"] = generate_password_hash(pin)
    if not u:
        return ok()
    if u.get("supervisor_id"):
        sup = one(db.execute("SELECT role, active FROM users WHERE id=?", (u["supervisor_id"],)))
        if not sup or sup["role"] not in ("atasan", "admin") or not sup["active"] or u["supervisor_id"] == uid:
            raise ApiError("Atasan harus berupa akun atasan/admin aktif lain")
    if u.get("default_shift_id") and not get_shift(u["default_shift_id"]):
        raise ApiError("Shift tidak ditemukan")
    check_login_identifiers(db, uid, u.get("username"), u.get("email"),
                            u["nip"] if u.get("nip") and u["nip"].lower() != before["nip"].lower() else None)
    try:
        db.execute(f"UPDATE users SET {', '.join(k + '=?' for k in u)} WHERE id=?", (*u.values(), uid))
    except Exception as e:
        raise ApiError("NIP / username / email sudah digunakan" if "UNIQUE" in str(e) else str(e))
    if u.get("active") == 0:
        db.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
    audit("ubah_pegawai", "users", uid, before=public_user(before), after=u)
    db.commit()
    return ok({"dataset": sync_dataset(uid, before["nip"])})


@bp.post("/admin/dataset/sync")
@auth_required("admin")
def dataset_sync_all():
    """Sinkronkan semua pegawai ke dataset/pegawai.xlsx dan database foto: baris yang belum ada ditambahkan (tanpa
    duplikat, berdasarkan ID), foto referensi di aplikasi yang belum ada di database foto diimpor, lalu gambar
    di Excel dibangun ulang dari database foto."""
    db = get_db()
    imported = failed = 0
    people = rows(db.execute("SELECT * FROM users WHERE role!='admin' ORDER BY name"))
    have = photostore.ids()
    for u in people:
        photo_rel = None
        if u["face_ref_path"] and photostore.key(u["nip"]) not in have:
            ref = read_upload(u["face_ref_path"])
            if ref:
                try:
                    photo_rel = save_photo(u["nip"], normalize_photo(ref), u["name"],
                                           facedb.counts(db).get(u["id"], 0), "impor dari aplikasi", now_iso())
                    imported += 1
                except Exception:
                    failed += 1
        res = sync_dataset(u["id"], photo=photo_rel)
        failed += 0 if res.get("synced") else 1
    audit("sinkron_dataset", "dataset", None, after={"pegawai": len(people), "foto_diimpor": imported, "gagal": failed})
    db.commit()
    return ok({"employees": len(people), "photos_imported": imported, "failed": failed,
               "photo_db": os.path.basename(photostore.db_path())})


@bp.post("/admin/users/<int:uid>/reset-device")
@auth_required("admin")
def users_reset_device(uid):
    db = get_db()
    before = one(db.execute("SELECT device_id, device_info FROM users WHERE id=?", (uid,)))
    db.execute("UPDATE users SET device_id=NULL, device_info=NULL, device_bound_at=NULL WHERE id=?", (uid,))
    db.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
    db.execute("DELETE FROM webauthn_credentials WHERE user_id=?", (uid,))
    notify(uid, "Perangkat Direset", "Admin telah mereset perangkat Anda. Silakan login dari HP baru.", "security")
    audit("reset_perangkat", "users", uid, before=before)
    db.commit()
    return ok()


@bp.post("/admin/users/<int:uid>/photo")
@auth_required("admin")
def users_upload_photo(uid):
    """Foto karyawan = foto referensi wajah (juga dipakai sebagai avatar). Disimpan di uploads/ dan
    dicadangkan ke dataset/foto_wajah/<ID>.jpg lalu dicatat di kolom foto_wajah."""
    db = get_db()
    u = one(db.execute("SELECT * FROM users WHERE id=?", (uid,)))
    if not u:
        raise ApiError("Pegawai tidak ditemukan", 404)
    jpeg = normalize_photo(body().get("photo"))
    rel = save_data_url("data:image/jpeg;base64," + base64.b64encode(jpeg).decode(), f"face_{uid}_ref")
    db.execute("UPDATE users SET face_ref_path=? WHERE id=?", (rel, uid))
    discard_unused_upload(db, u["face_ref_path"])
    audit("ubah_foto_pegawai", "users", uid, before={"face_ref_path": u["face_ref_path"]}, after={"face_ref_path": rel})
    db.commit()
    copy = (save_photo(u["nip"], jpeg, u["name"], facedb.counts(db).get(uid, 0), "unggahan admin", now_iso())
            if u["role"] != "admin" else None)
    return ok({"face_ref_path": rel, "dataset": sync_dataset(uid, photo=copy)})


def discard_unused_upload(db, rel):
    """Hapus file lama hanya bila tidak dipakai sebagai foto absensi (agar riwayat absensi tetap utuh)."""
    if not rel or db.execute("SELECT 1 FROM attendance WHERE in_photo=? OR out_photo=?", (rel, rel)).fetchone():
        return
    selfiestore.delete(rel)
    path = os.path.normpath(os.path.join(config.UPLOAD_DIR, rel))
    if path.startswith(os.path.normpath(config.UPLOAD_DIR) + os.sep) and os.path.isfile(path):
        try:
            os.remove(path)
        except OSError:
            pass


@bp.post("/admin/users/<int:uid>/reset-face")
@auth_required("admin")
def users_reset_face(uid):
    db = get_db()
    u = one(db.execute("SELECT nip, face_ref_path FROM users WHERE id=?", (uid,)))
    if not u:
        raise ApiError("Pegawai tidak ditemukan", 404)
    db.execute("UPDATE users SET face_ref_path=NULL WHERE id=?", (uid,))
    discard_unused_upload(db, u["face_ref_path"])
    audit("reset_foto_referensi", "users", uid)
    db.commit()
    return ok({"dataset": sync_dataset(uid, photo=remove_photo(u["nip"]))})


@bp.post("/admin/users/<int:uid>/reset-password")
@auth_required("admin")
def users_reset_password(uid):
    """Password disimpan sebagai hash sehingga tidak dapat dilihat. Admin dapat membuat password sementara
    (atau menentukan sendiri) yang ditampilkan sekali agar diberikan ke pegawai."""
    db = get_db()
    u = one(db.execute("SELECT * FROM users WHERE id=?", (uid,)))
    if not u:
        raise ApiError("Pegawai tidak ditemukan", 404)
    if u["role"] == "admin":
        raise ApiError("Password akun admin tidak dapat direset dari sini", 403)
    pw = str(body().get("password") or "")
    if pw and len(pw) < 8:
        raise ApiError("Password minimal 8 karakter")
    if not pw:
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"
        pw = "".join(secrets.choice(alphabet) for _ in range(10))
    db.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(pw), uid))
    db.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
    notify(uid, "Password Direset", "Admin telah mengganti password Anda. Gunakan password baru dari admin.", "security")
    audit("reset_password_pegawai", "users", uid)
    db.commit()
    return ok({"nip": u["nip"], "username": u["username"], "password": pw})


def _backup_database():
    """Cadangan database utuh sebelum penghapusan permanen."""
    folder = os.path.join(config.DATA_DIR, "backup")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"absensi_sebelum_hapus_{now().strftime('%Y%m%d_%H%M%S')}.db")
    dst = sqlite3.connect(path)
    try:
        get_db().backup(dst)
    finally:
        dst.close()
    return path


@bp.delete("/admin/users/<int:uid>")
@auth_required("admin")
def users_delete(uid):
    """Hapus permanen pegawai beserta seluruh riwayat dan fotonya. Wajib konfirmasi dengan mengetik ID pegawai."""
    db = get_db()
    u = one(db.execute("SELECT * FROM users WHERE id=?", (uid,)))
    if not u:
        raise ApiError("Pegawai tidak ditemukan", 404)
    if u["role"] == "admin":
        raise ApiError("Akun admin tidak dapat dihapus", 403)
    if normalize_id(body().get("confirm_nip")) != normalize_id(u["nip"]):
        raise ApiError("Konfirmasi ID pegawai tidak cocok. Penghapusan dibatalkan.", 400, "confirm_mismatch")

    backup = _backup_database()
    files = {u["face_ref_path"]}
    for r in db.execute("SELECT in_photo, out_photo FROM attendance WHERE user_id=?", (uid,)):
        files.update(r)
    files.update(r[0] for r in db.execute("SELECT attachment_path FROM leave_requests WHERE user_id=?", (uid,)))
    counts = {"absensi": db.execute("SELECT COUNT(*) FROM attendance WHERE user_id=?", (uid,)).fetchone()[0],
              "pengajuan": sum(db.execute(f"SELECT COUNT(*) FROM {t} WHERE user_id=?", (uid,)).fetchone()[0]
                               for t in ("leave_requests", "overtime_requests", "correction_requests"))}

    for tbl in ("leave_requests", "overtime_requests", "correction_requests"):  # keputusan atas pengajuan orang lain
        db.execute(f"UPDATE {tbl} SET approver_id=NULL WHERE approver_id=?", (uid,))
    db.execute("UPDATE users SET supervisor_id=NULL WHERE supervisor_id=?", (uid,))
    db.execute("UPDATE announcements SET created_by=NULL WHERE created_by=?", (uid,))
    for tbl in ("attendance", "schedules", "leave_requests", "overtime_requests", "correction_requests",
                "notifications", "sessions", "webauthn_credentials", "webauthn_challenges", "biometric_tokens",
                "face_templates"):
        db.execute(f"DELETE FROM {tbl} WHERE user_id=?", (uid,))
    db.execute("DELETE FROM users WHERE id=?", (uid,))
    audit("hapus_pegawai", "users", uid, before=public_user(u), after={**counts, "backup": os.path.basename(backup)})
    db.commit()

    root = os.path.normpath(config.UPLOAD_DIR)
    selfiestore.delete(*files)
    for rel in filter(None, files):
        path = os.path.normpath(os.path.join(config.UPLOAD_DIR, rel))
        if path.startswith(root + os.sep) and os.path.isfile(path):
            try:
                os.remove(path)
            except OSError:
                pass
    try:
        remove_photo(u["nip"])
        dataset = {"synced": True, "action": "dihapus" if remove_employee(u["nip"]) else "tidak ada di dataset"}
    except Exception as e:
        dataset = {"synced": False, "error": f"Dataset Excel belum terbarui: {e}"}
    return ok({"deleted": u["nip"], **counts, "dataset": dataset})


# ---------------------------------------------------------------- shift
@bp.get("/shifts")
@auth_required()
def shifts_list():
    return ok(rows(get_db().execute("SELECT * FROM shifts ORDER BY start_time")))


def _shift_data(d):
    require_fields(d, "code", "name", "start_time", "end_time")
    return {"code": d["code"].strip().upper(), "name": d["name"].strip(), "start_time": d["start_time"][:5],
            "end_time": d["end_time"][:5], "tolerance_min": int(d.get("tolerance_min") or 0),
            "color": d.get("color") or "#2DB24A"}


@bp.post("/admin/shifts")
@auth_required("admin")
def shifts_create():
    s = _shift_data(body())
    db = get_db()
    try:
        cur = db.execute(f"INSERT INTO shifts({', '.join(s)}) VALUES ({', '.join('?' * len(s))})", list(s.values()))
    except Exception:
        raise ApiError("Kode shift sudah digunakan")
    audit("tambah_shift", "shifts", cur.lastrowid, after=s)
    db.commit()
    return ok({"id": cur.lastrowid})


@bp.put("/admin/shifts/<int:sid>")
@auth_required("admin")
def shifts_update(sid):
    s = _shift_data(body())
    db = get_db()
    before = one(db.execute("SELECT * FROM shifts WHERE id=?", (sid,)))
    db.execute(f"UPDATE shifts SET {', '.join(k + '=?' for k in s)} WHERE id=?", (*s.values(), sid))
    audit("ubah_shift", "shifts", sid, before=before, after=s)
    db.commit()
    return ok()


@bp.delete("/admin/shifts/<int:sid>")
@auth_required("admin")
def shifts_delete(sid):
    db = get_db()
    used = db.execute("SELECT (SELECT COUNT(*) FROM users WHERE default_shift_id=?) + "
                      "(SELECT COUNT(*) FROM attendance WHERE shift_id=?)", (sid, sid)).fetchone()[0]
    if used:
        raise ApiError("Shift sedang dipakai pegawai / data absensi, tidak dapat dihapus")
    before = one(db.execute("SELECT * FROM shifts WHERE id=?", (sid,)))
    db.execute("DELETE FROM schedules WHERE shift_id=?", (sid,))
    db.execute("DELETE FROM shifts WHERE id=?", (sid,))
    audit("hapus_shift", "shifts", sid, before=before)
    db.commit()
    return ok()


# ---------------------------------------------------------------- jadwal
@bp.get("/admin/schedules")
@auth_required("atasan", "admin")
def schedules_get():
    month = request.args.get("month") or now().strftime("%Y-%m")
    s, e = month_range(month)
    db = get_db()
    extra, params = _team_filter()
    users = rows(db.execute(f"SELECT * FROM users u WHERE active=1 AND role!='admin' {extra} ORDER BY name", params))
    dates = [d.isoformat() for d in daterange(s, e)]
    grid = []
    for u in users:
        cells = {}
        for d in daterange(s, e):
            sh = shift_for(u, d)
            cells[d.isoformat()] = sh["id"] if sh else None
        explicit = {r["work_date"] for r in rows(db.execute(
            "SELECT work_date FROM schedules WHERE user_id=? AND work_date BETWEEN ? AND ?",
            (u["id"], s.isoformat(), e.isoformat())))}
        grid.append({"user": {"id": u["id"], "name": u["name"], "nip": u["nip"]}, "cells": cells,
                     "explicit": sorted(explicit)})
    holidays = rows(db.execute("SELECT * FROM holidays WHERE date BETWEEN ? AND ?", (s.isoformat(), e.isoformat())))
    return ok({"month": month, "dates": dates, "grid": grid, "holidays": holidays})


@bp.post("/admin/schedules")
@auth_required("atasan", "admin")
def schedules_set():
    """Body: {user_ids:[..], start_date, end_date, pattern:[shift_id|null,...]} — pola diulang (rotasi)."""
    d = body()
    require_fields(d, "user_ids", "start_date", "end_date")
    pattern = d.get("pattern") or [d.get("shift_id")]
    s, e = parse_date(d["start_date"]), parse_date(d["end_date"])
    if (e - s).days > 120:
        raise ApiError("Rentang maksimal 120 hari")
    db = get_db()
    extra, params = _team_filter()
    allowed = {r[0] for r in db.execute(f"SELECT id FROM users u WHERE 1=1 {extra}", params)}
    n = 0
    for uid in d["user_ids"]:
        if int(uid) not in allowed:
            continue
        for i, day in enumerate(daterange(s, e)):
            sid = pattern[i % len(pattern)]
            db.execute("INSERT INTO schedules(user_id, work_date, shift_id) VALUES (?,?,?) "
                       "ON CONFLICT(user_id, work_date) DO UPDATE SET shift_id=excluded.shift_id",
                       (int(uid), day.isoformat(), int(sid) if sid not in (None, "", "off") else None))
            n += 1
        notify(int(uid), "Jadwal Diperbarui", f"Jadwal shift Anda {s.isoformat()} s/d {e.isoformat()} telah diperbarui.",
               "schedule")
    audit("atur_jadwal", "schedules", None, after=d)
    db.commit()
    return ok({"updated": n})


@bp.post("/admin/schedules/clear")
@auth_required("atasan", "admin")
def schedules_clear():
    d = body()
    db = get_db()
    for uid in d.get("user_ids", []):
        db.execute("DELETE FROM schedules WHERE user_id=? AND work_date BETWEEN ? AND ?",
                   (int(uid), d["start_date"], d["end_date"]))
    audit("reset_jadwal", "schedules", None, after=d)
    db.commit()
    return ok()


# ---------------------------------------------------------------- hari libur
@bp.get("/holidays")
@auth_required()
def holidays_list():
    year = request.args.get("year") or str(now().year)
    return ok(rows(get_db().execute("SELECT * FROM holidays WHERE substr(date,1,4)=? ORDER BY date", (year,))))


@bp.post("/admin/holidays")
@auth_required("admin")
def holidays_create():
    d = body()
    require_fields(d, "date", "name")
    db = get_db()
    db.execute("INSERT INTO holidays(date, name) VALUES (?,?) ON CONFLICT(date) DO UPDATE SET name=excluded.name",
               (parse_date(d["date"]).isoformat(), d["name"]))
    audit("tambah_libur", "holidays", d["date"], after=d)
    db.commit()
    return ok()


@bp.delete("/admin/holidays/<int:hid>")
@auth_required("admin")
def holidays_delete(hid):
    db = get_db()
    before = one(db.execute("SELECT * FROM holidays WHERE id=?", (hid,)))
    db.execute("DELETE FROM holidays WHERE id=?", (hid,))
    audit("hapus_libur", "holidays", hid, before=before)
    db.commit()
    return ok()


# ---------------------------------------------------------------- lokasi & QR/NFC
@bp.get("/admin/locations")
@auth_required("atasan", "admin")
def locations_list():
    data = rows(get_db().execute("SELECT * FROM locations ORDER BY name"))
    for l in data:
        l["qr_static"] = qr_payload(l)
        l["nfc_payload"] = f"PTPNABS:{l['id']}:N:{l['nfc_code']}"
        if g.user["role"] != "admin":
            l.pop("qr_secret")
            l.pop("nfc_code")
    return ok(data)


def _loc_data(d):
    require_fields(d, "name", "lat", "lng", "radius_m")
    lat, lng, r = float(d["lat"]), float(d["lng"]), int(d["radius_m"])
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise ApiError("Koordinat tidak valid")
    if not 10 <= r <= 5000:
        raise ApiError("Radius harus 10 - 5000 meter")
    return {"name": d["name"], "address": d.get("address"), "lat": lat, "lng": lng, "radius_m": r,
            "active": int(d.get("active", 1))}


@bp.post("/admin/locations")
@auth_required("admin")
def locations_create():
    l = _loc_data(body())
    l.update(qr_secret=secrets.token_hex(12), nfc_code=secrets.token_hex(6))
    db = get_db()
    cur = db.execute(f"INSERT INTO locations({', '.join(l)}) VALUES ({', '.join('?' * len(l))})", list(l.values()))
    audit("tambah_lokasi", "locations", cur.lastrowid, after=l)
    db.execute("UPDATE settings SET value='1' WHERE key='location_configured'")
    db.commit()
    return ok({"id": cur.lastrowid})


@bp.put("/admin/locations/<int:lid>")
@auth_required("admin")
def locations_update(lid):
    d = body()
    l = _loc_data(d)
    if d.get("regenerate_codes"):
        l.update(qr_secret=secrets.token_hex(12), nfc_code=secrets.token_hex(6))
    db = get_db()
    before = one(db.execute("SELECT * FROM locations WHERE id=?", (lid,)))
    db.execute(f"UPDATE locations SET {', '.join(k + '=?' for k in l)} WHERE id=?", (*l.values(), lid))
    audit("ubah_lokasi", "locations", lid, before=before, after=l)
    db.execute("UPDATE settings SET value='1' WHERE key='location_configured'")
    db.commit()
    return ok()


@bp.delete("/admin/locations/<int:lid>")
@auth_required("admin")
def locations_delete(lid):
    db = get_db()
    before = one(db.execute("SELECT * FROM locations WHERE id=?", (lid,)))
    db.execute("UPDATE locations SET active=0 WHERE id=?", (lid,))
    audit("nonaktifkan_lokasi", "locations", lid, before=before)
    db.commit()
    return ok()


@bp.get("/admin/locations/<int:lid>/qr")
@auth_required("atasan", "admin")
def location_qr(lid):
    loc = one(get_db().execute("SELECT * FROM locations WHERE id=?", (lid,)))
    if not loc:
        raise ApiError("Lokasi tidak ditemukan", 404)
    dynamic = request.args.get("dynamic") == "1"
    payload = qr_payload(loc, dynamic=dynamic)
    if request.args.get("format") == "json":
        return ok({"payload": payload, "dynamic": dynamic, "name": loc["name"]})
    img = qrcode.make(payload, box_size=10, border=2)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    resp = send_file(buf, mimetype="image/png")
    resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------------------------------------------------------------- pengaturan
@bp.get("/admin/settings")
@auth_required("admin")
def settings_get():
    return ok(get_settings())


@bp.put("/admin/settings")
@auth_required("admin")
def settings_put():
    d = body()
    db = get_db()
    before = get_settings()
    changed = {}
    for k, v in d.items():
        if k in DEFAULT_SETTINGS:
            db.execute("UPDATE settings SET value=? WHERE key=?", (str(v), k))
            if before.get(k) != str(v):
                changed[k] = str(v)
    if d.get("regenerate_fingerprint_key"):
        changed["fingerprint_api_key"] = secrets.token_hex(16)
        db.execute("UPDATE settings SET value=? WHERE key='fingerprint_api_key'", (changed["fingerprint_api_key"],))
    audit("ubah_pengaturan", "settings", None, before={k: before.get(k) for k in changed}, after=changed)
    db.commit()
    return ok(get_settings())


# ---------------------------------------------------------------- audit log
@bp.get("/admin/audit")
@auth_required("admin")
def audit_list():
    q = request.args.get("q", "").strip()
    page = max(request.args.get("page", type=int) or 1, 1)
    where, p = "1=1", []
    if q:
        where = "(a.action LIKE ? OR a.entity LIKE ? OR u.name LIKE ? OR a.after LIKE ?)"
        p = [f"%{q}%"] * 4
    data = rows(get_db().execute(
        f"""SELECT a.*, u.name AS user_name, u.nip AS user_nip FROM audit_logs a LEFT JOIN users u ON u.id=a.user_id
            WHERE {where} ORDER BY a.id DESC LIMIT 50 OFFSET ?""", [*p, (page - 1) * 50]))
    return ok(data, page=page)


# ---------------------------------------------------------------- pengumuman
@bp.post("/admin/announcements")
@auth_required("atasan", "admin")
def announcement_create():
    d = body()
    d["title"], d["body"] = clean_text(d.get("title")), str(d.get("body") or "").strip()
    require_fields(d, "title", "body")
    db = get_db()
    cur = db.execute("INSERT INTO announcements(title, body, created_by, created_at) VALUES (?,?,?,?)",
                     (d["title"], d["body"], g.user["id"], now_iso()))
    extra, params = _team_filter()
    targets = rows(db.execute(f"SELECT id FROM users u WHERE active=1 AND id!=? {extra}", [g.user["id"], *params]))
    for u in targets:
        notify(u["id"], f"Pengumuman: {d['title']}", d["body"], "announcement")
    audit("buat_pengumuman", "announcements", cur.lastrowid, after=d)
    db.commit()
    return ok({"id": cur.lastrowid, "recipients": len(targets)})


@bp.delete("/admin/announcements/<int:aid>")
@auth_required("admin")
def announcement_delete(aid):
    db = get_db()
    before = one(db.execute("SELECT * FROM announcements WHERE id=?", (aid,)))
    db.execute("DELETE FROM announcements WHERE id=?", (aid,))
    audit("hapus_pengumuman", "announcements", aid, before=before)
    db.commit()
    return ok()
