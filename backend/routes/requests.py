from datetime import timedelta

from flask import Blueprint, g, request

from core import (ApiError, audit, auth_required, body, can_approve, combine, compute_metrics, daterange,
                  is_holiday, notify, notify_approvers, now, now_iso, ok, parse_date, require_fields,
                  save_data_url, shift_for)
from db import get_db, one, rows
from recap import attendance_on, leave_balance

bp = Blueprint("requests", __name__, url_prefix="/api")

TABLES = {"leave": "leave_requests", "overtime": "overtime_requests", "correction": "correction_requests"}
LABELS = {"leave": "Cuti/Izin/Sakit", "overtime": "Lembur", "correction": "Koreksi Absen"}


def _table(kind):
    if kind not in TABLES:
        raise ApiError("Jenis pengajuan tidak dikenal", 404)
    return TABLES[kind]


def _hhmm(v, field):
    try:
        h, m = map(int, v.split(":"))
        assert 0 <= h < 24 and 0 <= m < 60
        return f"{h:02d}:{m:02d}"
    except Exception:
        raise ApiError(f"Format jam {field} tidak valid (HH:MM)")


@bp.get("/requests/<kind>")
@auth_required()
def list_requests(kind):
    table = _table(kind)
    u = g.user
    scope = request.args.get("scope", "mine")
    status = request.args.get("status")
    where, params = [], []
    if scope == "mine" or u["role"] == "satpam":
        where.append("r.user_id=?")
        params.append(u["id"])
    elif u["role"] == "atasan":
        where.append("emp.supervisor_id=?")
        params.append(u["id"])
    if status:
        where.append("r.status=?")
        params.append(status)
    sql = f"""SELECT r.*, emp.name AS employee_name, emp.nip AS employee_nip, ap.name AS approver_name
              FROM {table} r JOIN users emp ON emp.id=r.user_id LEFT JOIN users ap ON ap.id=r.approver_id
              {'WHERE ' + ' AND '.join(where) if where else ''}
              ORDER BY CASE r.status WHEN 'pending' THEN 0 ELSE 1 END, r.created_at DESC LIMIT 300"""
    data = rows(get_db().execute(sql, params))
    extra = {"leave_balance": leave_balance(u)} if kind == "leave" else {}
    return ok(data, **extra)


@bp.post("/requests/<kind>")
@auth_required()
def create_request(kind):
    table = _table(kind)
    u = g.user
    d = body()
    db = get_db()
    ts = now_iso()
    if kind == "leave":
        require_fields(d, "type", "start_date", "end_date", "reason")
        if d["type"] not in ("cuti", "izin", "sakit"):
            raise ApiError("Jenis tidak valid")
        s, e = parse_date(d["start_date"]), parse_date(d["end_date"])
        if e < s:
            raise ApiError("Tanggal selesai tidak boleh sebelum tanggal mulai")
        if (e - s).days > 60:
            raise ApiError("Maksimal pengajuan 60 hari")
        days = sum(1 for x in daterange(s, e) if not is_holiday(x) and shift_for(u, x))
        days = days or (e - s).days + 1
        if d["type"] == "cuti":
            bal = leave_balance(u, s.year)
            if days > bal["remaining"] - bal["pending"]:
                raise ApiError(f"Saldo cuti tidak cukup (sisa {bal['remaining']} hari, "
                               f"{bal['pending']} hari menunggu persetujuan)")
        if d["type"] == "sakit" and days > 1 and not d.get("attachment"):
            raise ApiError("Sakit lebih dari 1 hari wajib melampirkan surat dokter")
        overlap = db.execute(
            """SELECT 1 FROM leave_requests WHERE user_id=? AND status IN ('pending','approved')
               AND start_date<=? AND end_date>=?""", (u["id"], e.isoformat(), s.isoformat())).fetchone()
        if overlap:
            raise ApiError("Sudah ada pengajuan pada rentang tanggal tersebut")
        att = save_data_url(d.get("attachment"), f"lampiran_{u['id']}") if d.get("attachment") else None
        cur = db.execute(
            """INSERT INTO leave_requests(user_id, type, start_date, end_date, days, reason, attachment_path, created_at)
               VALUES (?,?,?,?,?,?,?,?)""", (u["id"], d["type"], s.isoformat(), e.isoformat(), days, d["reason"], att, ts))
        desc = f"{d['type'].capitalize()} {days} hari ({s.isoformat()} s/d {e.isoformat()})"
    elif kind == "overtime":
        require_fields(d, "work_date", "start_time", "end_time", "reason")
        wd = parse_date(d["work_date"])
        st, en = _hhmm(d["start_time"], "mulai"), _hhmm(d["end_time"], "selesai")
        a, b = combine(wd, st), combine(wd, en)
        if b <= a:
            b += timedelta(days=1)
        minutes = int((b - a).total_seconds() // 60)
        if minutes > 12 * 60:
            raise ApiError("Durasi lembur maksimal 12 jam")
        cur = db.execute(
            """INSERT INTO overtime_requests(user_id, work_date, start_time, end_time, minutes, reason, created_at)
               VALUES (?,?,?,?,?,?,?)""", (u["id"], wd.isoformat(), st, en, minutes, d["reason"], ts))
        desc = f"Lembur {minutes // 60}j {minutes % 60}m pada {wd.isoformat()}"
    else:
        require_fields(d, "work_date", "reason")
        wd = parse_date(d["work_date"])
        if wd > now().date():
            raise ApiError("Koreksi hanya untuk tanggal yang sudah lewat / hari ini")
        if (now().date() - wd).days > 31:
            raise ApiError("Koreksi maksimal 31 hari ke belakang")
        cin = _hhmm(d["clock_in"], "masuk") if d.get("clock_in") else None
        cout = _hhmm(d["clock_out"], "pulang") if d.get("clock_out") else None
        if not cin and not cout:
            raise ApiError("Isi jam masuk dan/atau jam pulang yang benar")
        cur = db.execute(
            """INSERT INTO correction_requests(user_id, work_date, clock_in, clock_out, reason, created_at)
               VALUES (?,?,?,?,?,?)""", (u["id"], wd.isoformat(), cin, cout, d["reason"], ts))
        desc = f"Koreksi absen {wd.isoformat()} (masuk {cin or '-'}, pulang {cout or '-'})"
    rid = cur.lastrowid
    notify_approvers(u, f"Pengajuan {LABELS[kind]} Baru", f"{u['name']}: {desc}")
    audit("buat_pengajuan", table, rid, after=d | {"attachment": bool(d.get("attachment"))})
    db.commit()
    return ok({"id": rid})


@bp.post("/requests/<kind>/<int:rid>/cancel")
@auth_required()
def cancel_request(kind, rid):
    table = _table(kind)
    db = get_db()
    r = one(db.execute(f"SELECT * FROM {table} WHERE id=?", (rid,)))
    if not r or r["user_id"] != g.user["id"]:
        raise ApiError("Pengajuan tidak ditemukan", 404)
    if r["status"] != "pending":
        raise ApiError("Hanya pengajuan berstatus menunggu yang dapat dibatalkan")
    db.execute(f"UPDATE {table} SET status='cancelled', decided_at=? WHERE id=?", (now_iso(), rid))
    audit("batal_pengajuan", table, rid, before=r)
    db.commit()
    return ok()


@bp.post("/requests/<kind>/<int:rid>/decide")
@auth_required("atasan", "admin")
def decide_request(kind, rid):
    table = _table(kind)
    d = body()
    decision = d.get("decision")
    if decision not in ("approved", "rejected"):
        raise ApiError("Keputusan tidak valid")
    db = get_db()
    r = one(db.execute(f"SELECT * FROM {table} WHERE id=?", (rid,)))
    if not r:
        raise ApiError("Pengajuan tidak ditemukan", 404)
    emp = one(db.execute("SELECT * FROM users WHERE id=?", (r["user_id"],)))
    if not can_approve(g.user, emp):
        raise ApiError("Anda bukan atasan dari pegawai ini", 403)
    if r["status"] != "pending":
        raise ApiError("Pengajuan sudah diproses")
    if decision == "approved" and kind == "leave" and r["type"] == "cuti":
        bal = leave_balance(emp, parse_date(r["start_date"]).year)
        if r["days"] > bal["remaining"]:
            raise ApiError(f"Saldo cuti pegawai tidak cukup (sisa {bal['remaining']} hari)")
    db.execute(f"UPDATE {table} SET status=?, approver_id=?, approver_note=?, decided_at=? WHERE id=?",
               (decision, g.user["id"], d.get("note"), now_iso(), rid))
    if decision == "approved" and kind == "correction":
        _apply_correction(emp, r)
    label = "DISETUJUI" if decision == "approved" else "DITOLAK"
    notify(emp["id"], f"Pengajuan {LABELS[kind]} {label}",
           f"Pengajuan Anda #{rid} {label.lower()} oleh {g.user['name']}" + (f": {d['note']}" if d.get("note") else ""),
           "approval")
    audit(f"pengajuan_{decision}", table, rid, before=r, after={"status": decision, "note": d.get("note")})
    db.commit()
    return ok()


def _apply_correction(emp, r):
    db = get_db()
    wd = parse_date(r["work_date"])
    existing = attendance_on(emp["id"], wd)
    sh = shift_for(emp, wd)
    att = dict(existing) if existing else {"user_id": emp["id"], "work_date": wd.isoformat(),
                                             "shift_id": sh["id"] if sh else None, "clock_in": None, "clock_out": None}
    before = dict(att)
    if r["clock_in"]:
        att["clock_in"] = combine(wd, r["clock_in"]).isoformat()
        att["in_method"] = "koreksi"
    if r["clock_out"]:
        cout = combine(wd, r["clock_out"])
        if att.get("clock_in") and cout.isoformat() <= att["clock_in"]:
            cout += timedelta(days=1)
        att["clock_out"] = cout.isoformat()
        att["out_method"] = "koreksi"
    compute_metrics(att)
    note = f"Dikoreksi via pengajuan #{r['id']}"
    if existing:
        db.execute(
            """UPDATE attendance SET clock_in=?, clock_out=?, in_method=?, out_method=?, late_minutes=?,
               early_leave_minutes=?, work_minutes=?, overtime_minutes=?, status=?, note=? WHERE id=?""",
            (att["clock_in"], att["clock_out"], att.get("in_method"), att.get("out_method"), att["late_minutes"],
             att["early_leave_minutes"], att["work_minutes"], att["overtime_minutes"], att["status"], note, existing["id"]))
    else:
        db.execute(
            """INSERT INTO attendance(user_id, work_date, shift_id, clock_in, clock_out, in_method, out_method,
               late_minutes, early_leave_minutes, work_minutes, overtime_minutes, status, note)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (emp["id"], wd.isoformat(), att["shift_id"], att["clock_in"], att["clock_out"], att.get("in_method"),
             att.get("out_method"), att["late_minutes"], att["early_leave_minutes"], att["work_minutes"],
             att["overtime_minutes"], att["status"], note))
    audit("koreksi_absen_diterapkan", "attendance", f"{emp['id']}:{wd.isoformat()}", before=before, after=att)


# ---------------------------------------------------------------- notifikasi & pengumuman
@bp.get("/notifications")
@auth_required()
def notifications():
    db = get_db()
    since = request.args.get("since_id", type=int) or 0
    data = rows(db.execute(
        "SELECT * FROM notifications WHERE user_id=? AND id>? ORDER BY id DESC LIMIT 50", (g.user["id"], since)))
    unread = db.execute("SELECT COUNT(*) FROM notifications WHERE user_id=? AND is_read=0", (g.user["id"],)).fetchone()[0]
    return ok(data, unread=unread)


@bp.post("/notifications/read")
@auth_required()
def notifications_read():
    ids = body().get("ids")
    db = get_db()
    if ids:
        db.executemany("UPDATE notifications SET is_read=1 WHERE user_id=? AND id=?", [(g.user["id"], i) for i in ids])
    else:
        db.execute("UPDATE notifications SET is_read=1 WHERE user_id=?", (g.user["id"],))
    db.commit()
    return ok()


@bp.get("/announcements")
@auth_required()
def announcements():
    return ok(rows(get_db().execute(
        """SELECT a.*, u.name AS author FROM announcements a LEFT JOIN users u ON u.id=a.created_by
           ORDER BY a.id DESC LIMIT 20""")))
