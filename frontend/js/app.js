/* Aplikasi utama: login, router, kerangka tampilan, notifikasi & pengingat */
(function () {
  window.Views = window.Views || {};

  const NAV = {
    employee: [
      { r: "beranda", t: "Beranda", i: "home" },
      { r: "riwayat", t: "Riwayat", i: "history" },
      { r: "pengajuan", t: "Pengajuan", i: "file" },
      { r: "notifikasi", t: "Notifikasi", i: "bell" },
      { r: "profil", t: "Profil", i: "user" },
    ],
    manager: [
      { r: "dashboard", t: "Dashboard", i: "chart" },
      { r: "beranda", t: "Absen", i: "clock" },
      { r: "persetujuan", t: "Persetujuan", i: "checkCircle" },
      { r: "kelola", t: "Kelola", i: "grid" },
      { r: "profil", t: "Profil", i: "user" },
    ],
  };

  const SIDEBAR = [
    { g: "Utama" },
    { r: "dashboard", t: "Dashboard", i: "chart", roles: ["atasan", "admin"] },
    { r: "beranda", t: "Absen Saya", i: "clock" },
    { r: "riwayat", t: "Riwayat Saya", i: "history" },
    { r: "pengajuan", t: "Pengajuan Saya", i: "file" },
    { g: "Manajemen", roles: ["atasan", "admin"] },
    { r: "persetujuan", t: "Persetujuan", i: "checkCircle", roles: ["atasan", "admin"] },
    { r: "absensi", t: "Data Absensi", i: "list", roles: ["atasan", "admin"] },
    { r: "pegawai", t: "Pegawai", i: "users", roles: ["atasan", "admin"] },
    { r: "jadwal", t: "Jadwal & Shift", i: "calendar", roles: ["atasan", "admin"] },
    { r: "libur", t: "Hari Libur", i: "sun", roles: ["admin"] },
    { r: "lokasi", t: "Lokasi, QR & NFC", i: "pin", roles: ["atasan", "admin"] },
    { g: "Laporan", roles: ["atasan", "admin"] },
    { r: "laporan", t: "Laporan & Ekspor", i: "download", roles: ["atasan", "admin"] },
    { r: "payroll", t: "Payroll", i: "wallet", roles: ["atasan", "admin"] },
    { g: "Sistem", roles: ["atasan", "admin"] },
    { r: "pengumuman", t: "Pengumuman", i: "megaphone", roles: ["atasan", "admin"] },
    { r: "audit", t: "Audit Log", i: "audit", roles: ["admin"] },
    { r: "pengaturan", t: "Pengaturan", i: "settings", roles: ["admin"] },
    { g: "Akun" },
    { r: "notifikasi", t: "Notifikasi", i: "bell" },
    { r: "profil", t: "Profil", i: "user" },
  ];

  const TITLES = {
    beranda: "Absensi Hari Ini", riwayat: "Riwayat Kehadiran", pengajuan: "Pengajuan", notifikasi: "Notifikasi",
    profil: "Profil Saya", dashboard: "Dashboard Kehadiran", persetujuan: "Persetujuan", absensi: "Data Absensi",
    pegawai: "Data Pegawai", jadwal: "Jadwal & Shift", libur: "Hari Libur", lokasi: "Lokasi, QR & NFC",
    laporan: "Laporan & Ekspor", payroll: "Integrasi Payroll", pengumuman: "Pengumuman", audit: "Audit Log",
    pengaturan: "Pengaturan Sistem", kelola: "Menu Kelola", "qr-display": "QR Dinamis",
  };

  const App = {
    user: null, settings: {}, unread: 0, lastNotifId: 0, current: null,
    isManager() { return App.user && ["atasan", "admin"].includes(App.user.role); },
    can(roles) { return !roles || roles.includes(App.user.role); },

    async checkSecure() {
      if (Secure.ok) return;
      const url = await Secure.httpsUrl();
      const el = document.createElement("div");
      el.style.cssText = "position:sticky;top:0;z-index:300;background:#fef4e2;color:#8a5a00;padding:10px 14px;font-size:13px;font-weight:600;text-align:center;border-bottom:2px solid #f5a623";
      el.innerHTML = `⚠ Dibuka lewat HTTP — kamera, GPS & sidik jari diblokir browser. ${url ? `<a href="${UI.esc(url)}" style="color:#0f2a44;text-decoration:underline">Buka versi HTTPS</a> (terima peringatan sertifikat).` : "Gunakan alamat HTTPS server."}`;
      document.body.prepend(el);
    },

    async boot() {
      App.checkSecure();
      if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
      window.addEventListener("hashchange", () => App.route());
      window.addEventListener("auth:expired", (e) => { App.user = null; UI.toast(e.detail, "error"); App.showLogin(); });
      window.addEventListener("offline:changed", () => App.updateOfflineBanner());
      if (!API.token) return App.showLogin();
      try {
        await App.loadMe();
      } catch (e) {
        const cached = Offline.cached("me");
        if (e.code === "offline" && cached) {
          App.user = cached.user; App.settings = cached.settings;
          UI.toast("Mode offline — data terakhir ditampilkan", "info");
        } else return App.showLogin();
      }
      App.start();
    },

    async loadMe() {
      const r = await API.get("/api/me");
      API.syncTime(r.data.server_time);
      App.user = r.data.user;
      App.settings = r.data.settings;
      Offline.cache("me", r.data);
    },

    start() {
      App.renderShell();
      if (!location.hash || location.hash === "#/" || location.hash === "#/login") {
        location.hash = App.isManager() ? "#/dashboard" : "#/beranda";
      } else App.route();
      App.pollNotifications(true);
      clearInterval(App._poll);
      App._poll = setInterval(() => App.pollNotifications(), 30000);
      clearInterval(App._remind);
      App._remind = setInterval(() => App.checkReminder(), 60000);
      Offline.sync();
      if ("Notification" in window && Notification.permission === "default") {
        setTimeout(() => Notification.requestPermission().catch(() => {}), 2500);
      }
    },

    // ---------------------------------------------------------------- login
    showLogin() {
      clearInterval(App._poll);
      const s = Offline.cached("me")?.settings || {};
      const root = document.getElementById("app");
      let mode = "password", pin = "";
      root.innerHTML = `
        <div class="login-wrap">
          <div class="login-top">
            <div class="logos">
              <div class="logo-badge"><img src="/img/logo-ptpn.jpg" alt="Logo PTPN"></div>
              <div class="logo-badge"><img src="/img/logo-satpam.jpg" alt="Logo Satpam"></div>
            </div>
            <h1>Absensi Satpam</h1>
            <p>${UI.esc(s.company_name || "PT Perkebunan Nusantara")}</p>
          </div>
          <div class="login-card">
            <h2 style="margin-bottom:4px">Selamat datang 👋</h2>
            <p class="muted" style="margin:0 0 16px;font-size:14px">Masuk untuk mencatat kehadiran Anda.</p>
            <div class="tabs" style="margin-bottom:16px"><button class="active" data-mode="password">Password</button><button data-mode="pin">PIN</button></div>
            <form id="loginForm" autocomplete="on">
              <label class="field"><span>NIP / Username / Email</span>
                <input name="identifier" required autocomplete="username" placeholder="contoh: SAT001 atau admin" autocapitalize="none"></label>
              <div data-pw>
                <label class="field"><span>Password</span>
                  <input name="password" type="password" autocomplete="current-password" placeholder="••••••••"></label>
              </div>
              <div data-pin class="hidden">
                <div class="pin-dots">${"<i></i>".repeat(6)}</div>
                <div class="keypad">${[1, 2, 3, 4, 5, 6, 7, 8, 9, "C", 0, "⌫"].map((k) => `<button type="button" data-k="${k}">${k}</button>`).join("")}</div>
              </div>
              <button class="btn block" style="margin-top:16px;padding:15px" type="submit">${icon("login")} Masuk</button>
            </form>
            <div class="login-foot">${icon("shieldCheck").replace("<svg", '<svg style="width:14px;height:14px;vertical-align:-2px"')}
              Satu akun hanya dapat dipakai di satu perangkat terdaftar.<br>ID Perangkat: <code>${API.deviceId().slice(0, 8)}</code></div>
          </div>
        </div>`;
      const form = UI.$("#loginForm");
      const dots = () => UI.$$(".pin-dots i").forEach((d, i) => d.classList.toggle("on", i < pin.length));
      UI.$$("[data-mode]").forEach((b) => (b.onclick = () => {
        mode = b.dataset.mode;
        UI.$$("[data-mode]").forEach((x) => x.classList.toggle("active", x === b));
        UI.$("[data-pw]").classList.toggle("hidden", mode !== "password");
        UI.$("[data-pin]").classList.toggle("hidden", mode !== "pin");
      }));
      UI.$$("[data-k]").forEach((b) => (b.onclick = () => {
        const k = b.dataset.k;
        if (k === "C") pin = "";
        else if (k === "⌫") pin = pin.slice(0, -1);
        else if (pin.length < 6) pin += k;
        dots();
        if (pin.length === 6) form.requestSubmit();
      }));
      form.onsubmit = async (e) => {
        e.preventDefault();
        const d = UI.formData(form);
        const payload = { identifier: d.identifier, device_id: API.deviceId(), device_info: API.deviceInfo() };
        if (mode === "pin") payload.pin = pin; else payload.password = d.password;
        if (!payload.identifier || (!payload.pin && !payload.password)) return UI.toast("Lengkapi data login", "error");
        await UI.busy(form.querySelector("button[type=submit]"), async () => {
          try {
            const r = await API.request("POST", "/api/auth/login", payload, { noAuthRedirect: true });
            API.setToken(r.data.token);
            await App.loadMe();
            UI.toast(`Selamat datang, ${App.user.name}`, "success");
            location.hash = "";
            App.start();
          } catch (err) {
            pin = ""; dots();
            UI.toast(err.message, "error", 6000);
          }
        });
      };
    },

    async logout() {
      if (!(await UI.confirm("Keluar", "Yakin ingin keluar dari aplikasi?", { okText: "Keluar", danger: true }))) return;
      try { await API.post("/api/auth/logout"); } catch (_) { /* tetap keluar */ }
      API.setToken(null);
      App.user = null;
      location.hash = "";
      App.showLogin();
    },

    // ---------------------------------------------------------------- shell
    renderShell() {
      const u = App.user;
      const adminOnlyDashboard = u.role === "admin";  // tampilan admin: hanya dashboard
      const nav = adminOnlyDashboard ? [NAV.manager[0], NAV.manager[4]] : App.isManager() ? NAV.manager : NAV.employee;
      const side = adminOnlyDashboard
        ? [{ g: "Utama" }, SIDEBAR.find((n) => n.r === "dashboard")]
        : SIDEBAR.filter((n) => App.can(n.roles));
      document.getElementById("app").innerHTML = `
        <div class="shell">
          <aside class="sidebar">
            <div class="brand">
              <div class="logo-badge"><img src="/img/logo-ptpn.jpg" alt=""></div>
              <div class="logo-badge"><img src="/img/logo-satpam.jpg" alt=""></div>
              <div><b>Absensi Satpam</b><span>${UI.esc(App.settings.company_name || "PTPN")}</span></div>
            </div>
            <nav>${side.map((n) => n.g
              ? `<div class="group">${n.g}</div>`
              : `<a href="#/${n.r}" data-r="${n.r}">${icon(n.i)}<span>${n.t}</span></a>`).join("")}
              <a href="javascript:void 0" data-logout>${icon("logout")}<span>Keluar</span></a>
            </nav>
          </aside>
          <div class="main">
            <header class="topbar">
              <div class="logos">
                <div class="logo-badge"><img src="/img/logo-ptpn.jpg" alt=""></div>
                <div class="logo-badge"><img src="/img/logo-satpam.jpg" alt=""></div>
              </div>
              <div class="title"><b id="pageTitle">Absensi Satpam</b><span>${UI.esc(u.name)} · ${UI.ROLE[u.role]}</span></div>
              <button class="icon-btn" id="bellBtn" title="Notifikasi">${icon("bell")}<span class="dot hidden" id="bellDot"></span></button>
            </header>
            <div id="offlineBanner" class="hidden" style="padding:10px 16px 0"></div>
            <main class="content" id="view"></main>
          </div>
        </div>
        <nav class="bottomnav">${nav.map((n) => `<a href="#/${n.r}" data-r="${n.r}">${icon(n.i)}<span>${n.t}</span></a>`).join("")}</nav>`;
      UI.$("#bellBtn").onclick = () => (location.hash = "#/notifikasi");
      UI.$("[data-logout]").onclick = () => App.logout();
      App.updateBell();
      App.updateOfflineBanner();
    },

    async updateOfflineBanner() {
      const el = UI.$("#offlineBanner");
      if (!el) return;
      const n = await Offline.count().catch(() => 0);
      if (!navigator.onLine || n) {
        el.classList.remove("hidden");
        el.innerHTML = `<div class="banner offline">${icon("wifiOff")}<span>${!navigator.onLine ? "Anda sedang offline. " : ""}${n ? `${n} absen menunggu sinkronisasi.` : "Absen akan disimpan & dikirim otomatis saat online."}</span>
          ${n && navigator.onLine ? `<button class="btn sm orange" id="syncNow" style="margin-left:auto">Sinkron</button>` : ""}</div>`;
        const b = UI.$("#syncNow");
        if (b) b.onclick = () => UI.busy(b, () => Offline.sync());
      } else el.classList.add("hidden");
    },

    async route() {
      if (!App.user) return;
      const hash = location.hash.replace(/^#\/?/, "") || (App.isManager() ? "dashboard" : "beranda");
      const [name, ...rest] = hash.split("/");
      const view = Views[name];
      if (!view) { location.hash = App.isManager() ? "#/dashboard" : "#/beranda"; return; }
      App.current = name;
      Camera.stop();
      UI.$$("[data-r]").forEach((a) => a.classList.toggle("active", a.dataset.r === name ||
        (name !== "kelola" && a.dataset.r === "kelola" && Views.isManageRoute?.(name))));
      UI.$("#pageTitle").textContent = TITLES[name] || "Absensi Satpam";
      const el = UI.$("#view");
      clearInterval(App._viewTimer);
      UI.loading(el);
      window.scrollTo(0, 0);
      try {
        await view(el, rest);
      } catch (e) {
        el.innerHTML = `<div class="card">${UI.empty(e.message || "Gagal memuat data", "alert")}
          <div style="text-align:center"><button class="btn ghost" onclick="App.route()">${icon("refresh")} Coba lagi</button></div></div>`;
      }
    },

    // ---------------------------------------------------------------- notifikasi & pengingat
    updateBell() {
      const d = UI.$("#bellDot");
      if (!d) return;
      d.classList.toggle("hidden", !App.unread);
      d.textContent = App.unread > 99 ? "99+" : App.unread;
    },

    async pollNotifications(first = false) {
      if (!API.token || !navigator.onLine) return;
      try {
        const r = await API.get(`/api/notifications?since_id=${first ? 0 : App.lastNotifId}`);
        App.unread = r.unread;
        App.updateBell();
        const fresh = r.data.filter((n) => n.id > App.lastNotifId);
        if (!first) fresh.filter((n) => !n.is_read).slice(0, 3).forEach((n) => {
          UI.toast(`${n.title}: ${n.body}`, "info", 6000);
          UI.notify(n.title, n.body, "n" + n.id);
        });
        if (r.data.length) App.lastNotifId = Math.max(App.lastNotifId, ...r.data.map((n) => n.id));
      } catch (_) { /* abaikan */ }
    },

    async checkReminder() {
      const today = Offline.cached("today");
      if (!today || !today.window || today.next_action === "done") return;
      const before = (+App.settings.reminder_minutes_before || 15) * 60000;
      const now = API.serverNow().getTime();
      const start = new Date(today.window.start).getTime(), end = new Date(today.window.end).getTime();
      const key = (k) => `absensi.remind.${today.work_date}.${k}`;
      if (today.next_action === "in" && now >= start - before && now < start + 3600000 && !localStorage.getItem(key("in"))) {
        localStorage.setItem(key("in"), "1");
        UI.notify("Pengingat Absen Masuk", `Shift ${today.shift?.name || ""} dimulai pukul ${UI.time(today.window.start)}. Jangan lupa absen masuk.`, "remind-in");
        UI.toast(`Pengingat: shift dimulai pukul ${UI.time(today.window.start)}`, "info", 7000);
      }
      if (today.next_action === "out" && now >= end && now < end + 3 * 3600000 && !localStorage.getItem(key("out"))) {
        localStorage.setItem(key("out"), "1");
        UI.notify("Pengingat Absen Pulang", "Shift Anda telah selesai. Jangan lupa absen pulang.", "remind-out");
      }
    },
  };

  window.App = App;
  document.addEventListener("DOMContentLoaded", () => App.boot());
})();
