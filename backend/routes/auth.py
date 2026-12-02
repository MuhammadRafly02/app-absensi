import re
import secrets
import time
from datetime import timedelta

from flask import Blueprint, g, request
from webauthn import (generate_authentication_options, generate_registration_options, options_to_json,
                      verify_authentication_response, verify_registration_response)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.structs import (AuthenticatorAttachment, AuthenticatorSelectionCriteria,
                                      PublicKeyCredentialDescriptor, ResidentKeyRequirement,
                                      UserVerificationRequirement)
from werkzeug.security import check_password_hash, generate_password_hash

import config
from core import (ApiError, audit, auth_required, body, check_login_identifiers, create_session, current_token,
                  get_settings, now, now_iso, ok, parse_dt, public_user, setting_bool)
from db import get_db, one, rows

bp = Blueprint("auth", __name__, url_prefix="/api")

_failed = {}
MAX_FAILS, LOCK_SECONDS = 5, 300


def _check_lock(key):
    fails, until = _failed.get(key, (0, 0))
    if until > time.time():
        raise ApiError(f"Terlalu banyak percobaan gagal. Coba lagi dalam {int(until - time.time())} detik.", 429)


def _register_fail(key):
    fails, _ = _failed.get(key, (0, 0))
    fails += 1
    _failed[key] = (0, time.time() + LOCK_SECONDS) if fails >= MAX_FAILS else (fails, 0)


@bp.post("/auth/login")
def login():
    data = body()
    ident = (data.get("identifier") or "").strip().lower()
    password, pin = data.get("password"), data.get("pin")
    device_id = (data.get("device_id") or "").strip()
    if not ident or not (password or pin):
        raise ApiError("Masukkan ID/email dan password atau PIN")
    _check_lock(ident)

    db = get_db()
    u = one(db.execute(
        "SELECT * FROM users WHERE lower(nip)=? OR lower(username)=? OR lower(email)=?", (ident, ident, ident)))
    valid = bool(u) and (
        (password and check_password_hash(u["password_hash"], password))
        or (pin and u["pin_hash"] and check_password_hash(u["pin_hash"], str(pin)))
    )
    if not valid:
        _register_fail(ident)
        audit("login_gagal", "auth", u["id"] if u else None, after={"identifier": ident}, user_id=u["id"] if u else None)
        db.commit()
        raise ApiError("ID/email atau password/PIN salah", 401)
    if not u["active"]:
        raise ApiError("Akun dinonaktifkan. Hubungi admin.", 403)

    if u["role"] != "admin" and setting_bool("device_binding"):
        if not device_id:
            raise ApiError("Identitas perangkat tidak terbaca")
        if not u["device_id"]:
            db.execute("UPDATE users SET device_id=?, device_info=?, device_bound_at=? WHERE id=?",
                       (device_id, (data.get("device_info") or "")[:250], now_iso(), u["id"]))
            audit("perangkat_didaftarkan", "users", u["id"], after={"device_id": device_id}, user_id=u["id"])
            u["device_id"] = device_id
        elif u["device_id"] != device_id:
            audit("login_perangkat_lain", "auth", u["id"], after={"device_id": device_id}, user_id=u["id"])
            db.commit()
            raise ApiError("Akun ini sudah terdaftar di perangkat lain. Satu akun hanya untuk satu HP. "
                           "Hubungi admin untuk reset perangkat.", 403, "device_mismatch")

    _failed.pop(ident, None)
    token = create_session(u["id"], device_id)
    audit("login", "auth", u["id"], after={"method": "pin" if pin and not password else "password"}, user_id=u["id"])
    db.commit()
    return ok({"token": token, "user": public_user(u)})


@bp.post("/auth/logout")
@auth_required()
def logout():
    get_db().execute("DELETE FROM sessions WHERE token=?", (current_token(),))
    audit("logout", "auth", g.user["id"])
    get_db().commit()
    return ok()


@bp.get("/me")
@auth_required()
def me():
    db = get_db()
    u = public_user(g.user)
    u["has_biometric"] = bool(db.execute("SELECT 1 FROM webauthn_credentials WHERE user_id=?", (g.user["id"],)).fetchone())
    if u["supervisor_id"]:
        sp = one(db.execute("SELECT name FROM users WHERE id=?", (u["supervisor_id"],)))
        u["supervisor_name"] = sp["name"] if sp else None
    s = get_settings()
    public_settings = {k: s.get(k) for k in (
        "company_name", "unit_name", "require_selfie", "require_face_match", "require_geofence", "require_qr", "require_biometric",
        "reminder_minutes_before", "device_binding")}
    return ok({"user": u, "settings": public_settings, "server_time": now_iso(), "tz": config.TZ_LABEL})


@bp.put("/me/profile")
@auth_required()
def update_profile():
    """Pegawai mengubah username & email sendiri. Shift default, atasan, dan foto referensi hanya diatur admin
    agar absensi/persetujuan tidak dapat dimanipulasi sendiri."""
    d = body()
    db = get_db()
    u = g.user
    changes = {}
    if "username" in d:
        username = str(d["username"] or "").strip().lower()
        if not re.fullmatch(r"[a-z0-9._-]{3,30}", username):
            raise ApiError("Username 3–30 karakter: huruf kecil, angka, titik, garis bawah, atau strip")
        changes["username"] = username
    if "email" in d:
        email = str(d["email"] or "").strip().lower()
        if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(email) > 120:
            raise ApiError("Format email tidak valid")
        changes["email"] = email or None
    changes = {k: v for k, v in changes.items() if v != u.get(k)}
    if not changes:
        return ok(public_user(u))
    check_login_identifiers(db, u["id"], changes.get("username"), changes.get("email"))
    try:
        db.execute(f"UPDATE users SET {', '.join(k + '=?' for k in changes)} WHERE id=?", (*changes.values(), u["id"]))
    except Exception as e:
        raise ApiError("Username / email sudah dipakai" if "UNIQUE" in str(e) else str(e))
    audit("ubah_profil", "users", u["id"], before={k: u.get(k) for k in changes}, after=changes)
    db.commit()
    return ok(public_user(one(db.execute("SELECT * FROM users WHERE id=?", (u["id"],)))))


@bp.post("/me/password")
@auth_required()
def change_password():
    data = body()
    if not check_password_hash(g.user["password_hash"], data.get("old_password") or ""):
        raise ApiError("Password lama salah")
    db = get_db()
    if data.get("new_password"):
        if len(data["new_password"]) < 8:
            raise ApiError("Password baru minimal 8 karakter")
        db.execute("UPDATE users SET password_hash=? WHERE id=?",
                   (generate_password_hash(data["new_password"]), g.user["id"]))
    if data.get("new_pin"):
        pin = str(data["new_pin"])
        if not pin.isdigit() or len(pin) != 6:
            raise ApiError("PIN harus 6 digit angka")
        db.execute("UPDATE users SET pin_hash=? WHERE id=?", (generate_password_hash(pin), g.user["id"]))
    audit("ubah_kredensial", "users", g.user["id"])
    db.commit()
    return ok()


# ---------------------------------------------------------------- WebAuthn (sidik jari / Face ID di HP)
def _rp():
    host = request.host.split(":")[0]
    origin = request.headers.get("Origin") or f"{request.scheme}://{request.host}"
    return host, origin


def _store_challenge(user_id, purpose, challenge):
    db = get_db()
    db.execute("DELETE FROM webauthn_challenges WHERE user_id=? AND purpose=?", (user_id, purpose))
    db.execute("INSERT INTO webauthn_challenges(user_id, purpose, challenge, expires_at) VALUES (?,?,?,?)",
               (user_id, purpose, bytes_to_base64url(challenge), (now() + timedelta(minutes=5)).isoformat()))
    db.commit()


def _pop_challenge(user_id, purpose):
    db = get_db()
    c = one(db.execute("SELECT * FROM webauthn_challenges WHERE user_id=? AND purpose=?", (user_id, purpose)))
    db.execute("DELETE FROM webauthn_challenges WHERE user_id=? AND purpose=?", (user_id, purpose))
    if not c or parse_dt(c["expires_at"]) < now():
        raise ApiError("Permintaan biometrik kedaluwarsa, ulangi")
    return base64url_to_bytes(c["challenge"])


@bp.post("/webauthn/register/options")
@auth_required()
def webauthn_register_options():
    rp_id, _ = _rp()
    u = g.user
    existing = rows(get_db().execute("SELECT credential_id FROM webauthn_credentials WHERE user_id=?", (u["id"],)))
    opts = generate_registration_options(
        rp_id=rp_id, rp_name=config.APP_NAME, user_id=str(u["id"]).encode(), user_name=u["username"],
        user_display_name=u["name"],
        authenticator_selection=AuthenticatorSelectionCriteria(
            authenticator_attachment=AuthenticatorAttachment.PLATFORM,
            resident_key=ResidentKeyRequirement.DISCOURAGED,
            user_verification=UserVerificationRequirement.REQUIRED),
        exclude_credentials=[PublicKeyCredentialDescriptor(id=base64url_to_bytes(c["credential_id"])) for c in existing],
    )
    _store_challenge(u["id"], "register", opts.challenge)
    return ok({"options": options_to_json(opts)})


@bp.post("/webauthn/register/verify")
@auth_required()
def webauthn_register_verify():
    rp_id, origin = _rp()
    challenge = _pop_challenge(g.user["id"], "register")
    try:
        v = verify_registration_response(credential=body().get("credential"), expected_challenge=challenge,
                                         expected_rp_id=rp_id, expected_origin=origin, require_user_verification=True)
    except Exception as e:
        raise ApiError(f"Registrasi biometrik gagal: {e}")
    db = get_db()
    db.execute("INSERT INTO webauthn_credentials(user_id, credential_id, public_key, sign_count, created_at) VALUES (?,?,?,?,?)",
               (g.user["id"], bytes_to_base64url(v.credential_id), bytes_to_base64url(v.credential_public_key),
                v.sign_count, now_iso()))
    audit("biometrik_didaftarkan", "webauthn_credentials", g.user["id"])
    db.commit()
    return ok()


@bp.post("/webauthn/auth/options")
@auth_required()
def webauthn_auth_options():
    rp_id, _ = _rp()
    creds = rows(get_db().execute("SELECT credential_id FROM webauthn_credentials WHERE user_id=?", (g.user["id"],)))
    if not creds:
        raise ApiError("Biometrik belum didaftarkan di perangkat ini", 400, "no_biometric")
    opts = generate_authentication_options(
        rp_id=rp_id, user_verification=UserVerificationRequirement.REQUIRED,
        allow_credentials=[PublicKeyCredentialDescriptor(id=base64url_to_bytes(c["credential_id"])) for c in creds])
    _store_challenge(g.user["id"], "auth", opts.challenge)
    return ok({"options": options_to_json(opts)})


@bp.post("/webauthn/auth/verify")
@auth_required()
def webauthn_auth_verify():
    rp_id, origin = _rp()
    cred = body().get("credential") or {}
    challenge = _pop_challenge(g.user["id"], "auth")
    db = get_db()
    stored = one(db.execute("SELECT * FROM webauthn_credentials WHERE user_id=? AND credential_id=?",
                            (g.user["id"], cred.get("id"))))
    if not stored:
        raise ApiError("Kredensial biometrik tidak dikenal")
    try:
        v = verify_authentication_response(
            credential=cred, expected_challenge=challenge, expected_rp_id=rp_id, expected_origin=origin,
            credential_public_key=base64url_to_bytes(stored["public_key"]),
            credential_current_sign_count=stored["sign_count"], require_user_verification=True)
    except Exception as e:
        raise ApiError(f"Verifikasi biometrik gagal: {e}")
    db.execute("UPDATE webauthn_credentials SET sign_count=? WHERE id=?", (v.new_sign_count, stored["id"]))
    token = secrets.token_urlsafe(24)
    db.execute("INSERT INTO biometric_tokens(token, user_id, expires_at) VALUES (?,?,?)",
               (token, g.user["id"], (now() + timedelta(minutes=3)).isoformat()))
    db.commit()
    return ok({"biometric_token": token})


def consume_biometric_token(user_id, token):
    if not token:
        return False
    db = get_db()
    r = one(db.execute("SELECT * FROM biometric_tokens WHERE token=? AND user_id=?", (token, user_id)))
    db.execute("DELETE FROM biometric_tokens WHERE token=?", (token,))
    return bool(r) and parse_dt(r["expires_at"]) >= now()
