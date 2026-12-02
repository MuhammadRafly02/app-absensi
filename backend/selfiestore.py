"""Database foto absensi (selfie masuk/pulang) terpisah: foto_absensi.db di folder utama proyek.

Kunci = path relatif yang sama dengan kolom in_photo/out_photo di tabel attendance, sehingga riwayat absensi tidak
berubah. Isi foto dienkripsi dengan kunci yang sama dengan template wajah (backend/data/face.key). Cadangkan
foto_absensi.db bersama absensi.db dan face.key.
"""
import os
import re
import sqlite3
import threading
from contextlib import closing

import config
from facedb import fernet

_lock = threading.Lock()
PREFIX = "selfie_"
SCHEMA = """CREATE TABLE IF NOT EXISTS foto_absensi (
    path TEXT PRIMARY KEY,
    user_id INTEGER,
    jenis TEXT,
    foto BLOB NOT NULL,
    dibuat TEXT NOT NULL
)"""


def db_path():
    return config.SELFIE_DB_PATH


def _conn():
    os.makedirs(os.path.dirname(db_path()), exist_ok=True)
    c = sqlite3.connect(db_path(), timeout=15)
    c.execute(SCHEMA)
    return c


def is_selfie(rel):
    return os.path.basename(rel or "").startswith(PREFIX)


def put(rel, raw, when):
    m = re.match(rf"{PREFIX}(\d+)_(in|out)_", os.path.basename(rel))
    user_id, kind = (int(m.group(1)), m.group(2)) if m else (None, None)
    with _lock, closing(_conn()) as c, c:
        c.execute("INSERT OR REPLACE INTO foto_absensi(path, user_id, jenis, foto, dibuat) VALUES (?,?,?,?,?)",
                  (rel, user_id, kind, fernet().encrypt(raw), when))


def get(rel):
    """Isi foto asli (terdekripsi) atau None."""
    if not is_selfie(rel):
        return None
    with _lock, closing(_conn()) as c:
        r = c.execute("SELECT foto FROM foto_absensi WHERE path=?", (rel,)).fetchone()
    return fernet().decrypt(bytes(r[0])) if r else None


def delete(*rels):
    rels = [r for r in rels if r and is_selfie(r)]
    if rels:
        with _lock, closing(_conn()) as c, c:
            c.executemany("DELETE FROM foto_absensi WHERE path=?", [(r,) for r in rels])


def migrate_files(when):
    """Pindahkan selfie lama di uploads/ ke database foto, lalu hapus berkasnya. Aman dijalankan berulang."""
    root = config.UPLOAD_DIR
    moved = 0
    _conn().close()  # pastikan foto_absensi.db ada sejak server pertama kali dijalankan
    if not os.path.isdir(root):
        return moved
    for sub in os.listdir(root):
        folder = os.path.join(root, sub)
        if not os.path.isdir(folder):
            continue
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            if not name.startswith(PREFIX) or not os.path.isfile(path):
                continue
            with open(path, "rb") as f:
                put(f"{sub}/{name}", f.read(), when)
            os.remove(path)
            moved += 1
    return moved
