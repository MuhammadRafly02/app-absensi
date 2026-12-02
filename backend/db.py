import os
import secrets
import sqlite3

from flask import g
from werkzeug.security import generate_password_hash

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nip TEXT UNIQUE NOT NULL,
    username TEXT UNIQUE NOT NULL,
    email TEXT UNIQUE,
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('satpam','atasan','admin')),
    password_hash TEXT NOT NULL,
    pin_hash TEXT,
    phone TEXT,
    position TEXT,
    unit TEXT,
    supervisor_id INTEGER REFERENCES users(id),
    default_shift_id INTEGER REFERENCES shifts(id),
    location_id INTEGER REFERENCES locations(id),
    base_salary INTEGER NOT NULL DEFAULT 0,
    leave_quota INTEGER NOT NULL DEFAULT 12,
    active INTEGER NOT NULL DEFAULT 1,
    device_id TEXT,
    device_info TEXT,
    device_bound_at TEXT,
    face_ref_path TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    device_id TEXT,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS locations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    address TEXT,
    lat REAL NOT NULL,
    lng REAL NOT NULL,
    radius_m INTEGER NOT NULL DEFAULT 100,
    qr_secret TEXT NOT NULL,
    nfc_code TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS shifts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    tolerance_min INTEGER NOT NULL DEFAULT 10,
    color TEXT NOT NULL DEFAULT '#2DB24A'
);
CREATE TABLE IF NOT EXISTS schedules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    work_date TEXT NOT NULL,
    shift_id INTEGER REFERENCES shifts(id),
    UNIQUE (user_id, work_date)
);
CREATE TABLE IF NOT EXISTS holidays (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS attendance (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    work_date TEXT NOT NULL,
    shift_id INTEGER REFERENCES shifts(id),
    location_id INTEGER REFERENCES locations(id),
    clock_in TEXT,
    clock_out TEXT,
    in_lat REAL, in_lng REAL, in_acc REAL, in_distance REAL,
    out_lat REAL, out_lng REAL, out_acc REAL, out_distance REAL,
    in_photo TEXT, out_photo TEXT,
    in_face_score REAL, out_face_score REAL,
    in_method TEXT, out_method TEXT,
    in_offline INTEGER NOT NULL DEFAULT 0,
    out_offline INTEGER NOT NULL DEFAULT 0,
    late_minutes INTEGER NOT NULL DEFAULT 0,
    early_leave_minutes INTEGER NOT NULL DEFAULT 0,
    work_minutes INTEGER NOT NULL DEFAULT 0,
    overtime_minutes INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'hadir',
    flags TEXT NOT NULL DEFAULT '[]',
    note TEXT,
    UNIQUE (user_id, work_date)
);
CREATE TABLE IF NOT EXISTS leave_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    type TEXT NOT NULL CHECK (type IN ('cuti','izin','sakit')),
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    days INTEGER NOT NULL,
    reason TEXT NOT NULL,
    attachment_path TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    approver_id INTEGER REFERENCES users(id),
    approver_note TEXT,
    decided_at TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS overtime_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    work_date TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    minutes INTEGER NOT NULL,
    reason TEXT NOT NULL,
    auto_generated INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    approver_id INTEGER REFERENCES users(id),
    approver_note TEXT,
    decided_at TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS correction_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    work_date TEXT NOT NULL,
    clock_in TEXT,
    clock_out TEXT,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    approver_id INTEGER REFERENCES users(id),
    approver_note TEXT,
    decided_at TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    type TEXT NOT NULL DEFAULT 'info',
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS announcements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    action TEXT NOT NULL,
    entity TEXT NOT NULL,
    entity_id TEXT,
    before TEXT,
    after TEXT,
    ip TEXT,
    user_agent TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS webauthn_credentials (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    credential_id TEXT UNIQUE NOT NULL,
    public_key TEXT NOT NULL,
    sign_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS webauthn_challenges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    purpose TEXT NOT NULL,
    challenge TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS biometric_tokens (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS face_templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    embedding BLOB NOT NULL,
    model TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_face_user ON face_templates(user_id);
CREATE INDEX IF NOT EXISTS idx_att_date ON attendance(work_date);
CREATE INDEX IF NOT EXISTS idx_notif_user ON notifications(user_id, is_read);
CREATE INDEX IF NOT EXISTS idx_audit_time ON audit_logs(created_at);
"""

DEFAULT_SETTINGS = {
    "company_name": "PT Perkebunan Nusantara",
    "unit_name": "Satuan Pengamanan (Satpam)",
    "require_selfie": "1",
    "require_face_detect": "0",
    "require_face_match": "0",
    "face_threshold": "0.45",
    "face_margin": "0.05",
    "location_configured": "0",
    "require_geofence": "1",
    "require_qr": "0",
    "require_biometric": "0",
    "block_suspicious_gps": "1",
    "device_binding": "1",
    "early_clock_in_minutes": "120",
    "overtime_min_minutes": "30",
    "late_deduction_per_minute": "1000",
    "work_days_per_month": "26",
    "fingerprint_api_key": "",
    "reminder_minutes_before": "15",
}


def connect(path=None):
    conn = sqlite3.connect(path or config.DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def get_db():
    if "db" not in g:
        if not os.path.exists(config.DB_PATH):
            init_db()  # database terhapus saat server berjalan: buat ulang otomatis
        g.db = connect()
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def rows(cur):
    return [dict(r) for r in cur.fetchall()]


def one(cur):
    r = cur.fetchone()
    return dict(r) if r else None


def init_db(seed_demo=True):
    from core import now_iso  # noqa: avoid circular import at module load

    config.ensure_dirs()
    conn = connect()
    conn.executescript(SCHEMA)
    for k, v in DEFAULT_SETTINGS.items():
        conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (k, v))
    if not conn.execute("SELECT value FROM settings WHERE key='fingerprint_api_key'").fetchone()[0]:
        conn.execute("UPDATE settings SET value=? WHERE key='fingerprint_api_key'", (secrets.token_hex(16),))

    if conn.execute("SELECT COUNT(*) FROM shifts").fetchone()[0] == 0:
        conn.executemany(
            "INSERT INTO shifts(code, name, start_time, end_time, tolerance_min, color) VALUES (?,?,?,?,?,?)",
            [
                ("P", "Shift Pagi", "06:00", "14:00", 10, "#2DB24A"),
                ("S", "Shift Siang", "14:00", "22:00", 10, "#F5A623"),
                ("M", "Shift Malam", "22:00", "06:00", 10, "#3A9AD9"),
                ("N", "Non-Shift (Kantor)", "08:00", "16:00", 15, "#7A8699"),
            ],
        )

    if conn.execute("SELECT COUNT(*) FROM locations").fetchone()[0] == 0:
        conn.execute(
            "INSERT INTO locations(name, address, lat, lng, radius_m, qr_secret, nfc_code) VALUES (?,?,?,?,?,?,?)",
            ("Kantor Pusat PTPN", "Silakan sesuaikan koordinat di menu Lokasi", 3.5952, 98.6722, 150,
             secrets.token_hex(12), secrets.token_hex(6)),
        )

    ts = now_iso()
    if not conn.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():
        a = config.DEFAULT_ADMIN
        conn.execute(
            """INSERT INTO users(nip, username, email, name, role, password_hash, pin_hash, position, unit,
               default_shift_id, location_id, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            ("ADM001", a["username"], a["email"], a["name"], "admin",
             generate_password_hash(a["password"]), generate_password_hash(a["pin"]),
             "Admin HR", "SDM & Umum", 4, 1, ts),
        )

    if seed_demo and conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1:
        cur = conn.execute(
            """INSERT INTO users(nip, username, email, name, role, password_hash, pin_hash, position, unit,
               default_shift_id, location_id, base_salary, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            ("SPV001", "danru", "danru@ptpn.co.id", "Budi Santoso", "atasan",
             generate_password_hash("Danru@123"), generate_password_hash("222222"),
             "Komandan Regu (Danru)", "Satpam", 1, 1, 5500000, ts),
        )
        spv = cur.lastrowid
        for nip, user, name, shift in (("SAT001", "satpam1", "Agus Prasetyo", 1),
                                       ("SAT002", "satpam2", "Rudi Hartono", 3)):
            conn.execute(
                """INSERT INTO users(nip, username, email, name, role, password_hash, pin_hash, position, unit,
                   supervisor_id, default_shift_id, location_id, base_salary, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (nip, user, f"{user}@ptpn.co.id", name, "satpam",
                 generate_password_hash("Satpam@123"), generate_password_hash("111111"),
                 "Anggota Satpam", "Satpam", spv, shift, 1, 4200000, ts),
            )
    conn.commit()
    conn.close()
