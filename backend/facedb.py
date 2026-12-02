"""Penyimpanan template wajah (embedding) terenkripsi dan pencocokan 1:N.

Yang disimpan hanya vektor 128 angka per sampel, bukan foto pendaftaran. Vektor dienkripsi (Fernet/AES) dengan
kunci di data/face.key (atau variabel lingkungan ABSENSI_FACE_KEY) sehingga isi database saja tidak cukup untuk
membaca template. Cadangkan face.key bersama database; tanpa kunci, template tidak dapat dibaca.
"""
import os

import numpy as np
from cryptography.fernet import Fernet, InvalidToken

import config
import face_engine


def _fernet():
    key = os.environ.get("ABSENSI_FACE_KEY")
    if not key:
        path = os.path.join(config.DATA_DIR, "face.key")
        if not os.path.exists(path):
            os.makedirs(config.DATA_DIR, exist_ok=True)
            with open(path, "wb") as f:
                f.write(Fernet.generate_key())
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
        with open(path, "rb") as f:
            key = f.read().strip()
    return Fernet(key)


def fernet():
    return _fernet()


def save(db, user_id, embeddings, created_at):
    """Ganti seluruh template pegawai dengan embedding baru (transaksi dilakukan pemanggil)."""
    f = _fernet()
    db.execute("DELETE FROM face_templates WHERE user_id=?", (user_id,))
    for e in embeddings:
        db.execute("INSERT INTO face_templates(user_id, embedding, model, created_at) VALUES (?,?,?,?)",
                   (user_id, f.encrypt(np.asarray(e, dtype=np.float32).tobytes()), face_engine.MODEL_NAME, created_at))


def load_all(db):
    """{user_id: array (n, 128)} untuk semua template yang dapat didekripsi."""
    f = _fernet()
    out = {}
    for r in db.execute("SELECT user_id, embedding FROM face_templates WHERE model=? ORDER BY id",
                        (face_engine.MODEL_NAME,)).fetchall():
        try:
            vec = np.frombuffer(f.decrypt(bytes(r["embedding"])), dtype=np.float32)
        except InvalidToken:
            continue
        if vec.size == 128:
            out.setdefault(r["user_id"], []).append(vec)
    return {uid: np.vstack(v) for uid, v in out.items()}


def counts(db):
    return {r["user_id"]: r["n"] for r in db.execute("SELECT user_id, COUNT(*) AS n FROM face_templates GROUP BY user_id")}


def delete(db, user_id):
    db.execute("DELETE FROM face_templates WHERE user_id=?", (user_id,))


def identify(query, gallery, threshold, margin):
    """Cocokkan satu embedding dengan semua pegawai terdaftar (skor per pegawai = cosine tertinggi).
    Hasil: (status, user_id, skor_terbaik, skor_kedua) dengan status
      match     : skor >= threshold dan unggul dari pegawai lain minimal `margin`
      ambiguous : skor >= threshold tetapi pegawai lain nyaris sama (ditolak, tidak dipaksa memilih)
      unknown   : tidak ada yang mencapai threshold
    """
    if not gallery:
        return "unknown", None, 0.0, 0.0
    scores = sorted(((float((G @ query).max()), uid) for uid, G in gallery.items()), reverse=True)
    best, uid = scores[0]
    second = scores[1][0] if len(scores) > 1 else -1.0
    if best < threshold:
        return "unknown", None, best, second
    if second >= best - margin:
        return "ambiguous", uid, best, second
    return "match", uid, best, second
