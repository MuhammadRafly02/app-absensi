import base64
import io
import json
import os
import sys
import tempfile
from datetime import timedelta

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))


@pytest.fixture()
def app(monkeypatch):
    tmp = tempfile.mkdtemp()
    import config
    monkeypatch.setattr(config, "DATA_DIR", tmp)
    monkeypatch.setattr(config, "DATASET_DIR", os.path.join(tmp, "dataset"))
    monkeypatch.setattr(config, "UPLOAD_DIR", os.path.join(tmp, "uploads"))
    monkeypatch.setattr(config, "SELFIE_DB_PATH", os.path.join(tmp, "foto_absensi.db"))
    monkeypatch.setattr(config, "DB_PATH", os.path.join(tmp, "test.db"))
    from app import create_app
    from routes import auth as auth_routes
    auth_routes._failed.clear()
    a = create_app()
    a.testing = True
    return a


@pytest.fixture()
def client(app):
    return app.test_client()


def login(client, ident, password=None, pin=None, device="dev-A"):
    r = client.post("/api/auth/login", json={"identifier": ident, "password": password, "pin": pin, "device_id": device})
    return r


def token(client, ident, password, device="dev-A"):
    r = login(client, ident, password, device=device)
    assert r.status_code == 200, r.json
    return {"Authorization": f"Bearer {r.json['data']['token']}"}


def jpeg(color=(120, 120, 120)):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color).save(buf, "JPEG")
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def setup_shift_now(app, offset_min=-30, user="satpam1"):
    """Buat shift yang dimulai offset_min menit dari sekarang dan pasang ke user."""
    from core import now
    from db import connect
    start = now() + timedelta(minutes=offset_min)
    end = start + timedelta(hours=8)
    c = connect()
    cur = c.execute("INSERT INTO shifts(code,name,start_time,end_time,tolerance_min) VALUES (?,?,?,?,10)",
                    ("T", "Shift Tes", start.strftime("%H:%M"), end.strftime("%H:%M")))
    c.execute("UPDATE users SET default_shift_id=? WHERE username=?", (cur.lastrowid, user))
    c.execute("UPDATE settings SET value='0' WHERE key='require_face_detect'")
    loc = c.execute("SELECT * FROM locations WHERE id=1").fetchone()
    c.commit()
    c.close()
    return dict(loc)


def gps_at(loc, d_lat=0.0, samples_vary=True):
    lat, lng = loc["lat"] + d_lat, loc["lng"]
    s = [[lat + i * 1e-6 if samples_vary else lat, lng, 8.0] for i in range(3)]
    return {"lat": lat, "lng": lng, "accuracy": 8.0, "samples": s, "timestamp": 1000, "device_now": 1500}


def test_admin_login_and_role(client):
    h = token(client, "admin", "Admin@12345")
    me = client.get("/api/me", headers=h).json["data"]
    assert me["user"]["role"] == "admin"
    assert client.get("/api/admin/dashboard", headers=h).status_code == 200
    assert login(client, "admin", "salah").status_code == 401


def test_pin_login_and_device_binding(client):
    assert login(client, "SAT001", pin="111111", device="hp-1").status_code == 200
    r = login(client, "SAT001", pin="111111", device="hp-2")
    assert r.status_code == 403 and r.json["code"] == "device_mismatch"
    h = token(client, "admin", "Admin@12345")
    uid = [u for u in client.get("/api/admin/users", headers=h).json["data"] if u["nip"] == "SAT001"][0]["id"]
    assert client.post(f"/api/admin/users/{uid}/reset-device", headers=h).status_code == 200
    assert login(client, "SAT001", pin="111111", device="hp-2").status_code == 200


def test_satpam_cannot_access_admin(client):
    h = token(client, "satpam1", "Satpam@123")
    assert client.get("/api/admin/dashboard", headers=h).status_code == 403


def test_clock_in_out_flow(app, client):
    loc = setup_shift_now(app, -30)
    h = token(client, "satpam1", "Satpam@123")
    # wajib selfie
    r = client.post("/api/attendance/clock", headers=h, json={"type": "in", "gps": gps_at(loc)})
    assert r.json["code"] == "selfie_required"
    # di luar radius
    r = client.post("/api/attendance/clock", headers=h, json={"type": "in", "gps": gps_at(loc, 0.01), "photo": jpeg()})
    assert r.json["code"] == "out_of_radius"
    # berhasil; waktu dari server dan terlambat ~30 menit
    r = client.post("/api/attendance/clock", headers=h, json={"type": "in", "gps": gps_at(loc), "photo": jpeg(),
                                                              "client_time": "2000-01-01T00:00:00"})
    assert r.status_code == 200, r.json
    att = r.json["data"]["attendance"]
    assert att["status"] == "terlambat" and 25 <= att["late_minutes"] <= 31
    assert not att["clock_in"].startswith("2000")
    # tidak bisa absen masuk dua kali
    assert client.post("/api/attendance/clock", headers=h, json={"type": "in", "gps": gps_at(loc), "photo": jpeg()}).status_code == 409
    r = client.post("/api/attendance/clock", headers=h, json={"type": "out", "gps": gps_at(loc, 0.00001), "photo": jpeg()})
    assert r.status_code == 200, r.json
    assert r.json["data"]["attendance"]["clock_out"]
    today = client.get("/api/attendance/today", headers=h).json["data"]
    assert today["next_action"] == "done"
    hist = client.get("/api/attendance/history", headers=h).json["data"]
    assert hist["summary"]["terlambat"] == 1


def test_fake_gps_teleport_blocked(app, client):
    loc = setup_shift_now(app, -5)
    h = token(client, "satpam1", "Satpam@123")
    assert client.post("/api/attendance/clock", headers=h, json={"type": "in", "gps": gps_at(loc), "photo": jpeg()}).status_code == 200
    # pindahkan lokasi kantor jauh & coba absen pulang dari sana beberapa detik kemudian -> perpindahan mustahil
    from db import connect
    c = connect()
    c.execute("UPDATE locations SET lat=lat+5 WHERE id=1")
    c.commit()
    c.close()
    far = dict(loc, lat=loc["lat"] + 5)
    r = client.post("/api/attendance/clock", headers=h, json={"type": "out", "gps": gps_at(far), "photo": jpeg()})
    assert r.json["code"] == "fake_gps"


def test_static_coordinates_flagged(app, client):
    loc = setup_shift_now(app, -5)
    h = token(client, "satpam1", "Satpam@123")
    r = client.post("/api/attendance/clock", headers=h, json={"type": "in", "gps": gps_at(loc, samples_vary=False), "photo": jpeg()})
    assert "koordinat_statis" in r.json["data"]["attendance"]["flags"]


def test_offline_time_correction(app, client):
    loc = setup_shift_now(app, -60)
    h = token(client, "satpam1", "Satpam@123")
    # perangkat mencatat 20 menit lalu (jam HP tidak dipercaya, yang dipakai selisihnya)
    off = {"captured_at": 10_000_000, "device_now": 10_000_000 + 20 * 60_000}
    r = client.post("/api/attendance/clock", headers=h, json={"type": "in", "gps": gps_at(loc), "photo": jpeg(), "offline": off})
    a = r.json["data"]["attendance"]
    assert a["in_offline"] == 1 and 35 <= a["late_minutes"] <= 41
    bad = {"captured_at": 0, "device_now": 3 * 86400_000}
    r = client.post("/api/attendance/clock", headers=h, json={"type": "out", "gps": gps_at(loc), "photo": jpeg(), "offline": bad})
    assert r.status_code == 400


def test_face_detection_rejects_blank(app, client):
    loc = setup_shift_now(app, -5)
    from db import connect
    c = connect()
    c.execute("UPDATE settings SET value='1' WHERE key='require_face_detect'")
    c.commit()
    c.close()
    import face
    if not face.AVAILABLE:
        pytest.skip("OpenCV tidak tersedia")
    h = token(client, "satpam1", "Satpam@123")
    r = client.post("/api/attendance/clock", headers=h, json={"type": "in", "gps": gps_at(loc), "photo": jpeg()})
    assert r.json["code"] == "no_face"


def test_qr_required_and_dynamic_code(app, client):
    loc = setup_shift_now(app, -5)
    hA = token(client, "admin", "Admin@12345")
    client.put("/api/admin/settings", headers=hA, json={"require_qr": "1"})
    h = token(client, "satpam1", "Satpam@123")
    r = client.post("/api/attendance/clock", headers=h, json={"type": "in", "gps": gps_at(loc), "photo": jpeg()})
    assert r.json["code"] == "qr_required"
    r = client.post("/api/attendance/clock", headers=h, json={"type": "in", "method": "qr", "code": "PTPNABS:1:S:salah",
                                                              "gps": gps_at(loc), "photo": jpeg()})
    assert r.status_code == 400
    payload = client.get("/api/admin/locations/1/qr?format=json&dynamic=1", headers=hA).json["data"]["payload"]
    r = client.post("/api/attendance/clock", headers=h, json={"type": "in", "method": "qr", "code": payload,
                                                              "gps": gps_at(loc), "photo": jpeg()})
    assert r.status_code == 200, r.json
    assert r.json["data"]["attendance"]["in_method"] == "qr"


def test_leave_approval_and_balance(client):
    hs = token(client, "satpam1", "Satpam@123")
    r = client.post("/api/requests/leave", headers=hs, json={"type": "cuti", "start_date": "2026-12-10",
                                                              "end_date": "2026-12-11", "reason": "Acara keluarga"})
    assert r.status_code == 200, r.json
    rid = r.json["data"]["id"]
    # satpam lain tidak berhak menyetujui
    hs2 = token(client, "satpam2", "Satpam@123", device="dev-B")
    assert client.post(f"/api/requests/leave/{rid}/decide", headers=hs2, json={"decision": "approved"}).status_code == 403
    hd = token(client, "danru", "Danru@123", device="dev-C")
    assert client.post(f"/api/requests/leave/{rid}/decide", headers=hd, json={"decision": "approved"}).status_code == 200
    bal = client.get("/api/requests/leave", headers=hs).json["leave_balance"]
    assert bal["used"] == 2 and bal["remaining"] == 10
    notifs = client.get("/api/notifications", headers=hs).json["data"]
    assert any("DISETUJUI" in n["title"] for n in notifs)


def test_correction_applies_attendance(client):
    from core import now
    day = (now() - timedelta(days=2)).date().isoformat()
    hs = token(client, "satpam1", "Satpam@123")
    rid = client.post("/api/requests/correction", headers=hs, json={"work_date": day, "clock_in": "06:05",
                                                                      "clock_out": "14:00", "reason": "Lupa absen"}).json["data"]["id"]
    ha = token(client, "admin", "Admin@12345")
    assert client.post(f"/api/requests/correction/{rid}/decide", headers=ha, json={"decision": "approved"}).status_code == 200
    data = client.get(f"/api/admin/attendance?date={day}", headers=ha).json["data"]
    assert data and data[0]["in_method"] == "koreksi" and data[0]["work_minutes"] == 475
    audit = client.get("/api/admin/audit?q=koreksi", headers=ha).json["data"]
    assert any(a["action"] == "koreksi_absen_diterapkan" for a in audit)


def test_overtime_and_payroll(client):
    hs = token(client, "satpam1", "Satpam@123")
    from core import now
    day = now().date().isoformat()
    rid = client.post("/api/requests/overtime", headers=hs, json={"work_date": day, "start_time": "14:00",
                                                                   "end_time": "16:00", "reason": "Pengamanan acara"}).json["data"]["id"]
    ha = token(client, "admin", "Admin@12345")
    client.post(f"/api/requests/overtime/{rid}/decide", headers=ha, json={"decision": "approved"})
    p = [x for x in client.get("/api/payroll", headers=ha).json["data"] if x["nip"] == "SAT001"][0]
    hourly = 4200000 / 173
    assert p["overtime_minutes"] == 120
    assert abs(p["overtime_pay"] - round(hourly * 1.5 + hourly * 2)) <= 1 or abs(p["overtime_pay"] - round(hourly * 4)) <= 1


def test_reports_export(client):
    h = token(client, "admin", "Admin@12345")
    for kind in ("summary", "attendance", "late", "overtime", "payroll"):
        for fmt in ("xlsx", "pdf"):
            r = client.get(f"/api/reports/{kind}.{fmt}", headers=h)
            assert r.status_code == 200 and len(r.data) > 1000, (kind, fmt)
    hs = token(client, "satpam1", "Satpam@123")
    assert client.get("/api/reports/payroll.xlsx", headers=hs).status_code == 403


def test_fingerprint_integration(app, client):
    setup_shift_now(app, -5)
    h = token(client, "admin", "Admin@12345")
    key = client.get("/api/admin/settings", headers=h).json["data"]["fingerprint_api_key"]
    assert client.post("/api/integrations/fingerprint", json={"nip": "SAT001"}, headers={"X-API-Key": "x"}).status_code == 401
    r = client.post("/api/integrations/fingerprint", json={"nip": "SAT001", "type": "auto"}, headers={"X-API-Key": key})
    assert r.status_code == 200 and r.json["data"]["attendance"]["in_method"] == "fingerprint"
    r = client.post("/api/integrations/fingerprint", json={"nip": "SAT001", "type": "auto"}, headers={"X-API-Key": key})
    assert r.json["data"]["attendance"]["out_method"] == "fingerprint"


def test_selfie_photos_in_history_report(app, client):
    loc = setup_shift_now(app, -5)
    h = token(client, "satpam1", "Satpam@123")
    assert client.post("/api/attendance/clock", headers=h, json={"type": "in", "gps": gps_at(loc), "photo": jpeg((200, 90, 60))}).status_code == 200
    pdf = client.get("/api/reports/attendance.pdf", headers=h)
    assert pdf.status_code == 200 and pdf.data.count(b"/Subtype /Image") >= 3  # 2 logo + foto selfie
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(client.get("/api/reports/attendance.xlsx", headers=h).data))
    assert len(wb.active._images) >= 3
    assert "photos" not in client.get("/api/reports/attendance.json", headers=h).json["data"]


@pytest.fixture()
def fake_faces(monkeypatch):
    """Mesin wajah tiruan: warna dominan foto menentukan 'orang' (merah=A, hijau=B, biru=C, lainnya=tanpa wajah)."""
    import numpy as np
    from PIL import Image

    import face_engine
    rng = np.random.default_rng(7)
    base = {k: rng.normal(size=128) for k in "ABC"}
    base = {k: v / np.linalg.norm(v) for k, v in base.items()}

    def extract(raw):
        r, g, b = Image.open(io.BytesIO(raw)).convert("RGB").getpixel((5, 5))
        who = "A" if r > 200 and g < 80 else "B" if g > 200 and r < 80 else "C" if b > 200 and r < 80 else None
        if who is None:
            raise face_engine.FaceError("face_no_face", "Wajah tidak terdeteksi.")
        v = base[who] + rng.normal(size=128) * 0.01
        return (v / np.linalg.norm(v)).astype(np.float32), {"score": 0.99, "width": 200}

    monkeypatch.setattr(face_engine, "extract", extract)
    monkeypatch.setattr(face_engine, "available", lambda: True)
    return {"A": (255, 0, 0), "B": (0, 255, 0), "C": (0, 0, 255), "none": (128, 128, 128)}


def enroll(client, headers, color, n=3):
    """Pegawai mendaftarkan wajahnya sendiri lewat akunnya."""
    return client.post("/api/me/face-enroll", headers=headers, json={"photos": [jpeg(color)] * n})


def test_face_enrollment_by_employee(app, client, fake_faces):
    import config
    import openpyxl
    ha = token(client, "admin", "Admin@12345")
    h1 = token(client, "satpam1", "Satpam@123")
    h2 = token(client, "satpam2", "Satpam@123", device="dev-B")
    me = lambda h: client.get("/api/me/face", headers=h).json["data"]  # noqa: E731
    assert me(h1)["enrolled"] is False
    # jumlah foto harus 3–5
    assert enroll(client, h1, fake_faces["A"], 2).json["code"] == "face_enroll_count"
    assert enroll(client, h1, fake_faces["A"], 6).json["code"] == "face_enroll_count"
    # foto tanpa wajah tidak dihitung; kurang dari 3 valid ditolak
    r = client.post("/api/me/face-enroll", headers=h1,
                    json={"photos": [jpeg(fake_faces["A"]), jpeg(fake_faces["none"]), jpeg(fake_faces["none"])]})
    assert r.status_code == 400 and r.json["code"] == "face_enroll_failed" and "Foto 2" in r.json["error"]
    # foto campuran dua orang berbeda ditolak
    r = client.post("/api/me/face-enroll", headers=h1,
                    json={"photos": [jpeg(fake_faces["A"]), jpeg(fake_faces["A"]), jpeg(fake_faces["B"])]})
    assert r.json["code"] == "face_inconsistent"
    assert not os.path.exists(os.path.join(config.DATASET_DIR, "foto_wajah"))  # gagal: tidak ada yang tersimpan
    # berhasil: embedding terenkripsi + satu foto referensi yang bisa dilihat admin
    r = enroll(client, h1, fake_faces["A"], 4)
    assert r.status_code == 200 and r.json["data"]["samples"] == 4
    rel = r.json["data"]["face_ref_path"]
    assert me(h1) == {**me(h1), "enrolled": True, "samples": 4, "photo": rel}
    assert client.get(f"/uploads/{rel}", headers=ha).status_code == 200      # admin melihat gambarnya
    assert client.get(f"/uploads/{rel}", headers=h1).status_code == 200      # pemiliknya juga
    assert client.get(f"/uploads/{rel}", headers=h2).status_code == 403      # pegawai lain tidak
    assert os.path.isfile(os.path.join(config.DATASET_DIR, "foto_wajah", "SAT001.jpg"))
    # foto tersimpan di database foto terpisah (terenkripsi) dan tampil sebagai gambar di Excel
    import sqlite3

    import photostore
    assert photostore.get("SAT001")[:2] == b"\xff\xd8"
    blob = sqlite3.connect(photostore.db_path()).execute("SELECT foto FROM foto_pegawai WHERE id_pegawai='SAT001'").fetchone()[0]
    assert not bytes(blob).startswith(b"\xff\xd8")
    assert len(openpyxl.load_workbook(os.path.join(config.DATASET_DIR, "pegawai.xlsx"))["Pegawai"]._images) == 1
    assert any("Wajah Pegawai Terdaftar" in n["title"] for n in client.get("/api/notifications", headers=ha).json["data"])
    # tidak bisa mendaftar ulang sendiri (mencegah penukaran foto referensi)
    assert enroll(client, h1, fake_faces["B"]).json["code"] == "face_already_enrolled"
    # satu wajah tidak boleh terdaftar pada dua ID
    r = enroll(client, h2, fake_faces["A"])
    assert r.status_code == 409 and r.json["code"] == "face_duplicate" and "SAT001" not in r.json["error"]
    assert enroll(client, h2, fake_faces["B"]).status_code == 200
    # admin tidak mendaftarkan wajah atas nama pegawai; hanya melihat status
    uid1 = {u["nip"]: u["id"] for u in client.get("/api/admin/users", headers=ha).json["data"]}["SAT001"]
    from db import connect
    c = connect()
    rows_ = c.execute("SELECT embedding FROM face_templates WHERE user_id=?", (uid1,)).fetchall()
    c.close()
    assert len(rows_) == 4 and all(len(r["embedding"]) > 512 for r in rows_)  # token Fernet, bukan 512 byte float mentah
    assert client.post(f"/api/admin/users/{uid1}/face-enroll", headers=ha, json={"photos": []}).status_code in (404, 405)
    st = client.get("/api/admin/face/status", headers=ha).json["data"]
    assert st["enrolled"] == 2 and {p["nip"]: (p["samples"], bool(p["face_ref_path"])) for p in st["people"]}["SAT001"] == (4, True)
    # status tercatat di data pegawai (Excel)
    def excel_face_status():
        ws = openpyxl.load_workbook(os.path.join(config.DATASET_DIR, "pegawai.xlsx"))["Pegawai"]
        hdr = [c.value for c in ws[1]]
        return {r[hdr.index("id_pegawai")]: (r[hdr.index("status_wajah")], r[hdr.index("foto_wajah")])
                for r in ws.iter_rows(min_row=2, values_only=True)}
    assert excel_face_status()["SAT001"] == ("terdaftar (4 sampel)", "foto_wajah/SAT001.jpg")
    # hanya admin yang dapat menghapus data wajah; setelahnya pegawai bisa mendaftar ulang
    assert client.delete(f"/api/admin/users/{uid1}/face-enroll", headers=h1).status_code == 403
    assert client.delete(f"/api/admin/users/{uid1}/face-enroll", headers=ha).status_code == 200
    assert excel_face_status()["SAT001"] == ("belum terdaftar", None)
    assert photostore.get("SAT001") is None
    # tersisa satu gambar: milik SAT002 yang masih terdaftar
    assert len(openpyxl.load_workbook(os.path.join(config.DATASET_DIR, "pegawai.xlsx"))["Pegawai"]._images) == 1
    assert not os.path.exists(os.path.join(config.DATASET_DIR, "foto_wajah", "SAT001.jpg"))
    assert not os.path.exists(os.path.join(config.UPLOAD_DIR, rel))
    assert enroll(client, h1, fake_faces["A"]).status_code == 200


def test_clock_requires_matching_face(app, client, fake_faces):
    loc = setup_shift_now(app, -30)
    ha = token(client, "admin", "Admin@12345")
    client.put("/api/admin/settings", headers=ha, json={"require_face_match": "1"})
    hs = token(client, "satpam1", "Satpam@123")
    h2 = token(client, "satpam2", "Satpam@123", device="dev-B")
    clock = lambda color: client.post("/api/attendance/clock", headers=hs, json={  # noqa: E731
        "type": "in", "gps": gps_at(loc), "photo": jpeg(color)})
    today = lambda: client.get("/api/attendance/today", headers=hs).json["data"]["attendance"]  # noqa: E731
    # belum terdaftar / tanpa foto
    assert client.post("/api/attendance/clock", headers=hs, json={"type": "in", "gps": gps_at(loc)}).json["code"] == "selfie_required"
    assert clock(fake_faces["A"]).json["code"] == "face_not_enrolled"
    assert enroll(client, hs, fake_faces["A"]).status_code == 200
    assert enroll(client, h2, fake_faces["B"]).status_code == 200
    # tanpa wajah, wajah tak dikenal, dan wajah pegawai lain: semua ditolak dan tidak ada absensi tersimpan
    assert clock(fake_faces["none"]).json["code"] == "face_no_face"
    assert clock(fake_faces["C"]).json["code"] == "face_unknown"
    r = clock(fake_faces["B"])
    assert r.status_code == 400 and r.json["code"] == "face_mismatch"
    assert "SAT002" not in r.json["error"] and "Rudi" not in r.json["error"]  # tidak membocorkan identitas lain
    assert today() is None
    audit = client.get("/api/admin/audit?q=absen_ditolak_wajah", headers=ha).json["data"]
    assert {json.loads(a["after"])["reason"] for a in audit if a["after"]} >= {"face_unknown", "face_mismatch"}
    assert any(n["type"] == "security" for n in client.get("/api/notifications", headers=ha).json["data"])
    # wajah sendiri: tercatat dengan skor kemiripan
    r = clock(fake_faces["A"])
    assert r.status_code == 200, r.json
    att = r.json["data"]["attendance"]
    assert att["in_face_score"] > 90 and att["status"] == "terlambat"
    assert today()["clock_in"]


def test_ambiguous_face_is_rejected(app, client, fake_faces):
    import numpy as np

    import facedb
    from db import connect
    loc = setup_shift_now(app, -30)
    hs = token(client, "satpam1", "Satpam@123")
    c = connect()
    uid = {r["nip"]: r["id"] for r in c.execute("SELECT id, nip FROM users")}
    a = np.zeros(128, dtype=np.float32)
    a[0] = 1
    twin = a.copy()
    twin[1] = 0.05  # dua pegawai dengan wajah nyaris identik
    twin /= np.linalg.norm(twin)
    facedb.save(c, uid["SAT001"], [a], "t")
    facedb.save(c, uid["SAT002"], [twin], "t")
    c.execute("UPDATE settings SET value='1' WHERE key='require_face_match'")
    c.commit()
    c.close()
    import face_engine
    mp = pytest.MonkeyPatch()
    mp.setattr(face_engine, "extract", lambda raw: (a, {"score": 0.99, "width": 200}))
    try:
        r = client.post("/api/attendance/clock", headers=hs, json={"type": "in", "gps": gps_at(loc), "photo": jpeg()})
    finally:
        mp.undo()
    assert r.status_code == 400 and r.json["code"] == "face_ambiguous"


def test_real_engine_rejects_photo_without_face(app, client):
    import face_engine
    if not face_engine.available():
        pytest.skip("Model wajah belum terpasang")
    h = token(client, "satpam1", "Satpam@123")
    r = client.post("/api/me/face-enroll", headers=h, json={"photos": [jpeg((120, 120, 120))] * 3})
    assert r.status_code == 400 and "Wajah tidak terdeteksi" in r.json["error"]


def test_login_lockout(client):
    for _ in range(5):
        login(client, "satpam2", "salah")
    assert login(client, "satpam2", "Satpam@123").status_code == 429


def test_admin_add_member_syncs_dataset(app, client):
    import config
    import openpyxl
    h = token(client, "admin", "Admin@12345")
    new = {"nip": " sat010 ", "name": "  Joko   Widodo ", "unit": "Pos Utara", "position": "Anggota", "password": "Rahasia123"}
    r = client.post("/api/admin/users", headers=h, json=new)
    assert r.status_code == 200, r.json
    assert r.json["data"]["dataset"] == {"synced": True, "action": "ditambah"}
    # ID dinormalisasi & username default dari ID; ID ganda (beda huruf) ditolak
    assert login(client, "SAT010", "Rahasia123", device="dev-N").status_code == 200
    assert client.post("/api/admin/users", headers=h, json=dict(new, nip="SAT010", username="lain")).status_code == 409
    ws = openpyxl.load_workbook(os.path.join(config.DATASET_DIR, "pegawai.xlsx"))["Pegawai"]
    data = [r for r in ws.iter_rows(min_row=2, values_only=True)]
    assert data == [("SAT010", "Joko Widodo", "Pos Utara", "Anggota", None, "aktif", "belum terdaftar")]
    # satpam tidak boleh menambah anggota
    hs = token(client, "satpam1", "Satpam@123")
    assert client.post("/api/admin/users", headers=hs, json=dict(new, nip="SAT011")).status_code == 403


def test_admin_profile_and_photo(app, client):
    import config
    import openpyxl
    h = token(client, "admin", "Admin@12345")
    users = {u["nip"]: u for u in client.get("/api/admin/users", headers=h).json["data"]}
    sat, spv = users["SAT001"], users["SPV001"]
    r = client.put(f"/api/admin/users/{sat['id']}", headers=h, json={
        "name": "Agus  P", "username": "Agus.P", "email": "AGUS@ptpn.co.id", "default_shift_id": 2, "supervisor_id": spv["id"]})
    assert r.status_code == 200, r.json
    now_u = {u["nip"]: u for u in client.get("/api/admin/users", headers=h).json["data"]}["SAT001"]
    assert (now_u["name"], now_u["username"], now_u["email"], now_u["default_shift_id"]) == ("Agus P", "agus.p", "agus@ptpn.co.id", 2)
    # tabrakan identitas login ditolak: username = NIP orang lain; atasan bukan atasan/admin; shift tak ada
    assert client.put(f"/api/admin/users/{sat['id']}", headers=h, json={"username": "spv001"}).status_code == 409
    assert client.put(f"/api/admin/users/{sat['id']}", headers=h, json={"supervisor_id": users["SAT002"]["id"]}).status_code == 400
    assert client.put(f"/api/admin/users/{sat['id']}", headers=h, json={"default_shift_id": 9999}).status_code == 400
    # unggah foto: file palsu ditolak, gambar valid disimpan + disalin ke dataset
    assert client.post(f"/api/admin/users/{sat['id']}/photo", headers=h, json={"photo": "data:image/jpeg;base64,AAAA"}).status_code == 400
    r = client.post(f"/api/admin/users/{sat['id']}/photo", headers=h, json={"photo": jpeg((10, 120, 200))})
    assert r.status_code == 200, r.json
    rel = r.json["data"]["face_ref_path"]
    assert os.path.isfile(os.path.join(config.UPLOAD_DIR, rel)) and f"_{sat['id']}_" in rel
    assert os.path.isfile(os.path.join(config.DATASET_DIR, "foto_wajah", "SAT001.jpg"))
    ws = openpyxl.load_workbook(os.path.join(config.DATASET_DIR, "pegawai.xlsx"))["Pegawai"]
    assert [r[4] for r in ws.iter_rows(min_row=2, values_only=True)] == ["foto_wajah/SAT001.jpg"]
    hs = token(client, "agus.p", "Satpam@123")  # username baru dapat dipakai login
    assert client.get(f"/uploads/{rel}", headers=hs).status_code == 200  # pemilik boleh melihat fotonya
    # hapus foto
    assert client.post(f"/api/admin/users/{sat['id']}/reset-face", headers=h).status_code == 200
    assert not os.path.exists(os.path.join(config.DATASET_DIR, "foto_wajah", "SAT001.jpg"))
    assert not os.path.exists(os.path.join(config.UPLOAD_DIR, rel))
    # satpam tidak boleh mengunggah foto / mengubah profil orang lain
    assert client.post(f"/api/admin/users/{spv['id']}/photo", headers=hs, json={"photo": jpeg()}).status_code == 403
    assert client.put(f"/api/admin/users/{spv['id']}", headers=hs, json={"name": "x"}).status_code == 403


def test_admin_edits_own_profile_not_in_dataset(app, client):
    import config
    h = token(client, "admin", "Admin@12345")
    me = client.get("/api/me", headers=h).json["data"]["user"]
    r = client.put(f"/api/admin/users/{me['id']}", headers=h, json={
        "name": "Admin PTPN Baru", "username": "adminbaru", "email": "adminbaru@ptpn.co.id", "phone": "0811",
        "position": "Kepala SDM", "unit": "SDM", "default_shift_id": 4, "supervisor_id": ""})
    assert r.status_code == 200, r.json
    assert r.json["data"]["dataset"]["action"].startswith("dilewati")
    me2 = client.get("/api/me", headers=h).json["data"]["user"]
    assert (me2["name"], me2["username"], me2["position"], me2["role"]) == ("Admin PTPN Baru", "adminbaru", "Kepala SDM", "admin")
    assert client.post(f"/api/admin/users/{me['id']}/photo", headers=h, json={"photo": jpeg()}).status_code == 200
    assert not os.path.exists(os.path.join(config.DATASET_DIR, "pegawai.xlsx"))  # admin tidak masuk dataset pegawai
    assert not os.path.exists(os.path.join(config.DATASET_DIR, "foto_wajah"))
    assert login(client, "adminbaru", "Admin@12345").status_code == 200


def test_employee_edits_own_username_email(client):
    hs = token(client, "satpam1", "Satpam@123")
    r = client.put("/api/me/profile", headers=hs, json={"username": "Agus_Baru", "email": "agus.baru@ptpn.co.id"})
    assert r.status_code == 200, r.json
    assert r.json["data"]["username"] == "agus_baru" and r.json["data"]["email"] == "agus.baru@ptpn.co.id"
    assert client.put("/api/me/profile", headers=hs, json={"username": "ab"}).status_code == 400  # terlalu pendek
    assert client.put("/api/me/profile", headers=hs, json={"email": "bukan-email"}).status_code == 400
    assert client.put("/api/me/profile", headers=hs, json={"username": "sat002"}).status_code == 409  # = NIP pegawai lain
    assert client.put("/api/me/profile", headers=hs, json={"username": "admin"}).status_code == 409
    # shift/atasan/foto tidak bisa diubah lewat endpoint ini
    client.put("/api/me/profile", headers=hs, json={"username": "agus_baru", "default_shift_id": 3, "supervisor_id": 1})
    me = client.get("/api/me", headers=hs).json["data"]["user"]
    assert me["default_shift_id"] == 1 and me["supervisor_id"] != 1
    assert login(client, "agus_baru", "Satpam@123").status_code == 200


def test_dataset_sync_all_imports_photos(app, client):
    import config
    import openpyxl

    import photostore
    h = token(client, "admin", "Admin@12345")
    users = {u["nip"]: u["id"] for u in client.get("/api/admin/users", headers=h).json["data"]}
    # foto diunggah admin -> masuk database foto + Excel; lalu database foto dikosongkan untuk menguji impor ulang
    assert client.post(f"/api/admin/users/{users['SAT001']}/photo", headers=h, json={"photo": jpeg((200, 50, 50))}).status_code == 200
    photostore.delete("SAT001")
    assert photostore.get("SAT001") is None
    r = client.post("/api/admin/dataset/sync", headers=h)
    assert r.status_code == 200, r.json
    d = r.json["data"]
    assert d["employees"] == 3 and d["photos_imported"] == 1 and d["failed"] == 0
    assert photostore.get("SAT001")[:2] == b"\xff\xd8"
    ws = openpyxl.load_workbook(os.path.join(config.DATASET_DIR, "pegawai.xlsx"))["Pegawai"]
    ids = [r[0] for r in ws.iter_rows(min_row=2, values_only=True)]
    assert sorted(ids) == ["SAT001", "SAT002", "SPV001"] and len(ws._images) == 1
    # sinkron ulang tidak membuat baris ganda
    client.post("/api/admin/dataset/sync", headers=h)
    ws = openpyxl.load_workbook(os.path.join(config.DATASET_DIR, "pegawai.xlsx"))["Pegawai"]
    assert ws.max_row == 4
    # hanya admin
    assert client.post("/api/admin/dataset/sync", headers=token(client, "satpam1", "Satpam@123")).status_code == 403


def test_admin_announcement_reaches_employees(client):
    h = token(client, "admin", "Admin@12345")
    r = client.post("/api/admin/announcements", headers=h, json={"title": "  Apel   Pagi ", "body": "Kumpul pukul 06.00"})
    assert r.status_code == 200, r.json
    assert r.json["data"]["recipients"] == 3  # danru + 2 satpam; admin pengirim tidak dihitung
    assert client.post("/api/admin/announcements", headers=h, json={"title": "  ", "body": "x"}).status_code == 400
    hs = token(client, "satpam1", "Satpam@123")
    ann = client.get("/api/announcements", headers=hs).json["data"]
    assert ann[0]["title"] == "Apel Pagi" and ann[0]["author"]
    assert any("Apel Pagi" in n["title"] for n in client.get("/api/notifications", headers=hs).json["data"])
    assert client.post("/api/admin/announcements", headers=hs, json={"title": "a", "body": "b"}).status_code == 403
    assert client.delete(f"/api/admin/announcements/{ann[0]['id']}", headers=hs).status_code == 403


def test_admin_reset_employee_password(app, client):
    h = token(client, "admin", "Admin@12345")
    users = {u["nip"]: u["id"] for u in client.get("/api/admin/users", headers=h).json["data"]}
    old = token(client, "satpam1", "Satpam@123")
    r = client.post(f"/api/admin/users/{users['SAT001']}/reset-password", headers=h, json={})
    assert r.status_code == 200, r.json
    new = r.json["data"]
    assert len(new["password"]) >= 8 and new["username"] == "satpam1"
    assert "password" not in str(client.get("/api/admin/users", headers=h).json)  # hash/plaintext tidak pernah dikirim
    assert client.get("/api/me", headers=old).status_code == 401  # sesi lama dicabut
    assert login(client, "SAT001", "Satpam@123").status_code == 401
    assert login(client, "SAT001", new["password"]).status_code == 200
    assert client.post(f"/api/admin/users/{users['SAT001']}/reset-password", headers=h, json={"password": "pendek"}).status_code == 400
    assert client.post(f"/api/admin/users/{users['ADM001']}/reset-password", headers=h, json={}).status_code == 403
    hs = token(client, "satpam2", "Satpam@123", device="dev-B")
    assert client.post(f"/api/admin/users/{users['SAT001']}/reset-password", headers=hs, json={}).status_code == 403


def test_admin_delete_member_permanent(app, client):
    import config
    import openpyxl
    loc = setup_shift_now(app, -30)
    hs = token(client, "satpam1", "Satpam@123")
    r = client.post("/api/attendance/clock", headers=hs, json={"type": "in", "gps": gps_at(loc), "photo": jpeg()})
    import selfiestore
    rel = r.json["data"]["attendance"]["in_photo"]
    assert selfiestore.get(rel)[:2] == b"\xff\xd8"  # selfie ada di database foto absensi, bukan di folder uploads
    assert not os.path.exists(os.path.join(config.UPLOAD_DIR, rel))
    import sqlite3
    blob = sqlite3.connect(selfiestore.db_path()).execute("SELECT foto FROM foto_absensi WHERE path=?", (rel,)).fetchone()[0]
    assert not bytes(blob).startswith(b"\xff\xd8")  # terenkripsi
    h = token(client, "admin", "Admin@12345")
    assert client.get(f"/uploads/{rel}", headers=h).data[:2] == b"\xff\xd8"
    assert client.get(f"/uploads/{rel}", headers=token(client, "satpam2", "Satpam@123", device="dev-B")).status_code == 403
    users = {u["nip"]: u["id"] for u in client.get("/api/admin/users", headers=h).json["data"]}
    from dataset_sync import upsert_employee
    upsert_employee("SAT001", "Agus Prasetyo", "Satpam", "Anggota Satpam")
    # konfirmasi salah / akun admin ditolak
    assert client.delete(f"/api/admin/users/{users['SAT001']}", headers=h, json={"confirm_nip": "SAT999"}).json["code"] == "confirm_mismatch"
    assert client.delete(f"/api/admin/users/{users['ADM001']}", headers=h, json={"confirm_nip": "ADM001"}).status_code == 403
    assert client.delete(f"/api/admin/users/{users['SAT001']}", headers=hs, json={"confirm_nip": "SAT001"}).status_code == 403
    r = client.delete(f"/api/admin/users/{users['SAT001']}", headers=h, json={"confirm_nip": " sat001 "})
    assert r.status_code == 200, r.json
    assert r.json["data"]["absensi"] == 1 and r.json["data"]["dataset"]["action"] == "dihapus"
    assert selfiestore.get(rel) is None
    assert os.listdir(os.path.join(config.DATA_DIR, "backup"))
    assert login(client, "SAT001", "Satpam@123", device="dev-Z").status_code == 401
    assert "SAT001" not in {u["nip"] for u in client.get("/api/admin/users", headers=h).json["data"]}
    ws = openpyxl.load_workbook(os.path.join(config.DATASET_DIR, "pegawai.xlsx"))["Pegawai"]
    assert [r for r in ws.iter_rows(min_row=2, values_only=True)] == []
    assert any(a["action"] == "hapus_pegawai" for a in client.get("/api/admin/audit?q=hapus_pegawai", headers=h).json["data"])


def test_admin_history_and_export(app, client):
    import csv as csvlib
    import openpyxl
    loc = setup_shift_now(app, -30)
    hs = token(client, "satpam1", "Satpam@123")
    assert client.post("/api/attendance/clock", headers=hs, json={"type": "in", "gps": gps_at(loc), "photo": jpeg()}).status_code == 200
    h = token(client, "admin", "Admin@12345")
    from core import now
    day = now().date().isoformat()
    res = client.get(f"/api/admin/history?start={day}&end={day}", headers=h).json["data"]
    row = [x for x in res["rows"] if x["id_pegawai"] == "SAT001"][0]
    assert row["status"] == "terlambat" and row["jam_masuk"] and row["id_absensi"]
    assert res["summary"]["terlambat"] == 1
    assert "Satpam" in res["departments"]
    assert client.get(f"/api/admin/history?start={day}&end={day}&q=zzz", headers=h).json["data"]["rows"] == []
    assert client.get("/api/admin/history?start=2026-01-01&end=2026-12-31", headers=h).status_code == 400
    wb = openpyxl.load_workbook(io.BytesIO(client.get(f"/api/admin/history/export.xlsx?start={day}&end={day}", headers=h).data))
    assert wb.sheetnames == ["Riwayat Absensi", "Ringkasan"]
    assert any(r[1] == "SAT001" for r in wb["Riwayat Absensi"].iter_rows(min_row=2, values_only=True))
    text = client.get(f"/api/admin/history/export.csv?start={day}&end={day}", headers=h).data.decode("utf-8-sig")
    assert any(r[1] == "SAT001" for r in csvlib.reader(io.StringIO(text)))
    assert client.get("/api/admin/history", headers=hs).status_code == 403
