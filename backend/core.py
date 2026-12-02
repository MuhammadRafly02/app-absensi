import base64
import hashlib
import hmac
import json
import math
import os
import secrets
import time
import uuid
from datetime import date, datetime, timedelta
from functools import wraps

from flask import g, jsonify, request

import config
import selfiestore
from db import get_db, one, rows


# ---------------------------------------------------------------- waktu server
def now():
    """Waktu resmi selalu diambil dari server, bukan dari perangkat."""
    return datetime.now(config.TZ).replace(microsecond=0)


def now_iso():
    return now().isoformat()


def parse_dt(s):
    if not s:
        return None
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=config.TZ)
    return dt.astimezone(config.TZ)


def parse_date(s):
    return date.fromisoformat(s)


def combine(d, hhmm):
    h, m = map(int, hhmm.split(":"))
    return datetime(d.year, d.month, d.day, h, m, tzinfo=config.TZ)


def month_range(month):
    """'2026-12' -> (date(2026,12,1), date(2026,12,31))."""
    y, m = map(int, month.split("-"))
    start = date(y, m, 1)
    end = (date(y + (m == 12), m % 12 + 1, 1)) - timedelta(days=1)
    return start, end


def daterange(a, b):
    d = a
    while d <= b:
        yield d
        d += timedelta(days=1)


# ---------------------------------------------------------------- responses
class ApiError(Exception):
    def __init__(self, message, status=400, code=None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


def ok(data=None, **extra):
    payload = {"ok": True}
    if data is not None:
        payload["data"] = data
    payload.update(extra)
    return jsonify(payload)


def body():
    return request.get_json(silent=True) or {}


def require_fields(data, *fields):
    missing = [f for f in fields if data.get(f) in (None, "")]
    if missing:
        raise ApiError("Data wajib belum diisi: " + ", ".join(missing))


# ---------------------------------------------------------------- settings
def get_settings():
    return {r["key"]: r["value"] for r in rows(get_db().execute("SELECT key, value FROM settings"))}


def setting(key, default=None):
    r = get_db().execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r[0] if r else default


def setting_bool(key):
    return setting(key, "0") == "1"


def setting_int(key, default=0):
    try:
        return int(float(setting(key, default)))
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- auth
PUBLIC_USER_FIELDS = (
    "id", "nip", "username", "email", "name", "role", "phone", "position", "unit", "supervisor_id",
    "default_shift_id", "location_id", "base_salary", "leave_quota", "active", "device_id", "device_info",
    "device_bound_at", "face_ref_path", "created_at",
)


def public_user(u):
    return {k: u.get(k) for k in PUBLIC_USER_FIELDS} if u else None


def create_session(user_id, device_id):
    token = secrets.token_urlsafe(32)
    exp = now() + timedelta(hours=config.TOKEN_TTL_HOURS)
    get_db().execute(
        "INSERT INTO sessions(token, user_id, device_id, created_at, expires_at) VALUES (?,?,?,?,?)",
        (token, user_id, device_id, now_iso(), exp.isoformat()),
    )
    return token


def current_token():
    h = request.headers.get("Authorization", "")
    if h.startswith("Bearer "):
        return h[7:].strip()
    return request.args.get("token")


def load_user_from_token():
    token = current_token()
    if not token:
        return None
    db = get_db()
    s = one(db.execute("SELECT * FROM sessions WHERE token=?", (token,)))
    if not s or parse_dt(s["expires_at"]) < now():
        return None
    u = one(db.execute("SELECT * FROM users WHERE id=? AND active=1", (s["user_id"],)))
    if u:
        g.session = s
    return u


def auth_required(*roles):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            u = load_user_from_token()
            if not u:
                raise ApiError("Sesi berakhir, silakan login kembali", 401, "unauthorized")
            if roles and u["role"] not in roles:
                raise ApiError("Anda tidak memiliki akses ke fitur ini", 403, "forbidden")
            g.user = u
            return fn(*a, **kw)
        return wrapper
    return deco


def enforce_device(user):
    """Pembatasan perangkat: satpam hanya boleh memakai perangkat yang terdaftar."""
    if user["role"] == "admin" or not setting_bool("device_binding"):
        return
    sess_dev = g.get("session", {}).get("device_id")
    if user.get("device_id") and sess_dev != user["device_id"]:
        raise ApiError("Perangkat ini tidak terdaftar untuk akun Anda. Hubungi admin untuk reset perangkat.",
                       403, "device_mismatch")


# ---------------------------------------------------------------- audit & notifikasi
def audit(action, entity, entity_id=None, before=None, after=None, user_id=None):
    uid = user_id if user_id is not None else (g.user["id"] if g.get("user") else None)
    get_db().execute(
        """INSERT INTO audit_logs(user_id, action, entity, entity_id, before, after, ip, user_agent, created_at)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (uid, action, entity, None if entity_id is None else str(entity_id),
         json.dumps(_scrub(before), default=str) if before is not None else None,
         json.dumps(_scrub(after), default=str) if after is not None else None,
         request.headers.get("X-Forwarded-For", request.remote_addr) if request else None,
         (request.headers.get("User-Agent") or "")[:250] if request else None,
         now_iso()),
    )


def _scrub(d):
    if isinstance(d, dict):
        return {k: ("***" if k in ("password_hash", "pin_hash", "password", "pin") else v) for k, v in d.items()}
    return d


def notify(user_id, title, body_text, ntype="info"):
    get_db().execute(
        "INSERT INTO notifications(user_id, title, body, type, created_at) VALUES (?,?,?,?,?)",
        (user_id, title, body_text, ntype, now_iso()),
    )


def notify_approvers(employee, title, body_text, ntype="request"):
    db = get_db()
    targets = {r[0] for r in db.execute("SELECT id FROM users WHERE role='admin' AND active=1")}
    if employee.get("supervisor_id"):
        targets.add(employee["supervisor_id"])
    targets.discard(employee["id"])
    for t in targets:
        notify(t, title, body_text, ntype)


def check_login_identifiers(db, user_id, username=None, email=None, nip=None):
    """Login mencari NIP/username/email sekaligus, jadi ketiganya tidak boleh bertabrakan antar pegawai
    (mencegah satu orang mengambil alih identitas login orang lain)."""
    for label, val in (("Username", username), ("Email", email), ("NIP", nip)):
        if not val:
            continue
        hit = db.execute(
            "SELECT 1 FROM users WHERE id IS NOT ? AND (lower(nip)=? OR lower(username)=? OR lower(email)=?)",
            (user_id, val.lower(), val.lower(), val.lower())).fetchone()
        if hit:
            raise ApiError(f"{label} sudah dipakai pegawai lain", 409)


def normalize_photo(data_url, max_bytes=6 * 1024 * 1024, max_dim=1024):
    """Validasi gambar sebenarnya (bukan hanya ekstensi) lalu ubah ke JPEG ukuran wajar. Mengembalikan bytes JPEG."""
    from io import BytesIO

    from PIL import Image, ImageOps, UnidentifiedImageError
    try:
        raw = bytes(data_url) if isinstance(data_url, (bytes, bytearray)) else decode_data_url(data_url)
    except Exception:
        raise ApiError("Data foto tidak valid")
    if not raw or len(raw) > max_bytes:
        raise ApiError("Ukuran foto terlalu besar (maks 6 MB)" if raw else "Foto kosong")
    try:
        im = ImageOps.exif_transpose(Image.open(BytesIO(raw))).convert("RGB")
    except (UnidentifiedImageError, OSError):
        raise ApiError("File bukan gambar yang valid (gunakan JPG, PNG, atau WEBP)")
    im.thumbnail((max_dim, max_dim))
    out = BytesIO()
    im.save(out, "JPEG", quality=88)
    return out.getvalue()


def can_approve(approver, employee):
    if approver["role"] == "admin":
        return True
    return approver["role"] == "atasan" and employee.get("supervisor_id") == approver["id"]


# ---------------------------------------------------------------- file upload
def _parse_data_url(data_url, max_bytes):
    if "," in data_url and data_url.startswith("data:"):
        header, b64 = data_url.split(",", 1)
        mime = header[5:].split(";")[0]
    else:
        b64, mime = data_url, "image/jpeg"
    ext = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "application/pdf": "pdf"}.get(mime)
    if not ext:
        raise ApiError("Format file tidak didukung (gunakan JPG, PNG, WEBP, atau PDF)")
    raw = base64.b64decode(b64)
    if len(raw) > max_bytes:
        raise ApiError("Ukuran file terlalu besar (maks 6 MB)")
    return raw, ext


def save_data_url(data_url, prefix, max_bytes=6 * 1024 * 1024):
    """Simpan file base64 (data URL) ke folder uploads, kembalikan path relatif."""
    if not data_url:
        return None
    raw, ext = _parse_data_url(data_url, max_bytes)
    sub = now().strftime("%Y%m")
    folder = os.path.join(config.UPLOAD_DIR, sub)
    os.makedirs(folder, exist_ok=True)
    name = f"{prefix}_{uuid.uuid4().hex}.{ext}"
    with open(os.path.join(folder, name), "wb") as f:
        f.write(raw)
    return f"{sub}/{name}"


def save_selfie(data_url, prefix, max_bytes=6 * 1024 * 1024):
    """Simpan selfie absensi ke database foto terpisah (foto_absensi.db), kembalikan path relatif sebagai kunci."""
    if not data_url:
        return None
    raw, ext = _parse_data_url(data_url, max_bytes)
    rel = f"{now().strftime('%Y%m')}/{prefix}_{uuid.uuid4().hex}.{ext}"
    selfiestore.put(rel, raw, now().isoformat(timespec="seconds"))
    return rel


def read_upload(rel):
    """Isi berkas upload: dari database foto absensi bila selfie, selain itu dari folder uploads. None jika tidak ada."""
    if not rel:
        return None
    data = selfiestore.get(rel)
    if data is not None:
        return data
    root = os.path.normpath(config.UPLOAD_DIR)
    path = os.path.normpath(os.path.join(root, rel))
    if path.startswith(root + os.sep) and os.path.isfile(path):
        with open(path, "rb") as f:
            return f.read()
    return None


def decode_data_url(data_url):
    if not data_url:
        return None
    b64 = data_url.split(",", 1)[1] if data_url.startswith("data:") else data_url
    return base64.b64decode(b64)


# ---------------------------------------------------------------- geolokasi
def haversine_m(lat1, lng1, lat2, lng2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def nearest_location(lat, lng, location_id=None):
    db = get_db()
    if location_id:
        locs = rows(db.execute("SELECT * FROM locations WHERE id=? AND active=1", (location_id,)))
    else:
        locs = rows(db.execute("SELECT * FROM locations WHERE active=1"))
    best = None
    for loc in locs:
        d = haversine_m(lat, lng, loc["lat"], loc["lng"])
        if best is None or d < best[1]:
            best = (loc, d)
    return best


HARD_GPS_FLAGS = {"perpindahan_mustahil", "lokasi_kedaluwarsa", "mock_terdeteksi"}

GPS_FLAG_LABELS = {
    "akurasi_tidak_valid": "Akurasi GPS tidak valid",
    "akurasi_rendah": "Akurasi GPS rendah (>100 m)",
    "lokasi_kedaluwarsa": "Data lokasi kedaluwarsa / di-cache",
    "koordinat_statis": "Koordinat identik di semua sampel (indikasi fake GPS)",
    "koordinat_identik": "Koordinat sama persis dengan absen sebelumnya",
    "perpindahan_mustahil": "Perpindahan lokasi tidak masuk akal",
    "mock_terdeteksi": "Aplikasi lokasi palsu terdeteksi",
    "liveness_lemah": "Liveness selfie lemah (gambar tidak bergerak)",
    "wajah_tidak_jelas": "Wajah tidak terdeteksi dengan jelas",
    "offline": "Absen tersimpan offline lalu disinkronkan",
    "di_luar_radius": "Di luar radius lokasi",
}


def detect_fake_gps(user_id, gps):
    """Heuristik deteksi fake GPS di sisi server. Mengembalikan daftar flag."""
    flags = []
    acc = gps.get("accuracy")
    if acc is None or acc <= 0:
        flags.append("akurasi_tidak_valid")
    elif acc > 100:
        flags.append("akurasi_rendah")

    pos_ts, dev_now = gps.get("timestamp"), gps.get("device_now")
    if pos_ts and dev_now and (dev_now - pos_ts) > 120000:
        flags.append("lokasi_kedaluwarsa")

    samples = gps.get("samples") or []
    if len(samples) >= 3:
        uniq = {(round(s[0], 7), round(s[1], 7), round(s[2] or 0, 2)) for s in samples}
        if len(uniq) == 1:
            flags.append("koordinat_statis")

    if gps.get("mock"):
        flags.append("mock_terdeteksi")

    db = get_db()
    prev = one(db.execute(
        """SELECT * FROM (
             SELECT clock_in AS t, in_lat AS lat, in_lng AS lng FROM attendance WHERE user_id=? AND in_lat IS NOT NULL
             UNION ALL
             SELECT clock_out AS t, out_lat AS lat, out_lng AS lng FROM attendance WHERE user_id=? AND out_lat IS NOT NULL
           ) ORDER BY t DESC LIMIT 1""",
        (user_id, user_id),
    ))
    if prev and prev["lat"] is not None:
        lat, lng = gps["lat"], gps["lng"]
        if round(prev["lat"], 7) == round(lat, 7) and round(prev["lng"], 7) == round(lng, 7):
            flags.append("koordinat_identik")
        dt_h = max((now() - parse_dt(prev["t"])).total_seconds() / 3600, 1 / 60)
        speed = haversine_m(prev["lat"], prev["lng"], lat, lng) / 1000 / dt_h
        if speed > 250:
            flags.append("perpindahan_mustahil")
    return flags


# ---------------------------------------------------------------- QR / NFC
QR_PREFIX = "PTPNABS"
QR_WINDOW = 30


def dynamic_code(secret, window=None):
    w = window if window is not None else int(time.time() // QR_WINDOW)
    return hmac.new(secret.encode(), str(w).encode(), hashlib.sha256).hexdigest()[:10]


def qr_payload(loc, dynamic=False):
    code = dynamic_code(loc["qr_secret"]) if dynamic else loc["qr_secret"]
    return f"{QR_PREFIX}:{loc['id']}:{'D' if dynamic else 'S'}:{code}"


def verify_checkpoint(code, method, at=None):
    """Validasi isi QR/NFC (at = waktu pemindaian untuk absen offline). Mengembalikan lokasi yang cocok."""
    try:
        prefix, loc_id, kind, value = code.strip().split(":", 3)
        assert prefix == QR_PREFIX
        loc_id = int(loc_id)
    except Exception:
        raise ApiError(f"Kode {method.upper()} tidak dikenali")
    loc = one(get_db().execute("SELECT * FROM locations WHERE id=? AND active=1", (loc_id,)))
    if not loc:
        raise ApiError("Lokasi pada kode tidak ditemukan")
    if method == "nfc":
        valid = kind == "N" and hmac.compare_digest(value, loc["nfc_code"])
    elif kind == "S":
        valid = hmac.compare_digest(value, loc["qr_secret"])
    elif kind == "D":
        w = int((at.timestamp() if at else time.time()) // QR_WINDOW)
        valid = any(hmac.compare_digest(value, dynamic_code(loc["qr_secret"], w + i)) for i in (-1, 0, 1))
    else:
        valid = False
    if not valid:
        raise ApiError(f"Kode {method.upper()} tidak valid atau sudah kedaluwarsa")
    return loc


# ---------------------------------------------------------------- shift & jadwal
def get_shift(shift_id):
    if not shift_id:
        return None
    return one(get_db().execute("SELECT * FROM shifts WHERE id=?", (shift_id,)))


def is_holiday(d):
    return get_db().execute("SELECT name FROM holidays WHERE date=?", (d.isoformat(),)).fetchone()


def shift_for(user, d):
    """Shift pegawai pada tanggal d. Jadwal spesifik > shift default. None = libur."""
    db = get_db()
    s = db.execute("SELECT shift_id FROM schedules WHERE user_id=? AND work_date=?",
                   (user["id"], d.isoformat())).fetchone()
    if s is not None:
        return get_shift(s[0])
    if is_holiday(d) and user["role"] != "satpam":
        return None
    return get_shift(user.get("default_shift_id"))


def shift_window(d, shift):
    start = combine(d, shift["start_time"])
    end = combine(d, shift["end_time"])
    if end <= start:
        end += timedelta(days=1)
    return start, end


def resolve_work_day(user, t):
    """Tentukan tanggal kerja + shift untuk waktu absen masuk t (mendukung shift malam lintas hari)."""
    early = timedelta(minutes=setting_int("early_clock_in_minutes", 120))
    best = None
    for off in (-1, 0, 1):
        d = t.date() + timedelta(days=off)
        sh = shift_for(user, d)
        if not sh:
            continue
        start, end = shift_window(d, sh)
        if start - early <= t <= end:
            dist = abs((t - start).total_seconds())
            if best is None or dist < best[2]:
                best = (d, sh, dist)
    if best:
        return best[0], best[1]
    return t.date(), None


def approved_leave_on(user_id, d):
    return one(get_db().execute(
        """SELECT * FROM leave_requests WHERE user_id=? AND status='approved'
           AND start_date<=? AND end_date>=? LIMIT 1""",
        (user_id, d.isoformat(), d.isoformat()),
    ))


def compute_metrics(att):
    """Hitung keterlambatan, pulang cepat, jam kerja, dan lembur terdeteksi."""
    sh = get_shift(att.get("shift_id"))
    cin, cout = parse_dt(att.get("clock_in")), parse_dt(att.get("clock_out"))
    late = early = work = ot = 0
    if sh and cin:
        start, end = shift_window(parse_date(att["work_date"]), sh)
        diff = int((cin - start).total_seconds() // 60)
        late = diff if diff > sh["tolerance_min"] else 0
        if cout:
            early = max(0, int((end - cout).total_seconds() // 60))
            extra = int((cout - end).total_seconds() // 60)
            ot = extra if extra >= setting_int("overtime_min_minutes", 30) else 0
    elif cin and cout:
        # hari libur / tanpa shift: seluruh jam kerja dianggap kandidat lembur
        ot = int((cout - cin).total_seconds() // 60)
    if cin and cout:
        work = max(0, int((cout - cin).total_seconds() // 60))
    att.update(
        late_minutes=max(0, late), early_leave_minutes=early, work_minutes=work, overtime_minutes=max(0, ot),
        status="terlambat" if late > 0 else "hadir",
    )
    return att


def fmt_minutes(m):
    m = int(m or 0)
    return f"{m // 60}j {m % 60:02d}m"
