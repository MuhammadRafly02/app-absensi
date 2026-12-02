/* Utilitas UI: escape, format tanggal Indonesia, toast, modal, form */
(function () {
  const HARI = ["Minggu", "Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu"];
  const BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November", "Desember"];
  const STATUS = {
    hadir: "Hadir", terlambat: "Terlambat", cuti: "Cuti", izin: "Izin", sakit: "Sakit", libur: "Libur",
    alpha: "Tanpa Ket.", belum_absen: "Belum Absen", terjadwal: "Terjadwal", tidak_terdaftar: "-",
    pending: "Menunggu", approved: "Disetujui", rejected: "Ditolak", cancelled: "Dibatalkan",
  };
  const ROLE = { satpam: "Anggota Satpam", atasan: "Atasan / Danru", admin: "Admin HR" };
  const TZ = "Asia/Makassar";
  const TZ_LABEL = "WITA";

  const UI = {
    HARI, BULAN, STATUS, ROLE, TZ_LABEL,
    esc(s) {
      return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    },
    $(sel, root = document) { return root.querySelector(sel); },
    $$(sel, root = document) { return [...root.querySelectorAll(sel)]; },

    // tanggal & waktu (selalu ditampilkan dalam WITA)
    parts(d) {
      const f = new Intl.DateTimeFormat("en-GB", { timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", weekday: "short", hour12: false });
      const o = {};
      f.formatToParts(d).forEach((p) => (o[p.type] = p.value));
      return o;
    },
    time(iso, sec = false) {
      if (!iso) return "--:--";
      const p = UI.parts(new Date(iso));
      return `${p.hour === "24" ? "00" : p.hour}:${p.minute}${sec ? ":" + p.second : ""}`;
    },
    dateLong(isoOrDate) {
      const d = typeof isoOrDate === "string" && isoOrDate.length === 10 ? new Date(isoOrDate + "T12:00:00+08:00") : new Date(isoOrDate);
      const p = UI.parts(d);
      const wd = new Date(`${p.year}-${p.month}-${p.day}T12:00:00+08:00`).getUTCDay();
      return `${HARI[wd]}, ${+p.day} ${BULAN[+p.month - 1]} ${p.year}`;
    },
    dateShort(ymd) {
      if (!ymd) return "-";
      const [y, m, d] = ymd.slice(0, 10).split("-");
      return `${+d} ${BULAN[+m - 1].slice(0, 3)} ${y}`;
    },
    dateTime(iso) { return iso ? `${UI.dateShort(UI.ymd(new Date(iso)))} ${UI.time(iso)}` : "-"; },
    ymd(d = API.serverNow()) { const p = UI.parts(d); return `${p.year}-${p.month}-${p.day}`; },
    ym(d = API.serverNow()) { return UI.ymd(d).slice(0, 7); },
    monthLabel(ym) { const [y, m] = ym.split("-"); return `${BULAN[+m - 1]} ${y}`; },
    weekday(ymd) { return new Date(ymd + "T12:00:00+08:00").getUTCDay(); },
    mins(m) { m = +m || 0; return `${Math.floor(m / 60)}j ${String(m % 60).padStart(2, "0")}m`; },
    rupiah(v) { return "Rp " + Math.round(+v || 0).toLocaleString("id-ID"); },
    initials(name) { return (name || "?").split(/\s+/).slice(0, 2).map((s) => s[0]).join("").toUpperCase(); },
    chip(status, label) { return `<span class="chip ${UI.esc(status)}">${UI.esc(label || STATUS[status] || status)}</span>`; },
    ago(iso) {
      const s = (API.serverNow() - new Date(iso)) / 1000;
      if (s < 60) return "baru saja";
      if (s < 3600) return `${Math.floor(s / 60)} menit lalu`;
      if (s < 86400) return `${Math.floor(s / 3600)} jam lalu`;
      return UI.dateShort(UI.ymd(new Date(iso)));
    },

    loading(el) { el.innerHTML = `<div class="loading"><div class="spinner dark"></div></div>`; },
    empty(text, ic = "file") { return `<div class="empty">${icon(ic)}<p>${UI.esc(text)}</p></div>`; },

    toast(msg, type = "info", ms = 3800) {
      const box = document.getElementById("toasts");
      const el = document.createElement("div");
      el.className = `toast ${type}`;
      el.innerHTML = `${icon(type === "success" ? "checkCircle" : type === "error" ? "xCircle" : "bell")}<div>${UI.esc(msg)}</div>`;
      el.querySelector("svg").style.cssText = "width:20px;height:20px;flex-shrink:0";
      box.appendChild(el);
      setTimeout(() => el.remove(), ms);
    },

    modal(title, html, { onOpen, wide } = {}) {
      const ov = document.createElement("div");
      ov.className = "overlay";
      ov.innerHTML = `<div class="sheet" style="${wide ? "max-width:900px" : ""}"><div class="grab"></div>
        <div class="sheet-head"><h3>${UI.esc(title)}</h3><button class="icon-btn" data-close style="background:var(--gray-100);color:var(--navy-800)">${icon("x")}</button></div>
        <div class="sheet-body">${html}</div></div>`;
      const close = () => { ov.remove(); ov.dispatchEvent(new Event("closed")); };
      ov.addEventListener("click", (e) => { if (e.target === ov || e.target.closest("[data-close]")) close(); });
      document.body.appendChild(ov);
      const api = { el: ov, body: ov.querySelector(".sheet-body"), close };
      onOpen && onOpen(api);
      return api;
    },

    confirm(title, text, { okText = "Ya, lanjutkan", danger = false, input = false } = {}) {
      return new Promise((resolve) => {
        let done = false;
        const m = UI.modal(title, `<p style="margin-top:0">${UI.esc(text)}</p>
          ${input ? `<label class="field"><span>${UI.esc(input)}</span><textarea data-note></textarea></label>` : ""}
          <div class="row" style="justify-content:flex-end"><button class="btn ghost" data-close>Batal</button>
          <button class="btn ${danger ? "red" : ""}" data-ok>${UI.esc(okText)}</button></div>`);
        m.el.querySelector("[data-ok]").onclick = () => {
          done = true;
          const note = input ? m.el.querySelector("[data-note]").value : true;
          m.close();
          resolve(note);
        };
        m.el.addEventListener("closed", () => { if (!done) resolve(null); });
      });
    },

    zoom(src, caption = "") {
      UI.modal(caption || "Foto", `<div class="zoom"><img src="${UI.esc(src)}" alt="foto"></div>`);
    },

    formData(form) {
      const o = {};
      new FormData(form).forEach((v, k) => (o[k] = v));
      UI.$$("input[type=checkbox]", form).forEach((c) => (o[c.name] = c.checked ? "1" : "0"));
      return o;
    },

    async busy(btn, fn) {
      const html = btn.innerHTML;
      btn.disabled = true;
      btn.innerHTML = `<div class="spinner"></div>`;
      try { return await fn(); } finally { btn.disabled = false; btn.innerHTML = html; }
    },

    readFile(file, maxDim = 1600) {
      return new Promise((resolve, reject) => {
        if (!file) return resolve(null);
        if (file.size > 6 * 1024 * 1024) return reject(new Error("Ukuran file maksimal 6 MB"));
        const r = new FileReader();
        r.onload = () => {
          if (!file.type.startsWith("image/")) return resolve(r.result);
          const img = new Image();
          img.onload = () => {
            const k = Math.min(1, maxDim / Math.max(img.width, img.height));
            const c = document.createElement("canvas");
            c.width = img.width * k; c.height = img.height * k;
            c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
            resolve(c.toDataURL("image/jpeg", 0.85));
          };
          img.onerror = () => resolve(r.result);
          img.src = r.result;
        };
        r.onerror = () => reject(r.error);
        r.readAsDataURL(file);
      });
    },

    download(url) {
      const a = document.createElement("a");
      a.href = API.withToken(url);
      a.rel = "noopener";
      document.body.appendChild(a);
      a.click();
      a.remove();
    },

    async notify(title, body, tag) {
      if (!("Notification" in window) || Notification.permission !== "granted") return;
      const reg = navigator.serviceWorker && (await navigator.serviceWorker.getRegistration());
      if (reg && reg.active) reg.active.postMessage({ type: "notify", title, body, tag });
      else new Notification(title, { body, icon: "/img/icon-192.png", tag });
    },
  };
  window.UI = UI;
})();
