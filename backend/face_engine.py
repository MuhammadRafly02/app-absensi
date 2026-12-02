"""Pengenalan wajah berbasis embedding (vektor angka), seluruhnya berjalan lokal.

- Deteksi + landmark : YuNet (OpenCV FaceDetectorYN)
- Alignment + embedding: SFace (OpenCV FaceRecognizerSF, ArcFace-style, vektor 128 dimensi)
Kedua model berformat ONNX dan memakai OpenCV yang sudah ada, tanpa dependensi tambahan.
"""
import os
import threading
import urllib.request

import numpy as np

import config

try:
    import cv2
except Exception:  # pragma: no cover - OpenCV opsional
    cv2 = None

MODEL_DIR = os.environ.get("ABSENSI_MODEL_DIR", os.path.join(config.BASE_DIR, "models"))
_ZOO = "https://github.com/opencv/opencv_zoo/raw/main/models/"
MODELS = {
    "detector": ("face_detection_yunet_2023mar.onnx", _ZOO + "face_detection_yunet/face_detection_yunet_2023mar.onnx", 100_000),
    "recognizer": ("face_recognition_sface_2021dec.onnx", _ZOO + "face_recognition_sface/face_recognition_sface_2021dec.onnx", 10_000_000),
}
MODEL_NAME = "sface-2021dec"

# Batas kualitas gambar wajah (menolak foto yang berisiko menghasilkan embedding tidak andal)
MIN_DET_SCORE = 0.80
MIN_FACE_PX = 70
MIN_SHARPNESS = 20.0
BRIGHTNESS = (35, 225)
MULTI_FACE_RATIO = 0.35  # wajah kedua dianggap "ada orang lain" bila luasnya > 35% wajah terbesar

_lock = threading.Lock()
_det = _rec = None


class FaceError(Exception):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def _path(key):
    return os.path.join(MODEL_DIR, MODELS[key][0])


def _model_ok(key):
    p = _path(key)
    return os.path.isfile(p) and os.path.getsize(p) >= MODELS[key][2]


def ensure_models():
    """Unduh model bila belum ada. Mengembalikan True bila kedua model siap."""
    os.makedirs(MODEL_DIR, exist_ok=True)
    for key, (name, url, _min) in MODELS.items():
        if _model_ok(key):
            continue
        tmp = _path(key) + ".part"
        try:
            urllib.request.urlretrieve(url, tmp)
            os.replace(tmp, _path(key))
        except Exception:
            if os.path.exists(tmp):
                os.remove(tmp)
            return False
    return all(_model_ok(k) for k in MODELS)


def available():
    return cv2 is not None and all(_model_ok(k) for k in MODELS)


def _load():
    global _det, _rec
    if _det is not None:
        return
    if cv2 is None or not ensure_models():
        raise FaceError("face_unavailable", "Model pengenalan wajah belum terpasang di server. Hubungi admin.", 503)
    _det = cv2.FaceDetectorYN.create(_path("detector"), "", (320, 320), 0.6, 0.3, 5000)
    _rec = cv2.FaceRecognizerSF.create(_path("recognizer"), "")


def decode(raw, max_side=1280):
    img = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR) if cv2 is not None and raw else None
    if img is None:
        raise FaceError("face_bad_image", "Foto tidak dapat dibaca. Gunakan file JPG/PNG yang valid.")
    h, w = img.shape[:2]
    if max(h, w) > max_side:
        k = max_side / max(h, w)
        img = cv2.resize(img, (int(w * k), int(h * k)), interpolation=cv2.INTER_AREA)
    return img


def extract(raw):
    """Foto -> (embedding ter-normalisasi float32[128], info). Menolak foto tanpa wajah, lebih dari satu orang,
    atau berkualitas rendah (kecil, buram, terlalu gelap/terang) dengan FaceError yang jelas."""
    img = decode(raw)
    _load()
    h, w = img.shape[:2]
    with _lock:
        _det.setInputSize((w, h))
        _, faces = _det.detect(img)
        faces = [] if faces is None else [f for f in faces if f[-1] >= 0.6]
        if not faces:
            raise FaceError("face_no_face", "Wajah tidak terdeteksi. Pastikan wajah terlihat jelas, menghadap kamera, dan cahaya cukup.")
        faces.sort(key=lambda f: f[2] * f[3], reverse=True)
        face = faces[0]
        if len(faces) > 1 and faces[1][2] * faces[1][3] > MULTI_FACE_RATIO * face[2] * face[3]:
            raise FaceError("face_multiple", "Terdeteksi lebih dari satu wajah. Pastikan hanya satu orang di depan kamera.")
        x, y, fw, fh = [int(round(float(v))) for v in face[:4]]
        if float(face[-1]) < MIN_DET_SCORE or fw < MIN_FACE_PX or fh < MIN_FACE_PX:
            raise FaceError("face_low_quality", "Wajah terlalu kecil atau kurang jelas. Dekatkan wajah ke kamera.")
        crop = cv2.cvtColor(img[max(y, 0):y + fh, max(x, 0):x + fw], cv2.COLOR_BGR2GRAY)
        if crop.size == 0:
            raise FaceError("face_low_quality", "Wajah terpotong di tepi foto. Posisikan wajah di tengah.")
        if not BRIGHTNESS[0] <= float(crop.mean()) <= BRIGHTNESS[1]:
            raise FaceError("face_low_quality", "Pencahayaan wajah terlalu gelap atau terlalu terang.")
        if float(cv2.Laplacian(crop, cv2.CV_64F).var()) < MIN_SHARPNESS:
            raise FaceError("face_low_quality", "Foto buram. Tahan kamera tetap dan ulangi.")
        feat = _rec.feature(_rec.alignCrop(img, face)).flatten().astype(np.float32)
    norm = float(np.linalg.norm(feat))
    if norm == 0:
        raise FaceError("face_low_quality", "Wajah tidak dapat diproses. Ulangi foto.")
    return feat / norm, {"score": round(float(face[-1]), 3), "width": fw}
