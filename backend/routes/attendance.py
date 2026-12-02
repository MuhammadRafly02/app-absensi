import json
from datetime import timedelta

from flask import Blueprint, g, request

import face
from core import (GPS_FLAG_LABELS, HARD_GPS_FLAGS, ApiError, approved_leave_on, audit, auth_required, body,
                  compute_metrics, decode_data_url, detect_fake_gps, enforce_device, fmt_minutes, get_shift,
                  is_holiday, nearest_location, notify, notify_approvers, now, ok, parse_date, parse_dt,
                  read_upload, resolve_work_day, save_selfie, setting, setting_bool, shift_for, shift_window,
                  verify_checkpoint)
from db import get_db, one, rows
from recap import attendance_on, leave_balance, month_recap
from routes.auth import consume_biometric_token
from routes.facereg import verify_account_face

bp = Blueprint("attendance", __name__, url_prefix="/api")

MAX_OFFLINE_AGE = timedelta(hours=48)


def _event_time(offline):
    """Waktu absen = waktu server. Untuk absen offline, waktu dikoreksi dengan selisih jam perangkat
    terhadap server saat sinkronisasi, sehingga mengubah jam HP tidak berpengaruh."""
    t_server = now()
    if not offline:
        return t_server, False
    try:
        captured, dev_now = int(offline["captured_at"]), int(offline["device_now"])
    except (KeyError, TypeError, ValueError):
        raise ApiError("Data absen offline tidak lengkap")
    age = timedelta(milliseconds=dev_now - captured)
    if age < timedelta(0) or age > MAX_OFFLINE_AGE:
        raise ApiError("Data absen offline sudah kedaluwarsa (maks 48 jam)")
    return (t_server - age).replace(microsecond=0), True


def record_clock(user, kind, data, t, offline=False, trusted_method=None):
    """Proses absen masuk/pulang. trusted_method dipakai oleh integrasi mesin fingerprint."""
    db = get_db()
    flags = ["offline"] if offline else []
    method = trusted_method or (data.get("method") or "gps")
    gps = data.get("gps") or {}
    loc, distance = None, None

    if not trusted_method:
        if setting_bool("require_qr") and method not in ("qr", "nfc"):
            raise ApiError("Absen wajib memindai QR Code / NFC di pos jaga", 400, "qr_required")
        if method in ("qr", "nfc"):
            loc = verify_checkpoint(data.get("code") or "", method, at=t if offline else None)

        has_gps = gps.get("lat") is not None and gps.get("lng") is not None
        if setting_bool("require_geofence") and not has_gps:
            raise ApiError("Lokasi GPS wajib aktif untuk absen", 400, "gps_required")
        if has_gps:
            gps["lat"], gps["lng"] = float(gps["lat"]), float(gps["lng"])
            gps["accuracy"] = float(gps["accuracy"]) if gps.get("accuracy") is not None else None
            best = nearest_location(gps["lat"], gps["lng"], loc["id"] if loc else None)
            if best:
                loc, distance = best[0], round(best[1], 1)
            if setting_bool("require_geofence") and loc:
                tolerance = min(gps.get("accuracy") or 0, 30)
                if distance - tolerance > loc["radius_m"]:
                    audit("absen_ditolak_radius", "attendance", None,
                          after={"distance": distance, "location": loc["name"], "lat": gps["lat"], "lng": gps["lng"]})
                    db.commit()
                    raise ApiError(f"Anda berada {int(distance)} m dari {loc['name']}. "
                                   f"Absen hanya bisa dalam radius {loc['radius_m']} m.", 400, "out_of_radius")
            gps_flags = detect_fake_gps(user["id"], gps)
            hard = [f for f in gps_flags if f in HARD_GPS_FLAGS]
            if hard and setting_bool("block_suspicious_gps"):
                audit("absen_ditolak_fake_gps", "attendance", None, after={"flags": gps_flags, "gps": gps})
                for a in rows(db.execute("SELECT id FROM users WHERE role='admin' AND active=1")):
                    notify(a["id"], "Indikasi Fake GPS",
                           f"{user['name']} ({user['nip']}) mencoba absen dengan lokasi mencurigakan: "
                           + ", ".join(GPS_FLAG_LABELS[f] for f in hard), "security")
                db.commit()
                raise ApiError("Lokasi terdeteksi tidak wajar (indikasi fake GPS). Matikan aplikasi lokasi palsu "
                               "dan aktifkan GPS akurasi tinggi.", 400, "fake_gps")
            flags += gps_flags

        if setting_bool("require_biometric") and not offline:
            if not consume_biometric_token(user["id"], data.get("biometric_token")):
                raise ApiError("Verifikasi sidik jari / biometrik HP diperlukan", 400, "biometric_required")

    photo_path, face_score = None, None
    photo = data.get("photo")
    face_required = not trusted_method and setting_bool("require_face_match")
    if not trusted_method and (setting_bool("require_selfie") or face_required) and not photo:
        raise ApiError("Foto selfie wajib diambil", 400, "selfie_required")
    if photo:
        raw = decode_data_url(photo)
        frames = [decode_data_url(f) for f in (data.get("frames") or [])[:3]]
        res = face.analyze(raw, frames)
        if face_required:
            # identitas harus tervalidasi dulu; bila gagal absen ditolak dan tidak dicatat
            face_score = verify_account_face(user, raw)
        elif res["available"] and res["faces"] == 0 and setting_bool("require_face_detect"):
            raise ApiError("Wajah tidak terdeteksi. Pastikan wajah terlihat jelas dan cahaya cukup.", 400, "no_face")
        flags += res["flags"]
        photo_path = save_selfie(photo, f"selfie_{user['id']}_{kind}")
        if not face_required:
            if user.get("face_ref_path"):
                ref_raw = read_upload(user["face_ref_path"])
                if ref_raw:
                    face_score = face.match_face(ref_raw, raw)
            elif res.get("faces"):
                db.execute("UPDATE users SET face_ref_path=? WHERE id=?", (photo_path, user["id"]))

    flags = sorted(set(flags))
    t_iso = t.isoformat()

    if kind == "in":
        work_date, sh = resolve_work_day(user, t)
        existing = attendance_on(user["id"], work_date)
        if existing and existing.get("clock_in"):
            raise ApiError(f"Anda sudah absen masuk pukul {parse_dt(existing['clock_in']).strftime('%H:%M')}", 409)
        att = {"user_id": user["id"], "work_date": work_date.isoformat(), "shift_id": sh["id"] if sh else None,
               "clock_in": t_iso, "clock_out": None}
        compute_metrics(att)
        values = dict(
            shift_id=att["shift_id"], location_id=loc["id"] if loc else None, clock_in=t_iso,
            in_lat=gps.get("lat"), in_lng=gps.get("lng"), in_acc=gps.get("accuracy"), in_distance=distance,
            in_photo=photo_path, in_face_score=face_score, in_method=method, in_offline=int(offline),
            late_minutes=att["late_minutes"], status=att["status"], flags=json.dumps(flags),
        )
        if existing:
            sets = ", ".join(f"{k}=?" for k in values)
            db.execute(f"UPDATE attendance SET {sets} WHERE id=?", (*values.values(), existing["id"]))
            att_id = existing["id"]
        else:
            cols = ["user_id", "work_date", *values]
            cur = db.execute(f"INSERT INTO attendance({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                             (user["id"], att["work_date"], *values.values()))
            att_id = cur.lastrowid
        msg = f"Absen masuk tercatat pukul {t.strftime('%H:%M:%S')}"
        if att["late_minutes"]:
            msg += f" (terlambat {att['late_minutes']} menit)"
            if user.get("supervisor_id"):
                notify(user["supervisor_id"], "Anggota Terlambat",
                       f"{user['name']} terlambat {att['late_minutes']} menit ({work_date.isoformat()})", "late")
    else:
        open_att = one(db.execute(
            """SELECT * FROM attendance WHERE user_id=? AND clock_in IS NOT NULL AND clock_out IS NULL
               ORDER BY clock_in DESC LIMIT 1""", (user["id"],)))
        if not open_att or t - parse_dt(open_att["clock_in"]) > timedelta(hours=24):
            raise ApiError("Anda belum absen masuk. Jika lupa absen, ajukan koreksi absen.", 409, "not_clocked_in")
        if t < parse_dt(open_att["clock_in"]):
            raise ApiError("Waktu absen pulang tidak boleh sebelum absen masuk")
        old_flags = json.loads(open_att["flags"] or "[]")
        att = dict(open_att, clock_out=t_iso)
        compute_metrics(att)
        db.execute(
            """UPDATE attendance SET clock_out=?, out_lat=?, out_lng=?, out_acc=?, out_distance=?, out_photo=?,
               out_face_score=?, out_method=?, out_offline=?, early_leave_minutes=?, work_minutes=?,
               overtime_minutes=?, flags=? WHERE id=?""",
            (t_iso, gps.get("lat"), gps.get("lng"), gps.get("accuracy"), distance, photo_path, face_score, method,
             int(offline), att["early_leave_minutes"], att["work_minutes"], att["overtime_minutes"],
             json.dumps(sorted(set(old_flags + flags))), open_att["id"]))
        att_id = open_att["id"]
        msg = f"Absen pulang tercatat pukul {t.strftime('%H:%M:%S')} — total kerja {fmt_minutes(att['work_minutes'])}"
        if att["overtime_minutes"]:
            att_shift = get_shift(open_att["shift_id"])
            start_ot = (shift_window(parse_date(open_att["work_date"]), att_shift)[1] if att_shift
                        else parse_dt(open_att["clock_in"]))
            dup = db.execute("SELECT 1 FROM overtime_requests WHERE user_id=? AND work_date=? AND auto_generated=1",
                             (user["id"], open_att["work_date"])).fetchone()
            if not dup:
                db.execute(
                    """INSERT INTO overtime_requests(user_id, work_date, start_time, end_time, minutes, reason,
                       auto_generated, created_at) VALUES (?,?,?,?,?,?,1,?)""",
                    (user["id"], open_att["work_date"], start_ot.strftime("%H:%M"), t.strftime("%H:%M"),
                     att["overtime_minutes"], "Lembur terdeteksi otomatis dari jam absen pulang", now().isoformat()))
                notify_approvers(user, "Persetujuan Lembur",
                                 f"{user['name']} lembur {fmt_minutes(att['overtime_minutes'])} pada {open_att['work_date']}")
            msg += f", lembur terdeteksi {fmt_minutes(att['overtime_minutes'])} (menunggu persetujuan)"

    notify(user["id"], "Absen Berhasil", msg, "attendance")
    audit(f"absen_{'masuk' if kind == 'in' else 'pulang'}", "attendance", att_id,
          after={"time": t_iso, "method": method, "offline": offline, "distance": distance, "flags": flags},
          user_id=user["id"])
    db.commit()
    result = one(db.execute("SELECT * FROM attendance WHERE id=?", (att_id,)))
    result["flags"] = json.loads(result["flags"])
    return {"message": msg, "attendance": result, "flags": [GPS_FLAG_LABELS.get(f, f) for f in flags]}


@bp.get("/attendance/today")
@auth_required()
def today():
    u = g.user
    db = get_db()
    t = now()
    open_att = one(db.execute(
        """SELECT * FROM attendance WHERE user_id=? AND clock_in IS NOT NULL AND clock_out IS NULL
           ORDER BY clock_in DESC LIMIT 1""", (u["id"],)))
    if open_att and t - parse_dt(open_att["clock_in"]) > timedelta(hours=24):
        open_att = None
    work_date, sh = resolve_work_day(u, t)
    if open_att:
        work_date = parse_date(open_att["work_date"])
        sh = get_shift(open_att["shift_id"])
    else:
        sh = sh or shift_for(u, t.date())
    rec = open_att or attendance_on(u["id"], work_date)
    if rec and isinstance(rec.get("flags"), str):
        rec["flags"] = json.loads(rec["flags"])
    window = None
    if sh:
        s, e = shift_window(work_date, sh)
        window = {"start": s.isoformat(), "end": e.isoformat()}
    hol = is_holiday(t.date())
    locs = rows(db.execute("SELECT id, name, address, lat, lng, radius_m FROM locations WHERE active=1"))
    return ok({
        "server_time": t.isoformat(), "work_date": work_date.isoformat(), "shift": sh, "window": window,
        "attendance": rec, "leave": approved_leave_on(u["id"], t.date()), "holiday": hol[0] if hol else None,
        "locations": locs, "leave_balance": leave_balance(u),
        "next_action": "out" if (rec and rec.get("clock_in") and not rec.get("clock_out")) else
                       ("done" if rec and rec.get("clock_out") else "in"),
    })


@bp.post("/attendance/clock")
@auth_required()
def clock():
    u = g.user
    enforce_device(u)
    data = body()
    kind = data.get("type")
    if kind not in ("in", "out"):
        raise ApiError("Jenis absen tidak valid")
    t, offline = _event_time(data.get("offline"))
    return ok(record_clock(u, kind, data, t, offline))


@bp.get("/attendance/history")
@auth_required()
def history():
    month = request.args.get("month") or now().strftime("%Y-%m")
    uid = request.args.get("user_id", type=int)
    u = g.user
    if uid and uid != u["id"]:
        target = one(get_db().execute("SELECT * FROM users WHERE id=?", (uid,)))
        if not target or not (u["role"] == "admin" or target.get("supervisor_id") == u["id"]):
            raise ApiError("Tidak berhak melihat data ini", 403)
        u = target
    return ok(month_recap(u, month))


# ---------------------------------------------------------------- integrasi mesin fingerprint
@bp.post("/integrations/fingerprint")
def fingerprint_push():
    """Endpoint untuk mesin sidik jari (mis. ZKTeco/Solution via middleware).
    Header: X-API-Key. Body: {"nip": "...", "type": "in"|"out"|"auto", "timestamp": ISO opsional, "device_sn": "..."}"""
    key = request.headers.get("X-API-Key", "")
    expected = setting("fingerprint_api_key", "")
    if not expected or key != expected:
        raise ApiError("API key mesin fingerprint tidak valid", 401)
    data = body()
    db = get_db()
    u = one(db.execute("SELECT * FROM users WHERE nip=? AND active=1", (data.get("nip"),)))
    if not u:
        raise ApiError("NIP tidak ditemukan", 404)
    t = now()
    if data.get("timestamp"):
        ts = parse_dt(data["timestamp"])
        if timedelta(0) <= t - ts <= MAX_OFFLINE_AGE:
            t = ts.replace(microsecond=0)
    kind = data.get("type") or "auto"
    if kind == "auto":
        open_att = db.execute("SELECT 1 FROM attendance WHERE user_id=? AND clock_in IS NOT NULL AND clock_out IS NULL "
                              "AND clock_in >= ?", (u["id"], (t - timedelta(hours=20)).isoformat())).fetchone()
        kind = "out" if open_att else "in"
    g.user = u
    res = record_clock(u, kind, {"method": "fingerprint", "device_sn": data.get("device_sn")}, t,
                       trusted_method="fingerprint")
    return ok(res)
