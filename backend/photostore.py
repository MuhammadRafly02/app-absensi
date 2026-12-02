"""Database foto pegawai terpisah (dataset/foto_pegawai.db).

Satu baris per pegawai, kunci = ID pegawai (NIP) yang sama dengan kolom id_pegawai di dataset/pegawai.xlsx.
Foto (JPEG) dienkripsi dengan kunci yang sama dengan template wajah (backend/data/face.key). Foto di Excel dibangun
ulang dari database ini setiap kali data pegawai berubah, sehingga keduanya selalu sama.
"""
import os
import re
import sqlite3
import threading
from contextlib import closing

import config
from facedb import fernet

_lock = threading.Lock()
SCHEMA = """CREATE TABLE IF NOT EXISTS foto_pegawai (
    id_pegawai TEXT PRIMARY KEY,
    nama_pegawai TEXT,
    foto BLOB NOT NULL,
    jumlah_sampel INTEGER NOT NULL DEFAULT 0,
    sumber TEXT,
    diperbarui TEXT NOT NULL
)"""


def key(emp_id):
    return re.sub(r"\s+", " ", str(emp_id or "")).strip().upper()


def db_path():
    return os.path.join(config.DATASET_DIR, "foto_pegawai.db")


def _conn():
    os.makedirs(config.DATASET_DIR, exist_ok=True)
    c = sqlite3.connect(db_path(), timeout=15)
    c.execute(SCHEMA)
    return c


def put(emp_id, name, jpeg, samples, source, when):
    with _lock, closing(_conn()) as c, c:
        c.execute("INSERT OR REPLACE INTO foto_pegawai(id_pegawai, nama_pegawai, foto, jumlah_sampel, sumber, diperbarui) "
                  "VALUES (?,?,?,?,?,?)", (key(emp_id), name, fernet().encrypt(jpeg), samples, source, when))


def get(emp_id):
    """JPEG asli (terdekripsi) atau None."""
    with _lock, closing(_conn()) as c:
        r = c.execute("SELECT foto FROM foto_pegawai WHERE id_pegawai=?", (key(emp_id),)).fetchone()
    return fernet().decrypt(bytes(r[0])) if r else None


def delete(emp_id):
    with _lock, closing(_conn()) as c, c:
        c.execute("DELETE FROM foto_pegawai WHERE id_pegawai=?", (key(emp_id),))


def rename(old_id, new_id):
    if key(old_id) == key(new_id):
        return
    with _lock, closing(_conn()) as c, c:
        c.execute("UPDATE foto_pegawai SET id_pegawai=? WHERE id_pegawai=?", (key(new_id), key(old_id)))


def ids():
    with _lock, closing(_conn()) as c:
        return {r[0] for r in c.execute("SELECT id_pegawai FROM foto_pegawai")}
