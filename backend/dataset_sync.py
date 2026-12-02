"""Sinkronisasi data pegawai ke dataset/pegawai.xlsx (ID pegawai = identitas unik).

Foto pegawai disimpan di database terpisah (photostore) dan ditampilkan sebagai gambar pada kolom foto_wajah
di Excel; gambar di Excel selalu dibangun ulang dari database foto.
"""
import os
import re
import shutil
import tempfile
import threading
from datetime import datetime
from io import BytesIO

from openpyxl import Workbook, load_workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.utils import get_column_letter
from PIL import Image

import config
import photostore

HEADERS = ["id_pegawai", "nama_pegawai", "departemen", "jabatan", "foto_wajah", "status_pegawai", "status_wajah"]
SHEET = "Pegawai"
PHOTO_BOX = (72, 90)  # ukuran gambar di sel Excel (piksel)
_lock = threading.Lock()


def clean_text(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def normalize_id(s):
    return clean_text(s).upper()


def save_photo(emp_id, jpeg_bytes, name="", samples=0, source="", when=""):
    """Simpan foto referensi: ke database foto (terenkripsi) dan salinan berkas dataset/foto_wajah/<ID>.jpg.
    Mengembalikan path relatif untuk kolom foto_wajah."""
    folder = os.path.join(config.DATASET_DIR, "foto_wajah")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, _photo_name(emp_id)), "wb") as f:
        f.write(jpeg_bytes)
    photostore.put(emp_id, name, jpeg_bytes, samples, source, when or datetime.now().isoformat(timespec="seconds"))
    return f"foto_wajah/{_photo_name(emp_id)}"


def _photo_name(emp_id):
    return re.sub(r"[^A-Za-z0-9_-]", "_", normalize_id(emp_id)) + ".jpg"


def remove_photo(emp_id):
    """Hapus foto referensi (berkas dan database foto); mengembalikan '' agar kolom foto_wajah dikosongkan."""
    path = os.path.join(config.DATASET_DIR, "foto_wajah", _photo_name(emp_id))
    if os.path.isfile(path):
        os.remove(path)
    photostore.delete(emp_id)
    return ""


def xlsx_path():
    return os.path.join(config.DATASET_DIR, "pegawai.xlsx")


def _new_workbook():
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET
    ws.append(HEADERS)
    return wb


def _backup(path):
    if not os.path.exists(path):
        return
    folder = os.path.join(config.DATASET_DIR, "backup")
    os.makedirs(folder, exist_ok=True)
    shutil.copy2(path, os.path.join(folder, f"pegawai_{datetime.now():%Y%m%d_%H%M%S}.xlsx"))


def _embed_photos(ws, header):
    """Bangun ulang gambar foto pada kolom foto_wajah dari database foto (satu gambar per pegawai)."""
    ws._images = []
    if "foto_wajah" not in header or "id_pegawai" not in header:
        return
    pcol, icol = header.index("foto_wajah") + 1, header.index("id_pegawai") + 1
    ws.column_dimensions[get_column_letter(pcol)].width = 14
    available = photostore.ids()
    for r in range(2, ws.max_row + 1):
        emp = photostore.key(ws.cell(row=r, column=icol).value)
        data = photostore.get(emp) if emp in available else None
        if not data:
            continue
        im = Image.open(BytesIO(data)).convert("RGB")
        im.thumbnail((120, 150))
        buf = BytesIO()
        im.save(buf, "JPEG", quality=82)
        buf.seek(0)
        img = XLImage(buf)
        img.width, img.height = PHOTO_BOX
        ws.add_image(img, f"{get_column_letter(pcol)}{r}")
        ws.row_dimensions[r].height = PHOTO_BOX[1] * 0.76


def _write(wb, ws, header, path):
    _embed_photos(ws, header)
    _backup(path)
    fd, tmp = tempfile.mkstemp(suffix=".xlsx", dir=config.DATASET_DIR)
    os.close(fd)
    try:
        wb.save(tmp)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def upsert_employee(emp_id, name, department="", position="", status="aktif", photo=None, old_id=None, face_status=None):
    """Tambah/perbarui satu baris pegawai berdasarkan ID (old_id = ID lama bila ID diganti). Baris lain
    tidak diubah dan dataset dicadangkan dulu. Mengembalikan 'ditambah' atau 'diperbarui'."""
    emp_id = normalize_id(emp_id)
    match_ids = {emp_id, normalize_id(old_id)} - {""}
    path = xlsx_path()
    with _lock:
        os.makedirs(config.DATASET_DIR, exist_ok=True)
        if old_id:
            photostore.rename(old_id, emp_id)
        wb = load_workbook(path) if os.path.exists(path) else _new_workbook()
        ws = wb[SHEET] if SHEET in wb.sheetnames else wb.active
        header = [clean_text(c.value).lower() for c in ws[1]]
        for h in HEADERS:
            if h not in header:  # kolom yang belum ada ditambahkan tanpa menyentuh data lama
                ws.cell(row=1, column=len(header) + 1, value=h)
                header.append(h)
        col = {h: header.index(h) + 1 for h in HEADERS}
        values = {"id_pegawai": emp_id, "nama_pegawai": clean_text(name), "departemen": clean_text(department),
                  "jabatan": clean_text(position), "status_pegawai": clean_text(status)}
        if photo is not None:
            values["foto_wajah"] = photo
        if face_status is not None:
            values["status_wajah"] = face_status
        target = next((r for r in range(2, ws.max_row + 1)
                       if normalize_id(ws.cell(row=r, column=col["id_pegawai"]).value) in match_ids), None)
        action = "diperbarui" if target else "ditambah"
        if not target:
            target = ws.max_row + 1
        for k, v in values.items():
            ws.cell(row=target, column=col[k], value=v)
        _write(wb, ws, header, path)
        return action


def remove_employee(emp_id):
    """Hapus baris pegawai dari dataset (setelah cadangan) beserta fotonya di database foto.
    Mengembalikan True bila baris ditemukan."""
    emp_id = normalize_id(emp_id)
    path = xlsx_path()
    with _lock:
        photostore.delete(emp_id)
        if not os.path.exists(path):
            return False
        wb = load_workbook(path)
        ws = wb[SHEET] if SHEET in wb.sheetnames else wb.active
        header = [clean_text(c.value).lower() for c in ws[1]]
        if "id_pegawai" not in header:
            return False
        col = header.index("id_pegawai") + 1
        rows_found = [r for r in range(2, ws.max_row + 1) if normalize_id(ws.cell(row=r, column=col).value) == emp_id]
        if not rows_found:
            return False
        for r in reversed(rows_found):
            ws.delete_rows(r)
        _write(wb, ws, header, path)
        return True
