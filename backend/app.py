import argparse
import io
import mimetypes
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from flask import Flask, abort, jsonify, send_file, send_from_directory  # noqa: E402
from werkzeug.exceptions import HTTPException  # noqa: E402

import config  # noqa: E402
import selfiestore  # noqa: E402
from core import ApiError, load_user_from_token, now  # noqa: E402
from db import close_db, init_db  # noqa: E402
from routes import admin, attendance, auth, facereg, reports, requests  # noqa: E402


def create_app(seed_demo=True):
    config.ensure_dirs()
    init_db(seed_demo=seed_demo)
    selfiestore.migrate_files(now().isoformat(timespec="seconds"))
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024
    app.config["JSON_SORT_KEYS"] = False
    app.teardown_appcontext(close_db)
    for m in (auth, attendance, requests, admin, reports, facereg):
        app.register_blueprint(m.bp)

    @app.errorhandler(ApiError)
    def api_error(e):
        return jsonify({"ok": False, "error": e.message, "code": e.code}), e.status

    @app.errorhandler(HTTPException)
    def http_error(e):
        return jsonify({"ok": False, "error": e.description}), e.code

    @app.errorhandler(Exception)
    def server_error(e):
        app.logger.exception(e)
        return jsonify({"ok": False, "error": "Terjadi kesalahan pada server"}), 500

    @app.after_request
    def headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault("Permissions-Policy", "geolocation=(self), camera=(self)")
        return resp

    @app.get("/api/server-info")
    def server_info():
        return jsonify({"ok": True, "https_port": config.HTTPS_PORT})

    @app.get("/uploads/<path:path>")
    def uploads(path):
        u = load_user_from_token()
        if not u:
            abort(401)
        if u["role"] == "satpam" and not re.search(rf"_{u['id']}_", os.path.basename(path)):
            abort(403)
        data = selfiestore.get(path)
        if data is not None:
            mime = mimetypes.guess_type(path)[0] or "image/jpeg"
            resp = send_file(io.BytesIO(data), mimetype=mime)
            resp.headers["Cache-Control"] = "private, max-age=3600"
            return resp
        return send_from_directory(config.UPLOAD_DIR, path)

    @app.get("/sw.js")
    def sw():
        resp = send_from_directory(config.FRONTEND_DIR, "sw.js")
        resp.headers["Cache-Control"] = "no-cache"
        resp.headers["Service-Worker-Allowed"] = "/"
        return resp

    @app.get("/")
    @app.get("/<path:path>")
    def frontend(path="index.html"):
        if path.startswith("api/"):
            abort(404)
        full = os.path.join(config.FRONTEND_DIR, path)
        if os.path.isfile(full):
            resp = send_from_directory(config.FRONTEND_DIR, path)
            if path.endswith((".js", ".css", ".html", ".webmanifest")):
                resp.headers["Cache-Control"] = "no-cache"
            return resp
        return send_from_directory(config.FRONTEND_DIR, "index.html")

    return app


if __name__ == "__main__":
    import threading

    from cheroot.ssl.builtin import BuiltinSSLAdapter
    from cheroot.wsgi import Server

    from certs import ensure_cert, local_ips

    p = argparse.ArgumentParser(description="Server Absensi Satpam PTPN")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=int(os.environ.get("ABSENSI_PORT", 5000)), help="Port HTTP")
    p.add_argument("--https-port", type=int, default=int(os.environ.get("ABSENSI_HTTPS_PORT", 5443)), help="Port HTTPS")
    p.add_argument("--no-https", action="store_true")
    a = p.parse_args()
    config.HTTPS_PORT = 0 if a.no_https else a.https_port

    import socket
    for port in [a.port] + ([] if a.no_https else [a.https_port]):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                sys.exit(f"\n[GAGAL] Port {port} sudah dipakai. Kemungkinan server Absensi sudah berjalan di jendela lain.\n"
                         f"Tutup jendela server yang lama, atau jalankan dengan port lain, contoh: python app.py --port 5001 --https-port 5444\n")

    application = create_app()

    servers = [Server((a.host, a.port), application, numthreads=16, request_queue_size=100)]
    if not a.no_https:
        crt, key = ensure_cert()
        https = Server((a.host, a.https_port), application, numthreads=16, request_queue_size=100)
        https.ssl_adapter = BuiltinSSLAdapter(crt, key)
        servers.append(https)

    ips = [i for i in local_ips() if i != "127.0.0.1"]
    print("\n=== Absensi Satpam PTPN — server berjalan ===")
    print(f"Komputer ini : http://localhost:{a.port}")
    if not a.no_https:
        for ip in ips:
            print(f"HP / jaringan: https://{ip}:{a.https_port}   <- gunakan alamat HTTPS ini di HP (kamera & GPS)")
    print("Tekan Ctrl+C untuk berhenti.\n", flush=True)

    for s in servers[1:]:
        threading.Thread(target=s.safe_start, daemon=True).start()
    try:
        servers[0].start()
    except KeyboardInterrupt:
        pass
    finally:
        for s in servers:
            s.stop()
