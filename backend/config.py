import os
from datetime import timedelta, timezone

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(BASE_DIR)
FRONTEND_DIR = os.path.join(ROOT_DIR, "frontend")
DATA_DIR = os.environ.get("ABSENSI_DATA_DIR", os.path.join(BASE_DIR, "data"))
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
DB_PATH = os.environ.get("ABSENSI_DB", os.path.join(DATA_DIR, "absensi.db"))
DATASET_DIR = os.environ.get("ABSENSI_DATASET_DIR", os.path.join(ROOT_DIR, "dataset"))
SELFIE_DB_PATH = os.environ.get("ABSENSI_SELFIE_DB", os.path.join(ROOT_DIR, "foto_absensi.db"))

# Indonesia tidak memakai DST, jadi offset tetap aman (WITA = UTC+8).
TZ_OFFSET_HOURS = int(os.environ.get("ABSENSI_TZ_OFFSET", "8"))
TZ = timezone(timedelta(hours=TZ_OFFSET_HOURS))
TZ_LABEL = os.environ.get("ABSENSI_TZ_LABEL", "WITA")

TOKEN_TTL_HOURS = int(os.environ.get("ABSENSI_TOKEN_TTL_HOURS", "720"))

APP_NAME = "Absensi Satpam PTPN"
HTTPS_PORT = int(os.environ.get("ABSENSI_HTTPS_PORT", "5443"))

DEFAULT_ADMIN = {
    "username": "admin",
    "password": "Admin@12345",
    "pin": "123456",
    "name": "Administrator HR",
    "email": "admin@ptpn.co.id",
}


def ensure_dirs():
    for d in (DATA_DIR, UPLOAD_DIR):
        os.makedirs(d, exist_ok=True)
