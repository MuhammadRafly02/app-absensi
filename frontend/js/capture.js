/* Perangkat keras: GPS, kamera (selfie + liveness), pemindai QR, NFC, dan biometrik (WebAuthn) */
(function () {
  // ------------------------------------------------------------------ Konteks aman (HTTPS)
  // Kamera, GPS, dan biometrik diblokir browser jika halaman dibuka lewat http:// selain localhost.
  const Secure = {
    ok: window.isSecureContext,
    async httpsUrl() {
      try {
        const r = await fetch("/api/server-info").then((x) => x.json());
        if (!r.https_port) return null;
        return `https://${location.hostname}:${r.https_port}${location.pathname}${location.hash}`;
      } catch (_) { return null; }
    },
    message() {
      return "Halaman dibuka lewat HTTP sehingga kamera & GPS diblokir browser. Buka alamat HTTPS server (https://…:5443).";
    },
  };

  // ------------------------------------------------------------------ GPS
  const Geo = {
    supported: "geolocation" in navigator,
    /** Ambil beberapa sampel lokasi; variasi antar-sampel dipakai server untuk deteksi fake GPS. */
    sample(n = 3, timeoutMs = 15000) {
      return new Promise((resolve, reject) => {
        if (!Secure.ok) return reject(new Error(Secure.message()));
        if (!Geo.supported) return reject(new Error("Perangkat tidak mendukung GPS"));
        const samples = [];
        let last = null;
        const finish = () => {
          navigator.geolocation.clearWatch(id);
          clearTimeout(timer);
          if (!last) return reject(new Error("Lokasi tidak didapat. Aktifkan GPS dan izinkan akses lokasi."));
          const best = samples.reduce((a, b) => (b.coords.accuracy < a.coords.accuracy ? b : a), samples[0]);
          resolve({
            lat: best.coords.latitude, lng: best.coords.longitude, accuracy: best.coords.accuracy,
            altitude: best.coords.altitude, speed: best.coords.speed,
            timestamp: best.timestamp, device_now: Date.now(),
            samples: samples.map((s) => [s.coords.latitude, s.coords.longitude, s.coords.accuracy]),
            mock: false,
          });
        };
        const id = navigator.geolocation.watchPosition(
          (pos) => { last = pos; samples.push(pos); if (samples.length >= n) finish(); },
          (err) => {
            navigator.geolocation.clearWatch(id); clearTimeout(timer);
            const msg = { 1: "Izin lokasi ditolak. Aktifkan izin lokasi untuk aplikasi ini.", 2: "Sinyal GPS tidak tersedia.", 3: "Waktu habis mendapatkan lokasi." }[err.code];
            reject(new Error(msg || err.message));
          },
          { enableHighAccuracy: true, maximumAge: 0, timeout: timeoutMs }
        );
        const timer = setTimeout(finish, timeoutMs);
      });
    },
    distance(lat1, lng1, lat2, lng2) {
      const R = 6371000, r = Math.PI / 180;
      const dp = (lat2 - lat1) * r, dl = (lng2 - lng1) * r;
      const a = Math.sin(dp / 2) ** 2 + Math.cos(lat1 * r) * Math.cos(lat2 * r) * Math.sin(dl / 2) ** 2;
      return 2 * R * Math.asin(Math.sqrt(a));
    },
    nearest(pos, locations) {
      let best = null;
      for (const l of locations || []) {
        const d = Geo.distance(pos.lat, pos.lng, l.lat, l.lng);
        if (!best || d < best.distance) best = { loc: l, distance: d };
      }
      return best;
    },
  };

  // ------------------------------------------------------------------ Kamera
  const Camera = {
    stream: null,
    async open(video, facing = "user") {
      Camera.stop();
      if (!Secure.ok) throw new Error(Secure.message());
      if (!navigator.mediaDevices?.getUserMedia) throw new Error("Kamera tidak didukung browser ini.");
      const get = (c) => navigator.mediaDevices.getUserMedia({ video: c, audio: false });
      // Dari batasan paling lengkap ke paling longgar, lalu coba tiap kamera satu per satu.
      const attempts = [{ facingMode: facing, width: { ideal: 720 }, height: { ideal: 960 } }, { facingMode: facing }, true];
      let lastErr = null;
      const tryOpen = async (c) => {
        try { Camera.stream = await get(c); return true; } catch (e) {
          lastErr = e;
          if (e.name === "NotAllowedError" || e.name === "SecurityError") throw Camera.explain(e);
          return false;
        }
      };
      for (let round = 0; round < 2 && !Camera.stream; round++) {
        for (const c of attempts) if (await tryOpen(c)) break;
        if (!Camera.stream && round === 0) await new Promise((r) => setTimeout(r, 700));
      }
      if (!Camera.stream) {
        const cams = (await navigator.mediaDevices.enumerateDevices().catch(() => [])).filter((d) => d.kind === "videoinput" && d.deviceId);
        for (const cam of cams) if (await tryOpen({ deviceId: { exact: cam.deviceId } })) break;
      }
      if (!Camera.stream) throw Camera.explain(lastErr);
      video.srcObject = Camera.stream;
      video.setAttribute("playsinline", "");
      video.muted = true;
      try {
        await video.play();
        await new Promise((r) => (video.videoWidth ? r() : (video.onloadedmetadata = r)));
      } catch (e) {
        Camera.stop();
        throw Camera.explain(e);
      }
      return Camera.stream;
    },
    explain(e) {
      const n = e && e.name;
      if (n === "NotAllowedError" || n === "SecurityError") return new Error("Izin kamera ditolak. Aktifkan izin kamera untuk situs ini di pengaturan browser.");
      if (n === "NotFoundError" || n === "DevicesNotFoundError") return new Error("Tidak ada kamera yang terdeteksi di perangkat ini.");
      if (n === "NotReadableError" || n === "AbortError" || n === "TrackStartError") {
        return new Error("Kamera tidak dapat dinyalakan. Kemungkinan sedang dipakai aplikasi/tab lain (Zoom, Meet, WhatsApp Web), atau browser ini hanya memiliki kamera virtual. Tutup aplikasi lain, atau buka aplikasi lewat Chrome/Edge biasa (bukan browser di dalam VS Code) atau dari HP.");
      }
      return new Error("Kamera tidak dapat dibuka" + (e && e.message ? ": " + e.message : "."));
    },
    stop() { if (Camera.stream) Camera.stream.getTracks().forEach((t) => t.stop()); Camera.stream = null; },
    grab(video, maxW = 640, quality = 0.85, mirror = true) {
      const k = Math.min(1, maxW / video.videoWidth);
      const c = document.createElement("canvas");
      c.width = Math.round(video.videoWidth * k);
      c.height = Math.round(video.videoHeight * k);
      const ctx = c.getContext("2d");
      if (mirror) { ctx.translate(c.width, 0); ctx.scale(-1, 1); }
      ctx.drawImage(video, 0, 0, c.width, c.height);
      return c.toDataURL("image/jpeg", quality);
    },
    /** Selfie + liveness: ambil beberapa frame sambil pengguna bergerak/berkedip. */
    async liveSelfie(video, onHint) {
      const frames = [];
      const steps = ["Lihat ke kamera…", "Kedipkan mata…", "Gerakkan kepala sedikit ke kiri…", "Tahan, mengambil foto…"];
      for (let i = 0; i < steps.length; i++) {
        onHint && onHint(steps[i]);
        await new Promise((r) => setTimeout(r, 700));
        if (i < 3) frames.push(Camera.grab(video, 240, 0.7));
      }
      return { photo: Camera.grab(video, 640, 0.85), frames };
    },
  };

  // ------------------------------------------------------------------ QR
  const QR = {
    async scan(video, { signal } = {}) {
      await Camera.open(video, "environment");
      let detector = null;
      if ("BarcodeDetector" in window) {
        try { detector = new BarcodeDetector({ formats: ["qr_code"] }); } catch (_) { detector = null; }
      }
      const canvas = document.createElement("canvas");
      const ctx = canvas.getContext("2d", { willReadFrequently: true });
      while (!signal?.aborted) {
        try {
          if (detector) {
            const codes = await detector.detect(video);
            if (codes.length) return codes[0].rawValue;
          } else if (window.jsQR) {
            const k = Math.min(1, 640 / video.videoWidth);
            canvas.width = video.videoWidth * k; canvas.height = video.videoHeight * k;
            ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
            const img = ctx.getImageData(0, 0, canvas.width, canvas.height);
            const r = jsQR(img.data, img.width, img.height, { inversionAttempts: "dontInvert" });
            if (r && r.data) return r.data;
          }
        } catch (_) { /* frame belum siap */ }
        await new Promise((r) => setTimeout(r, 180));
      }
      throw new Error("Pemindaian dibatalkan");
    },
  };

  // ------------------------------------------------------------------ NFC (Chrome Android)
  const NFC = {
    supported: "NDEFReader" in window,
    async read({ signal } = {}) {
      if (!NFC.supported) throw new Error("NFC tidak didukung di perangkat/browser ini (gunakan Chrome Android).");
      const reader = new NDEFReader();
      await reader.scan({ signal });
      return new Promise((resolve, reject) => {
        reader.onreadingerror = () => reject(new Error("Tag NFC tidak terbaca, coba tempelkan lagi."));
        reader.onreading = (ev) => {
          for (const rec of ev.message.records) {
            if (rec.recordType === "text" || rec.recordType === "url") {
              const dec = new TextDecoder(rec.encoding || "utf-8");
              return resolve(dec.decode(rec.data));
            }
          }
          reject(new Error("Tag NFC tidak berisi kode absensi"));
        };
      });
    },
    async write(text) {
      if (!NFC.supported) throw new Error("NFC tidak didukung di perangkat/browser ini (gunakan Chrome Android).");
      const w = new NDEFReader();
      await w.write({ records: [{ recordType: "text", data: text }] });
    },
  };

  // ------------------------------------------------------------------ Biometrik HP (WebAuthn: sidik jari / Face ID)
  const b64u = {
    toBuf(s) {
      s = s.replace(/-/g, "+").replace(/_/g, "/");
      const pad = s.length % 4 ? "=".repeat(4 - (s.length % 4)) : "";
      return Uint8Array.from(atob(s + pad), (c) => c.charCodeAt(0)).buffer;
    },
    fromBuf(buf) {
      return btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
    },
  };

  function credToJSON(c) {
    if (typeof c.toJSON === "function") { try { return c.toJSON(); } catch (_) { /* fallback */ } }
    const r = c.response, out = { id: c.id, rawId: b64u.fromBuf(c.rawId), type: c.type, clientExtensionResults: c.getClientExtensionResults?.() || {}, response: {} };
    out.response.clientDataJSON = b64u.fromBuf(r.clientDataJSON);
    if (r.attestationObject) {
      out.response.attestationObject = b64u.fromBuf(r.attestationObject);
      if (r.getTransports) out.response.transports = r.getTransports();
    }
    if (r.authenticatorData) {
      out.response.authenticatorData = b64u.fromBuf(r.authenticatorData);
      out.response.signature = b64u.fromBuf(r.signature);
      if (r.userHandle) out.response.userHandle = b64u.fromBuf(r.userHandle);
    }
    out.authenticatorAttachment = c.authenticatorAttachment;
    return out;
  }

  const Bio = {
    supported: !!window.PublicKeyCredential,
    async available() {
      if (!Bio.supported) return false;
      try { return await PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable(); } catch (_) { return false; }
    },
    async register() {
      const { data } = await API.post("/api/webauthn/register/options");
      const o = JSON.parse(data.options);
      o.challenge = b64u.toBuf(o.challenge);
      o.user.id = b64u.toBuf(o.user.id);
      (o.excludeCredentials || []).forEach((c) => (c.id = b64u.toBuf(c.id)));
      const cred = await navigator.credentials.create({ publicKey: o });
      await API.post("/api/webauthn/register/verify", { credential: credToJSON(cred) });
    },
    async verify() {
      const { data } = await API.post("/api/webauthn/auth/options");
      const o = JSON.parse(data.options);
      o.challenge = b64u.toBuf(o.challenge);
      (o.allowCredentials || []).forEach((c) => (c.id = b64u.toBuf(c.id)));
      const cred = await navigator.credentials.get({ publicKey: o });
      const r = await API.post("/api/webauthn/auth/verify", { credential: credToJSON(cred) });
      return r.data.biometric_token;
    },
  };

  Object.assign(window, { Secure, Geo, Camera, QR, NFC, Bio });
})();
