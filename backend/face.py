"""Verifikasi selfie: deteksi wajah, liveness sederhana, dan pencocokan dengan foto referensi.

Menggunakan OpenCV (Haar cascade + histogram LBP). Untuk akurasi tingkat produksi,
fungsi `match_face` dapat diganti dengan layanan seperti AWS Rekognition / ML Kit.
"""
try:
    import cv2
    import numpy as np

    _CASCADE = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    AVAILABLE = not _CASCADE.empty()
except Exception:  # pragma: no cover - OpenCV opsional
    cv2 = np = _CASCADE = None
    AVAILABLE = False


def _decode(raw):
    arr = np.frombuffer(raw, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
    if img is None:
        return None
    h, w = img.shape[:2]
    scale = 480 / max(h, w)
    if scale < 1:
        img = cv2.resize(img, (int(w * scale), int(h * scale)))
    return cv2.equalizeHist(img)


def _faces(gray):
    return _CASCADE.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(60, 60))


def _largest_face(gray):
    faces = _faces(gray)
    if len(faces) == 0:
        return None
    x, y, w, h = max(faces, key=lambda f: f[2] * f[3])
    return cv2.resize(gray[y:y + h, x:x + w], (128, 128))


def analyze(photo_raw, frames_raw=()):
    """Kembalikan dict {available, faces, liveness_score, flags}."""
    result = {"available": AVAILABLE, "faces": None, "liveness_score": None, "flags": []}
    if not AVAILABLE or not photo_raw:
        return result
    gray = _decode(photo_raw)
    if gray is None:
        result["flags"].append("wajah_tidak_jelas")
        return result
    n = len(_faces(gray))
    result["faces"] = n
    if n == 0:
        result["flags"].append("wajah_tidak_jelas")

    imgs = [g for g in (_decode(f) for f in frames_raw if f) if g is not None]
    if len(imgs) >= 2:
        base = imgs[0]
        diffs = []
        for other in imgs[1:]:
            o = cv2.resize(other, (base.shape[1], base.shape[0]))
            diffs.append(float(np.mean(cv2.absdiff(base, o))))
        score = round(max(diffs), 2)
        result["liveness_score"] = score
        # Foto statis (dicetak / di layar lain yang diam) menghasilkan selisih frame sangat kecil.
        if score < 1.5:
            result["flags"].append("liveness_lemah")
    return result


def match_face(ref_raw, photo_raw):
    """Skor kemiripan 0..100 berbasis histogram LBP (indikatif, bukan biometrik forensik)."""
    if not AVAILABLE or not ref_raw or not photo_raw:
        return None
    a, b = _decode(ref_raw), _decode(photo_raw)
    if a is None or b is None:
        return None
    fa, fb = _largest_face(a), _largest_face(b)
    if fa is None or fb is None:
        return None
    ha, hb = _lbp_hist(fa), _lbp_hist(fb)
    corr = cv2.compareHist(ha, hb, cv2.HISTCMP_CORREL)
    return round(max(0.0, float(corr)) * 100, 1)


def _lbp_hist(face):
    f = face.astype(np.int16)
    c = f[1:-1, 1:-1]
    code = np.zeros_like(c, dtype=np.uint8)
    neighbors = [f[:-2, :-2], f[:-2, 1:-1], f[:-2, 2:], f[1:-1, 2:], f[2:, 2:], f[2:, 1:-1], f[2:, :-2], f[1:-1, :-2]]
    for i, n in enumerate(neighbors):
        code |= ((n >= c).astype(np.uint8) << i)
    hists = []
    gh, gw = code.shape[0] // 4, code.shape[1] // 4
    for i in range(4):
        for j in range(4):
            cell = code[i * gh:(i + 1) * gh, j * gw:(j + 1) * gw]
            h = cv2.calcHist([cell], [0], None, [32], [0, 256])
            hists.append(cv2.normalize(h, h).flatten())
    return np.concatenate(hists).astype("float32")
