"""Pendaftaran wajah oleh pegawai sendiri (3–5 foto -> embedding) dan verifikasi wajah saat absen."""
import base64

import numpy as np
from flask import Blueprint, g

import face_engine
import facedb
from core import (ApiError, audit, auth_required, body, decode_data_url, normalize_photo, notify, now_iso, ok,
                  save_data_url, setting)
from dataset_sync import remove_photo, save_photo
from db import get_db, one, rows
from face_engine import FaceError
from routes.admin import discard_unused_upload, sync_dataset

bp = Blueprint("facereg", __name__, url_prefix="/api")

MIN_SAMPLES, MAX_SAMPLES = 3, 5
ENROLL_CONSISTENCY = 0.40  # tiap foto pendaftaran harus mirip rata-rata dengan foto lain (orang yang sama)


def _float_setting(key, default):
    try:
        return float(setting(key, default))
    except (TypeError, ValueError):
        return float(default)


def _thresholds():
    return _float_setting("face_threshold", 0.45), _float_setting("face_margin", 0.05)


@bp.get("/me/face")
@auth_required()
def my_face_status():
    samples = facedb.counts(get_db()).get(g.user["id"], 0)
    return ok({"enrolled": samples > 0, "samples": samples, "required": setting("require_face_match", "0") == "1",
               "engine_ready": face_engine.available(), "min_samples": MIN_SAMPLES, "max_samples": MAX_SAMPLES,
               "photo": g.user.get("face_ref_path")})


@bp.post("/me/face-enroll")
@auth_required()
def face_enroll_self():
    """Pegawai mendaftarkan wajahnya sendiri (3–5 foto kamera). Tersimpan: embedding terenkripsi + satu foto
    referensi agar admin dapat memeriksa. Pendaftaran ulang hanya bisa setelah admin menghapus data wajah."""
    db = get_db()
    u = g.user
    if facedb.counts(db).get(u["id"]):
        raise ApiError("Wajah Anda sudah terdaftar. Hubungi admin bila perlu mendaftar ulang.", 403,
                       "face_already_enrolled")
    photos = body().get("photos")
    if not isinstance(photos, list) or not MIN_SAMPLES <= len(photos) <= MAX_SAMPLES:
        raise ApiError(f"Kirim {MIN_SAMPLES}–{MAX_SAMPLES} foto wajah (sudut sedikit berbeda)", 400, "face_enroll_count")

    embs, valid, problems = [], [], []
    for i, p in enumerate(photos, 1):
        try:
            emb, _ = face_engine.extract(decode_data_url(p))
            embs.append(emb)
            valid.append(p)
        except FaceError as e:
            if e.code == "face_unavailable":
                raise ApiError(e.message, e.status, e.code)
            problems.append(f"Foto {i}: {e.message}")
        except Exception:
            problems.append(f"Foto {i}: data foto tidak valid")
    if len(embs) < MIN_SAMPLES:
        raise ApiError(f"Hanya {len(embs)} foto yang valid, minimal {MIN_SAMPLES}. " + " ".join(problems), 400,
                       "face_enroll_failed")

    m = np.vstack(embs)
    mean_other = ((m @ m.T).sum(axis=1) - 1.0) / (len(embs) - 1)
    off = [i + 1 for i, v in enumerate(mean_other) if v < ENROLL_CONSISTENCY]
    if off:
        raise ApiError("Foto tidak konsisten: wajah pada foto ke-" + ", ".join(map(str, off)) +
                       " berbeda dari foto lain. Pastikan semua foto adalah wajah Anda sendiri.", 400, "face_inconsistent")

    # satu wajah tidak boleh terhubung ke dua ID pegawai
    thr, _ = _thresholds()
    for other_id, gallery in facedb.load_all(db).items():
        if other_id != u["id"] and float((m @ gallery.T).max()) >= thr:
            raise ApiError("Wajah ini sudah terdaftar pada akun pegawai lain. Satu wajah tidak boleh terdaftar pada "
                           "dua ID. Hubungi admin.", 409, "face_duplicate")

    # satu foto referensi agar admin dapat melihat dan memeriksa siapa yang terdaftar
    jpeg = normalize_photo(valid[0])
    rel = save_data_url("data:image/jpeg;base64," + base64.b64encode(jpeg).decode(), f"face_{u['id']}_ref")
    db.execute("UPDATE users SET face_ref_path=? WHERE id=?", (rel, u["id"]))
    discard_unused_upload(db, u.get("face_ref_path"))
    facedb.save(db, u["id"], embs, now_iso())
    audit("daftar_wajah", "users", u["id"], after={"samples": len(embs), "model": face_engine.MODEL_NAME},
          user_id=u["id"])
    for a in rows(db.execute("SELECT id FROM users WHERE role='admin' AND active=1")):
        notify(a["id"], "Wajah Pegawai Terdaftar",
               f"{u['name']} ({u['nip']}) mendaftarkan wajah. Periksa fotonya di dashboard.", "security")
    db.commit()
    return ok({"samples": len(embs), "skipped": problems, "face_ref_path": rel,
               "dataset": sync_dataset(u["id"], photo=save_photo(u["nip"], jpeg, u["name"], len(embs),
                                                                "pendaftaran pegawai", now_iso()))})


@bp.get("/admin/face/status")
@auth_required("admin")
def face_status():
    db = get_db()
    n = facedb.counts(db)
    people = rows(db.execute("SELECT id, nip, name, unit, face_ref_path FROM users WHERE role!='admin' AND active=1 "
                             "ORDER BY name"))
    thr, margin = _thresholds()
    for p in people:
        p["samples"] = n.get(p["id"], 0)
    return ok({"engine_ready": face_engine.available(), "model": face_engine.MODEL_NAME, "threshold": thr,
               "margin": margin, "min_samples": MIN_SAMPLES, "max_samples": MAX_SAMPLES,
               "enabled": setting("require_face_match", "0") == "1", "people": people,
               "enrolled": sum(1 for p in people if p["samples"])})


@bp.delete("/admin/users/<int:uid>/face-enroll")
@auth_required("admin")
def face_unenroll(uid):
    """Hapus data wajah (embedding + foto referensi) agar pegawai dapat mendaftar ulang."""
    db = get_db()
    u = one(db.execute("SELECT nip, face_ref_path FROM users WHERE id=?", (uid,)))
    if not u:
        raise ApiError("Pegawai tidak ditemukan", 404)
    facedb.delete(db, uid)
    db.execute("UPDATE users SET face_ref_path=NULL WHERE id=?", (uid,))
    discard_unused_upload(db, u["face_ref_path"])
    audit("hapus_data_wajah", "users", uid)
    db.commit()
    return ok({"dataset": sync_dataset(uid, photo=remove_photo(u["nip"]))})


def verify_account_face(user, raw):
    """Verifikasi identitas saat absen: wajah pada foto harus dikenali (1:N) sebagai pemilik akun yang login.
    Mengembalikan skor kemiripan 0–100; selain itu absen ditolak dan TIDAK dicatat."""
    db = get_db()

    def reject(code, message, notify_admin=False, extra=None):
        audit("absen_ditolak_wajah", "attendance", None, after={"reason": code, **(extra or {})}, user_id=user["id"])
        if notify_admin:
            for a in rows(db.execute("SELECT id FROM users WHERE role='admin' AND active=1")):
                notify(a["id"], "Verifikasi Wajah Gagal",
                       f"Absen {user['name']} ({user['nip']}) ditolak: {message}", "security")
        db.commit()
        raise ApiError(message, 400, code)

    try:
        emb, _ = face_engine.extract(raw)
    except FaceError as e:
        reject(e.code, e.message)
    gallery = facedb.load_all(db)
    if user["id"] not in gallery:
        reject("face_not_enrolled", "Wajah Anda belum didaftarkan. Daftarkan wajah di menu Profil terlebih dahulu.")
    thr, margin = _thresholds()
    status, matched, best, second = facedb.identify(emb, gallery, thr, margin)
    extra = {"score": round(best, 3), "second": round(second, 3), "threshold": thr}
    if status == "unknown":
        reject("face_unknown", "Wajah tidak dikenali (UNKNOWN). Pastikan yang berada di depan kamera adalah Anda sendiri.",
               True, extra)
    if status == "ambiguous":
        reject("face_ambiguous", "Hasil pengenalan tidak meyakinkan (mirip dengan pegawai lain). Ulangi dengan "
               "pencahayaan lebih baik atau hubungi admin.", True, extra)
    if matched != user["id"]:
        reject("face_mismatch", "Wajah tidak sesuai dengan akun yang login. Absen dibatalkan.", True,
               {**extra, "matched_user_id": matched})
    return round(best * 100, 1)
