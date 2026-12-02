/* Klien API + identitas perangkat + sinkronisasi waktu server */
(function () {
  const TOKEN_KEY = "absensi.token";
  const DEVICE_KEY = "absensi.device";

  function uuid() {
    if (crypto.randomUUID) return crypto.randomUUID();
    return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
      const r = (crypto.getRandomValues(new Uint8Array(1))[0] & 15);
      return (c === "x" ? r : (r & 0x3) | 0x8).toString(16);
    });
  }

  // Cookie dibagi antar-port (http:5000 dan https:5443 di host yang sama); localStorage tidak.
  function getCookie(name) {
    const m = document.cookie.match(new RegExp("(?:^|; )" + name + "=([^;]*)"));
    return m ? decodeURIComponent(m[1]) : null;
  }

  function deviceId() {
    let id = getCookie(DEVICE_KEY) || localStorage.getItem(DEVICE_KEY);
    if (!id) id = uuid();
    localStorage.setItem(DEVICE_KEY, id);
    document.cookie = `${DEVICE_KEY}=${encodeURIComponent(id)}; max-age=315360000; path=/; SameSite=Lax`;
    return id;
  }

  function deviceInfo() {
    const ua = navigator.userAgent;
    const m = ua.match(/\(([^)]+)\)/);
    return `${m ? m[1] : ua}`.slice(0, 200);
  }

  class ApiError extends Error {
    constructor(msg, status, code) { super(msg); this.status = status; this.code = code; }
  }

  const API = {
    token: localStorage.getItem(TOKEN_KEY),
    serverOffset: 0, // ms: waktu server - waktu perangkat
    setToken(t) { this.token = t; t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY); },
    deviceId, deviceInfo,
    serverNow() { return new Date(Date.now() + this.serverOffset); },
    syncTime(iso) { if (iso) this.serverOffset = new Date(iso).getTime() - Date.now(); },

    async request(method, path, data, opts = {}) {
      const headers = { "Accept": "application/json" };
      if (data !== undefined) headers["Content-Type"] = "application/json";
      if (this.token) headers["Authorization"] = `Bearer ${this.token}`;
      let res;
      try {
        res = await fetch(path, { method, headers, body: data !== undefined ? JSON.stringify(data) : undefined });
      } catch (e) {
        throw new ApiError("Tidak ada koneksi internet", 0, "offline");
      }
      let json = null;
      try { json = await res.json(); } catch (_) { /* non-json */ }
      if (!res.ok || !json || json.ok === false) {
        const msg = (json && json.error) || `Kesalahan server (${res.status})`;
        if (res.status === 401 && !opts.noAuthRedirect) {
          this.setToken(null);
          window.dispatchEvent(new CustomEvent("auth:expired", { detail: msg }));
        }
        throw new ApiError(msg, res.status, json && json.code);
      }
      return json;
    },
    get(p) { return this.request("GET", p); },
    post(p, d = {}) { return this.request("POST", p, d); },
    put(p, d = {}) { return this.request("PUT", p, d); },
    del(p) { return this.request("DELETE", p); },
    withToken(url) { return url + (url.includes("?") ? "&" : "?") + "token=" + encodeURIComponent(this.token || ""); },
    upload(path) { return path ? this.withToken("/uploads/" + path) : ""; },
    ApiError,
  };
  window.API = API;
})();
