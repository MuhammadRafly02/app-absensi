/* Tampilan untuk pegawai (satpam) — juga dipakai atasan/admin untuk absen pribadi */
(function () {
  const V = (window.Views = window.Views || {});
  const esc = UI.esc;
  let installPrompt = null;
  window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); installPrompt = e; });

  // ================================================================== BERANDA
  V.beranda = async (el) => {
    let today;
    try {
      const r = await API.get("/api/attendance/today");
      today = r.data;
      API.syncTime(today.server_time);
      Offline.cache("today", today);
    } catch (e) {
      today = Offline.cached("today");
      if (!today) throw e;
    }
    const ann = await API.get("/api/announcements").then((r) => r.data).catch(() => []);
    const u = App.user;
    const att = today.attendance || {};
    const sh = today.shift;
    const hour = +UI.parts(API.serverNow()).hour;
    const greet = hour < 11 ? "Selamat pagi" : hour < 15 ? "Selamat siang" : hour < 18 ? "Selamat sore" : "Selamat malam";
    const pending = await Offline.list().catch(() => []);
    const pendingMine = pending.filter((p) => p.user === u.id);
    let next = today.next_action;
    if (pendingMine.length) next = pendingMine[pendingMine.length - 1].payload.type === "in" ? "out" : "done";

    const btn = {
      in: `<button class="clock-btn" id="clockBtn" data-kind="in">${icon("login")} ABSEN MASUK</button>`,
      out: `<button class="clock-btn out" id="clockBtn" data-kind="out">${icon("logout")} ABSEN PULANG</button>`,
      done: `<button class="clock-btn done" disabled>${icon("checkCircle")} Absensi hari ini selesai</button>`,
    }[next];

    el.innerHTML = `
      <div class="grid" style="grid-template-columns:minmax(0,1fr)">
        <section class="hero">
          <div class="greet">${greet},</div>
          <div class="name">${esc(u.name)}</div>
          <div class="clock" id="liveClock">--:--:--<small>${UI.TZ_LABEL}</small></div>
          <div class="date" id="liveDate"></div>
          <div class="shift-pill">${sh ? `<i style="background:${esc(sh.color)}"></i>${esc(sh.name)} · ${esc(sh.start_time)}–${esc(sh.end_time)}` : `<i style="background:#7a8699"></i>Tidak ada shift (libur)`}</div>
          <div class="times">
            <div><span>Masuk</span><b>${UI.time(att.clock_in)}</b>${att.late_minutes ? `<small style="color:var(--orange)">Telat ${att.late_minutes} mnt</small>` : ""}</div>
            <div><span>Pulang</span><b>${UI.time(att.clock_out)}</b>${att.work_minutes ? `<small style="color:#9fe0b0">${UI.mins(att.work_minutes)}</small>` : ""}</div>
          </div>
        </section>
        ${today.leave ? `<div class="banner info">${icon("calendar")}Hari ini Anda sedang ${esc(today.leave.type)} (disetujui).</div>` : ""}
        ${today.holiday ? `<div class="banner warn">${icon("sun")}Hari libur: ${esc(today.holiday)}</div>` : ""}
        ${pendingMine.length ? `<div class="banner offline">${icon("wifiOff")}${pendingMine.length} absen tersimpan offline, menunggu sinkronisasi.</div>` : ""}
        <div class="card">
          ${btn}
          <div class="loc-status wait" id="locStatus">${icon("pin")}<span>Memeriksa lokasi Anda…</span></div>
        </div>
        <div class="card">
          <div class="quick">
            <a href="#/riwayat" class="c-blue"><span class="qi">${icon("history")}</span>Riwayat</a>
            <a href="#/pengajuan/leave/new" class="c-green"><span class="qi">${icon("calendar")}</span>Cuti / Izin</a>
            <a href="#/pengajuan/overtime/new" class="c-orange"><span class="qi">${icon("timer")}</span>Lembur</a>
            <a href="#/pengajuan/correction/new" class="c-gold"><span class="qi">${icon("edit")}</span>Koreksi</a>
          </div>
        </div>
        <div class="grid grid-2">
          <div class="stat c-green"><div class="ico">${icon("calendar")}</div><div class="label">Sisa Cuti</div>
            <div class="value">${today.leave_balance ? today.leave_balance.remaining : "-"}</div><div class="sub">dari ${today.leave_balance ? today.leave_balance.quota : "-"} hari / tahun</div></div>
          <div class="stat c-blue"><div class="ico">${icon("shieldCheck")}</div><div class="label">Status Hari Ini</div>
            <div class="value" style="font-size:20px;margin-top:6px">${att.clock_in ? UI.chip(att.status) : today.leave ? UI.chip(today.leave.type) : sh ? UI.chip("belum_absen") : UI.chip("libur")}</div>
            <div class="sub">${UI.dateShort(today.work_date)}</div></div>
        </div>
        <div class="section-title"><h3>Pengumuman</h3></div>
        <div class="card">${ann.length ? `<div class="list">${ann.slice(0, 5).map((a) => `
          <div class="list-item"><div class="avatar" style="background:var(--gold);color:var(--navy-900)">${icon("megaphone").replace("<svg", '<svg style="width:20px"')}</div>
          <div class="meta"><b>${esc(a.title)}</b><small style="white-space:normal">${esc(a.body)}</small><small>${esc(a.author || "")} · ${UI.ago(a.created_at)}</small></div></div>`).join("")}</div>`
          : UI.empty("Belum ada pengumuman", "megaphone")}</div>
      </div>`;

    const tick = () => {
      const n = API.serverNow();
      const c = UI.$("#liveClock");
      if (!c) return;
      c.innerHTML = `${UI.time(n.toISOString(), true)}<small>${UI.TZ_LABEL}</small>`;
      UI.$("#liveDate").textContent = UI.dateLong(n);
    };
    tick();
    App._viewTimer = setInterval(tick, 1000);

    const b = UI.$("#clockBtn");
    if (b) b.onclick = () => ClockFlow.start(b.dataset.kind, today);

    Geo.sample(1, 10000).then((pos) => {
      const ls = UI.$("#locStatus");
      if (!ls) return;
      const n = Geo.nearest(pos, today.locations);
      if (!n) { ls.innerHTML = `${icon("pin")}<span>Belum ada lokasi kantor terdaftar</span>`; return; }
      const inside = n.distance - Math.min(pos.accuracy || 0, 30) <= n.loc.radius_m;
      ls.className = `loc-status ${inside ? "in" : "out"}`;
      ls.innerHTML = `${icon("pin")}<span><b>${inside ? "Di dalam area" : "Di luar area"}</b> ${esc(n.loc.name)} · ${Math.round(n.distance)} m (radius ${n.loc.radius_m} m, akurasi ±${Math.round(pos.accuracy)} m)</span>`;
    }).catch((e) => {
      const ls = UI.$("#locStatus");
      if (ls) { ls.className = "loc-status out"; ls.innerHTML = `${icon("alert")}<span>${esc(e.message)}</span>`; }
    });
  };

  // ================================================================== ALUR ABSEN
  const ClockFlow = {
    async start(kind, today) {
      const s = App.settings;
      const steps = ["gps"];
      if (s.require_qr === "1") steps.push("checkpoint");
      if (s.require_biometric === "1") steps.push("bio");
      if (s.require_selfie === "1" || s.require_face_match === "1") steps.push("selfie");
      steps.push("submit");
      const state = { kind, method: "gps", gps: null, code: null, photo: null, frames: [], biometric_token: null };
      const m = UI.modal(kind === "in" ? "Absen Masuk" : "Absen Pulang", `<div class="steps">${steps.map(() => "<i></i>").join("")}</div><div data-step></div>`);
      m.el.addEventListener("closed", () => { Camera.stop(); state.abort?.abort(); });
      const box = m.el.querySelector("[data-step]");
      const mark = (i) => UI.$$(".steps i", m.el).forEach((x, j) => { x.className = j < i ? "on" : j === i ? "cur" : ""; });

      for (let i = 0; i < steps.length; i++) {
        if (!document.body.contains(m.el)) return;
        mark(i);
        try {
          const ok = await ClockFlow[steps[i]](box, state, today, m);
          if (ok === false) return;
        } catch (e) {
          if (!document.body.contains(m.el)) return;
          box.innerHTML = `<div class="check-list"><div class="bad">${icon("xCircle")}<span>${esc(e.message)}</span></div></div>
            <div class="row" style="margin-top:14px"><button class="btn ghost block" data-close>Tutup</button>
            <button class="btn block" data-retry>${icon("refresh")} Coba lagi</button></div>`;
          await new Promise((r) => (box.querySelector("[data-retry]").onclick = r));
          // penolakan terkait foto/wajah: ulangi dari langkah selfie, bukan kirim ulang foto yang sama
          const selfieAt = steps.indexOf("selfie");
          const retakeCodes = e.code === "no_face" || e.code === "selfie_required" ||
            (String(e.code || "").startsWith("face_") && !["face_not_enrolled", "face_unavailable"].includes(e.code));
          i = (retakeCodes && selfieAt >= 0 ? selfieAt : i) - 1;
        }
      }
    },

    gps(box, state, today) {
      return new Promise((resolve, reject) => {
        box.innerHTML = `<div style="text-align:center;padding:24px 0"><div class="spinner dark" style="margin:0 auto 12px;width:36px;height:36px"></div>
          <b>Memverifikasi lokasi GPS…</b><p class="muted" style="margin:6px 0 0">Mengambil beberapa titik lokasi untuk memastikan akurasi</p></div>`;
        Geo.sample(3, 15000).then((pos) => {
          state.gps = pos;
          const n = Geo.nearest(pos, today.locations);
          const geofence = App.settings.require_geofence === "1";
          const inside = n ? n.distance - Math.min(pos.accuracy || 0, 30) <= n.loc.radius_m : false;
          const uniq = new Set(pos.samples.map((s) => s.join(","))).size;
          box.innerHTML = `<div class="check-list">
              <div class="ok">${icon("checkCircle")}<span>Lokasi didapat (akurasi ±${Math.round(pos.accuracy)} m)</span></div>
              <div class="${inside ? "ok" : geofence ? "bad" : ""}">${icon(inside ? "checkCircle" : "alert")}<span>${n ? `${esc(n.loc.name)} — ${Math.round(n.distance)} m (radius ${n.loc.radius_m} m)` : "Tidak ada lokasi kantor"}</span></div>
              <div class="${pos.samples.length >= 3 && uniq === 1 ? "bad" : "ok"}">${icon(pos.samples.length >= 3 && uniq === 1 ? "alert" : "shieldCheck")}<span>${pos.samples.length >= 3 && uniq === 1 ? "Koordinat statis — kemungkinan fake GPS" : "Pemeriksaan keaslian lokasi"}</span></div>
            </div>
            ${!inside && geofence ? `<p class="muted" style="font-size:13px">Anda harus berada di dalam radius lokasi kantor/pos jaga untuk absen.</p>` : ""}
            <div class="row" style="margin-top:14px">
              <button class="btn ghost block" data-again>${icon("refresh")} Ulangi</button>
              <button class="btn block" data-next ${!inside && geofence ? "disabled" : ""}>Lanjut</button></div>`;
          box.querySelector("[data-again]").onclick = () => ClockFlow.gps(box, state, today).then(resolve, reject);
          box.querySelector("[data-next]").onclick = () => resolve(true);
        }).catch(reject);
      });
    },

    checkpoint(box, state) {
      return new Promise((resolve, reject) => {
        const render = (mode) => {
          Camera.stop();
          state.abort?.abort();
          state.abort = new AbortController();
          box.innerHTML = `<div class="tabs" style="margin-bottom:12px"><button data-m="qr" class="${mode === "qr" ? "active" : ""}">${"Scan QR"}</button>
            <button data-m="nfc" class="${mode === "nfc" ? "active" : ""}">Tap NFC</button></div>
            ${mode === "qr" ? `<div class="cam"><video playsinline muted></video><div class="qrframe"></div><div class="scanline"></div>
              <div class="hint">Arahkan kamera ke QR Code di pos jaga</div></div>`
              : `<div style="text-align:center;padding:30px 0">${icon("nfc").replace("<svg", '<svg style="width:72px;height:72px;color:var(--blue)"')}
                <h3 style="margin-top:12px">Tempelkan HP ke tag NFC</h3><p class="muted">Tag NFC terpasang di pos jaga</p></div>`}`;
          UI.$$("[data-m]", box).forEach((b) => (b.onclick = () => render(b.dataset.m)));
          const p = mode === "qr" ? QR.scan(box.querySelector("video"), { signal: state.abort.signal }) : NFC.read({ signal: state.abort.signal });
          p.then((code) => {
            Camera.stop();
            state.code = code.trim();
            state.method = mode;
            if (navigator.vibrate) navigator.vibrate(80);
            UI.toast(`${mode.toUpperCase()} terbaca`, "success");
            resolve(true);
          }).catch((e) => { if (e.message !== "Pemindaian dibatalkan" && e.name !== "AbortError") reject(e); });
        };
        render("qr");
      });
    },

    async bio(box, state) {
      return new Promise((resolve, reject) => {
        box.innerHTML = `<div style="text-align:center;padding:24px 0">${icon("finger").replace("<svg", '<svg style="width:80px;height:80px;color:var(--green)"')}
          <h3 style="margin-top:12px">Verifikasi Sidik Jari / Wajah</h3><p class="muted">Gunakan sensor biometrik HP Anda</p>
          <button class="btn block" data-go style="margin-top:12px">${icon("finger")} Verifikasi Sekarang</button></div>`;
        box.querySelector("[data-go]").onclick = async (ev) => {
          await UI.busy(ev.currentTarget, async () => {
            try {
              if (!App.user.has_biometric) {
                await Bio.register();
                App.user.has_biometric = true;
                UI.toast("Biometrik perangkat terdaftar", "success");
              }
              state.biometric_token = await Bio.verify();
              resolve(true);
            } catch (e) {
              reject(new Error(e.name === "NotAllowedError" ? "Verifikasi biometrik dibatalkan" : e.message));
            }
          });
        };
      });
    },

    async selfie(box, state) {
      const preview = (photo, frames) => new Promise((resolve) => {
        state.photo = photo;
        state.frames = frames;
        box.innerHTML = `<div class="cam"><img src="${photo}" alt="selfie"></div>
          <div class="row" style="margin-top:14px"><button class="btn ghost block" data-redo>${icon("refresh")} Ulangi</button>
          <button class="btn block" data-use>${icon("check")} Gunakan Foto</button></div>`;
        box.querySelector("[data-redo]").onclick = () => ClockFlow.selfie(box, state).then(resolve);
        box.querySelector("[data-use]").onclick = () => resolve(true);
      });

      // Cadangan: kamera bawaan HP lewat input file (tetap jalan walau halaman HTTP / izin kamera browser ditolak)
      const nativeCapture = () => new Promise((resolve) => {
        const inp = document.createElement("input");
        inp.type = "file"; inp.accept = "image/*"; inp.setAttribute("capture", "user");
        inp.onchange = async () => {
          if (!inp.files[0]) return resolve(ClockFlow.selfie(box, state));
          const photo = await UI.readFile(inp.files[0], 800);
          resolve(preview(photo, []));
        };
        inp.click();
      });

      // Mode verifikasi wajah: hanya kamera langsung (foto dari berkas/galeri bisa berupa foto orang lain)
      const strict = App.settings.require_face_match === "1";
      return new Promise((resolve) => {
        // Cara utama: kamera langsung terbuka di dalam aplikasi. Jika izin kamera ditolak / tidak tersedia,
        // tampil pilihan cadangan: kamera bawaan HP lewat input file (tidak tersedia pada mode verifikasi wajah).
        const intro = (err) => {
          box.innerHTML = `<div style="text-align:center;padding:18px 0">
            ${icon("camera").replace("<svg", '<svg style="width:72px;height:72px;color:var(--blue)"')}
            <h3 style="margin-top:10px">Foto Selfie</h3>
            <p class="muted" style="margin:6px 0 14px">${strict ? "Kamera harus aktif untuk verifikasi wajah." : "Kamera tidak bisa dibuka langsung. Anda dapat memakai kamera bawaan HP atau memilih foto wajah, lalu pilih <b>Gunakan Foto</b>."}</p>
            ${err ? `<div class="check-list" style="text-align:left;margin-bottom:12px"><div class="bad">${icon("xCircle")}<span>${esc(err)}</span></div></div>` : ""}
            <button class="btn block" data-on style="padding:15px">${icon("camera")} Coba Buka Kamera Lagi</button>
            ${strict ? "" : `<button class="btn block ghost" data-native style="margin-top:10px">${icon("phone")} Ambil / Pilih Foto dari Perangkat</button>`}</div>`;
          const nb = box.querySelector("[data-native]");
          if (nb) nb.onclick = () => nativeCapture().then(resolve);
          box.querySelector("[data-on]").onclick = start;
        };

        const start = async () => {
          box.innerHTML = `<div class="cam"><video playsinline muted class="mirror"></video><div class="oval"></div><div class="hint" data-hint>Menyalakan kamera…</div></div>
            <button class="btn block" data-snap style="margin-top:14px;padding:15px" disabled>${icon("camera")} Ambil Selfie</button>
            ${strict ? "" : `<button class="btn block ghost" data-native style="margin-top:10px">${icon("phone")} Pakai Kamera Bawaan HP</button>`}`;
          const nb = box.querySelector("[data-native]");
          if (nb) nb.onclick = () => { Camera.stop(); nativeCapture().then(resolve); };
          const video = box.querySelector("video");
          try {
            await Camera.open(video, "user");
          } catch (e) {
            return intro(e.message);
          }
          const snap = box.querySelector("[data-snap]");
          snap.disabled = false;
          box.querySelector("[data-hint]").textContent = "Posisikan wajah di dalam bingkai";
          snap.onclick = async () => {
            snap.disabled = true;
            box.querySelector(".oval").classList.add("ok");
            const shot = await Camera.liveSelfie(video, (h) => (box.querySelector("[data-hint]").textContent = h));
            Camera.stop();
            resolve(preview(shot.photo, shot.frames));
          };
        };

        start();
      });
    },

    async submit(box, state, today, m) {
      const payload = { type: state.kind, method: state.method, code: state.code, gps: state.gps, photo: state.photo,
        frames: state.frames, biometric_token: state.biometric_token };
      box.innerHTML = `<div style="text-align:center;padding:30px 0"><div class="spinner dark" style="margin:0 auto 12px;width:40px;height:40px"></div><b>Mengirim data absen…</b></div>`;
      let result, offline = false;
      try {
        if (!navigator.onLine) throw new API.ApiError("offline", 0, "offline");
        result = (await API.post("/api/attendance/clock", payload)).data;
      } catch (e) {
        if (e.code !== "offline") throw e;
        await Offline.enqueue(payload);
        offline = true;
      }
      const t = offline ? API.serverNow().toISOString() : (state.kind === "in" ? result.attendance.clock_in : result.attendance.clock_out);
      box.innerHTML = `<div style="text-align:center;padding:10px 0 4px">
          <div style="width:84px;height:84px;border-radius:50%;margin:0 auto;display:grid;place-items:center;background:${offline ? "var(--orange-50)" : "var(--green-50)"};color:${offline ? "var(--orange-600)" : "var(--green-600)"}">
          ${icon(offline ? "wifiOff" : "checkCircle").replace("<svg", '<svg style="width:48px;height:48px"')}</div>
          <h2 style="margin-top:14px">${offline ? "Tersimpan Offline" : state.kind === "in" ? "Absen Masuk Berhasil" : "Absen Pulang Berhasil"}</h2>
          <div style="font-size:40px;font-weight:800;color:var(--navy-800);font-variant-numeric:tabular-nums">${UI.time(t, true)} <small style="font-size:14px;color:var(--gold-600)">${UI.TZ_LABEL}</small></div>
          <p class="muted">${offline ? "Data absen akan dikirim otomatis saat internet tersedia. Waktu dicatat sesuai waktu server." : esc(result.message)}</p>
          ${!offline && result.flags.length ? `<div class="banner warn" style="text-align:left">${icon("alert")}<span>Catatan verifikasi: ${esc(result.flags.join(", "))}</span></div>` : ""}
          <button class="btn block" data-close style="margin-top:14px">Selesai</button></div>`;
      m.el.addEventListener("closed", () => App.route());
      if (navigator.vibrate) navigator.vibrate([60, 40, 60]);
      return true;
    },
  };
  window.ClockFlow = ClockFlow;

  // ================================================================== RIWAYAT
  V.riwayat = async (el, params) => {
    const month = params[0] || UI.ym();
    const uid = params[1];
    const r = await API.get(`/api/attendance/history?month=${month}${uid ? `&user_id=${uid}` : ""}`);
    const { days, summary: s } = r.data;
    const today = UI.ymd();
    const shown = days.filter((d) => d.status !== "tidak_terdaftar" && !(d.status === "terjadwal")).reverse();
    el.innerHTML = `
      <div class="page-head"><div><h2>Riwayat Kehadiran</h2><p>Rekap harian & bulanan</p></div>
        <div class="row"><input type="month" id="mPick" value="${month}" style="width:auto">
        <button class="btn sm outline" data-x="pdf">${icon("download")} PDF</button><button class="btn sm outline" data-x="xlsx">${icon("download")} Excel</button></div></div>
      <div class="grid grid-4">
        <div class="stat c-green"><div class="ico">${icon("checkCircle")}</div><div class="label">Hadir</div><div class="value">${s.hadir_total}</div><div class="sub">dari ${s.scheduled_days} hari terjadwal</div></div>
        <div class="stat c-orange"><div class="ico">${icon("clock")}</div><div class="label">Terlambat</div><div class="value">${s.terlambat}</div><div class="sub">total ${s.late_minutes} menit</div></div>
        <div class="stat c-blue"><div class="ico">${icon("calendar")}</div><div class="label">Cuti/Izin/Sakit</div><div class="value">${s.cuti + s.izin + s.sakit}</div><div class="sub">C ${s.cuti} · I ${s.izin} · S ${s.sakit}</div></div>
        <div class="stat c-red"><div class="ico">${icon("xCircle")}</div><div class="label">Tanpa Ket.</div><div class="value">${s.alpha}</div><div class="sub">hari</div></div>
      </div>
      <div class="grid grid-2" style="margin-top:14px">
        <div class="stat c-gold"><div class="ico">${icon("briefcase")}</div><div class="label">Total Jam Kerja</div><div class="value" style="font-size:22px">${UI.mins(s.work_minutes)}</div></div>
        <div class="stat c-blue"><div class="ico">${icon("timer")}</div><div class="label">Lembur Disetujui</div><div class="value" style="font-size:22px">${UI.mins(s.approved_overtime_minutes)}</div><div class="sub">terdeteksi ${UI.mins(s.overtime_minutes)}</div></div>
      </div>
      <div class="section-title"><h3>${UI.monthLabel(month)}</h3></div>
      <div class="card"><div class="list">${shown.length ? shown.map((d) => {
        const a = d.attendance || {};
        const wd = UI.HARI[d.weekday === 6 ? 0 : d.weekday + 1];
        return `<div class="list-item" data-d="${d.date}" style="cursor:pointer">
          <div class="date-box ${d.date === today ? "today" : ""}"><b>${+d.date.slice(8)}</b><span>${wd.slice(0, 3)}</span></div>
          <div class="meta"><b>${a.clock_in ? `${UI.time(a.clock_in)} – ${UI.time(a.clock_out)}` : esc(d.holiday || (d.shift ? d.shift.name : "Libur"))}</b>
            <small>${d.shift ? esc(d.shift.name) : "Tidak ada shift"}${a.work_minutes ? ` · ${UI.mins(a.work_minutes)}` : ""}${a.late_minutes ? ` · telat ${a.late_minutes} mnt` : ""}${a.overtime_minutes ? ` · lembur ${UI.mins(a.overtime_minutes)}` : ""}</small></div>
          ${UI.chip(d.status, d.status_label)}</div>`;
      }).join("") : UI.empty("Belum ada data bulan ini", "calendar")}</div></div>`;
    UI.$("#mPick").onchange = (e) => (location.hash = `#/riwayat/${e.target.value}${uid ? "/" + uid : ""}`);
    UI.$$("[data-x]", el).forEach((b) => (b.onclick = () => UI.download(`/api/reports/attendance.${b.dataset.x}?month=${month}${uid ? `&user_id=${uid}` : ""}`)));
    UI.$$("[data-d]", el).forEach((row) => (row.onclick = () => {
      const d = days.find((x) => x.date === row.dataset.d);
      showDayDetail(d);
    }));
  };

  function showDayDetail(d) {
    const a = d.attendance || {};
    UI.modal(UI.dateLong(d.date), `
      <div style="margin-bottom:12px">${UI.chip(d.status, d.status_label)}</div>
      <dl class="kv">
        <dt>Shift</dt><dd>${d.shift ? `${esc(d.shift.name)} (${d.shift.start_time}–${d.shift.end_time})` : "Libur"}</dd>
        <dt>Masuk</dt><dd>${UI.time(a.clock_in, true)} ${a.in_method ? `<small class="muted">(${esc(a.in_method)})</small>` : ""}</dd>
        <dt>Pulang</dt><dd>${UI.time(a.clock_out, true)} ${a.out_method ? `<small class="muted">(${esc(a.out_method)})</small>` : ""}</dd>
        <dt>Keterlambatan</dt><dd>${a.late_minutes || 0} menit</dd>
        <dt>Pulang cepat</dt><dd>${a.early_leave_minutes || 0} menit</dd>
        <dt>Jam kerja</dt><dd>${UI.mins(a.work_minutes)}</dd>
        <dt>Lembur terdeteksi</dt><dd>${UI.mins(a.overtime_minutes)}</dd>
        <dt>Jarak dari lokasi</dt><dd>${a.in_distance != null ? Math.round(a.in_distance) + " m" : "-"}</dd>
      </dl>
      ${a.note ? `<div class="banner info" style="margin-top:12px">${icon("edit")}${esc(a.note)}</div>` : ""}
      ${(a.flags || []).length ? `<div class="banner warn" style="margin-top:12px">${icon("alert")}${esc(a.flags.join(", "))}</div>` : ""}
      <div class="row" style="margin-top:14px">${[a.in_photo, a.out_photo].filter(Boolean).map((p) => `<img src="${API.upload(p)}" style="width:50%;border-radius:12px" alt="selfie">`).join("")}</div>
      ${!a.clock_in || !a.clock_out ? `<a class="btn outline block" style="margin-top:14px" href="#/pengajuan/correction/new/${d.date}" data-close>${icon("edit")} Ajukan Koreksi Absen</a>` : ""}`);
  }
  window.showDayDetail = showDayDetail;

  // ================================================================== PENGAJUAN
  const KINDS = { leave: "Cuti / Izin / Sakit", overtime: "Lembur", correction: "Koreksi Absen" };

  V.pengajuan = async (el, params) => {
    const kind = KINDS[params[0]] ? params[0] : "leave";
    const r = await API.get(`/api/requests/${kind}?scope=mine`);
    const bal = r.leave_balance;
    el.innerHTML = `
      <div class="page-head"><div><h2>Pengajuan</h2><p>Ajukan cuti, izin, sakit, lembur, atau koreksi absen</p></div>
        <button class="btn" id="newReq">${icon("plus")} Ajukan ${KINDS[kind]}</button></div>
      <div class="tabs" style="margin-bottom:14px">${Object.entries(KINDS).map(([k, t]) => `<button class="${k === kind ? "active" : ""}" data-k="${k}">${t}</button>`).join("")}</div>
      ${kind === "leave" && bal ? `<div class="grid grid-3" style="margin-bottom:14px">
        <div class="stat c-green"><div class="label">Sisa Cuti ${bal.year}</div><div class="value">${bal.remaining}</div><div class="sub">hari</div></div>
        <div class="stat c-blue"><div class="label">Terpakai</div><div class="value">${bal.used}</div><div class="sub">hari</div></div>
        <div class="stat c-orange"><div class="label">Menunggu</div><div class="value">${bal.pending}</div><div class="sub">hari</div></div></div>` : ""}
      <div class="card"><div class="list">${r.data.length ? r.data.map((x) => requestItem(kind, x, true)).join("") : UI.empty("Belum ada pengajuan", "file")}</div></div>`;
    UI.$$("[data-k]", el).forEach((b) => (b.onclick = () => (location.hash = `#/pengajuan/${b.dataset.k}`)));
    UI.$("#newReq").onclick = () => requestForm(kind);
    UI.$$("[data-cancel]", el).forEach((b) => (b.onclick = async () => {
      if (!(await UI.confirm("Batalkan pengajuan", "Pengajuan ini akan dibatalkan.", { danger: true }))) return;
      await API.post(`/api/requests/${kind}/${b.dataset.cancel}/cancel`);
      UI.toast("Pengajuan dibatalkan", "success");
      App.route();
    }));
    UI.$$("[data-att]", el).forEach((b) => (b.onclick = () => UI.zoom(API.upload(b.dataset.att), "Lampiran")));
    if (params[1] === "new") requestForm(kind, params[2]);
  };

  function requestItem(kind, x, mine) {
    let title, sub;
    if (kind === "leave") {
      title = `${x.type[0].toUpperCase() + x.type.slice(1)} · ${x.days} hari`;
      sub = `${UI.dateShort(x.start_date)} – ${UI.dateShort(x.end_date)}`;
    } else if (kind === "overtime") {
      title = `Lembur ${UI.mins(x.minutes)}${x.auto_generated ? " (otomatis)" : ""}`;
      sub = `${UI.dateShort(x.work_date)} · ${x.start_time}–${x.end_time}`;
    } else {
      title = `Koreksi ${UI.dateShort(x.work_date)}`;
      sub = `Masuk ${x.clock_in || "-"} · Pulang ${x.clock_out || "-"}`;
    }
    const icn = { leave: "calendar", overtime: "timer", correction: "edit" }[kind];
    return `<div class="list-item" style="align-items:flex-start">
      <div class="avatar" style="background:var(--green-50);color:var(--green-600)">${icon(icn).replace("<svg", '<svg style="width:20px"')}</div>
      <div class="meta">${mine ? "" : `<small style="color:var(--navy-700);font-weight:700">${esc(x.employee_name)} · ${esc(x.employee_nip)}</small>`}
        <b>${esc(title)}</b><small>${esc(sub)}</small>
        <small style="white-space:normal;margin-top:4px">“${esc(x.reason)}”</small>
        ${x.approver_name ? `<small>Oleh ${esc(x.approver_name)}${x.approver_note ? `: ${esc(x.approver_note)}` : ""}</small>` : ""}
        <div class="row wrap" style="margin-top:8px">
          ${x.attachment_path ? `<button class="btn sm ghost" data-att="${esc(x.attachment_path)}">${icon("file")} Lampiran</button>` : ""}
          ${mine && x.status === "pending" ? `<button class="btn sm ghost" data-cancel="${x.id}">Batalkan</button>` : ""}
          ${!mine && x.status === "pending" ? `<button class="btn sm" data-approve="${x.id}">${icon("check")} Setujui</button>
            <button class="btn sm red" data-reject="${x.id}">${icon("x")} Tolak</button>` : ""}
        </div></div>
      <div style="text-align:right">${UI.chip(x.status)}<br><small>${UI.ago(x.created_at)}</small></div></div>`;
  }
  window.requestItem = requestItem;

  function requestForm(kind, presetDate) {
    const today = UI.ymd();
    const forms = {
      leave: `<label class="field"><span>Jenis</span><select name="type"><option value="cuti">Cuti Tahunan</option><option value="izin">Izin</option><option value="sakit">Sakit</option></select></label>
        <div class="grid grid-2"><label class="field"><span>Mulai</span><input type="date" name="start_date" required value="${today}"></label>
        <label class="field"><span>Selesai</span><input type="date" name="end_date" required value="${today}"></label></div>
        <label class="field"><span>Alasan</span><textarea name="reason" required placeholder="Tuliskan alasan pengajuan"></textarea></label>
        <label class="field"><span>Lampiran (surat dokter / dokumen pendukung)</span><input type="file" name="file" accept="image/*,application/pdf" capture="environment"></label>`,
      overtime: `<label class="field"><span>Tanggal</span><input type="date" name="work_date" required value="${today}"></label>
        <div class="grid grid-2"><label class="field"><span>Jam mulai</span><input type="time" name="start_time" required></label>
        <label class="field"><span>Jam selesai</span><input type="time" name="end_time" required></label></div>
        <label class="field"><span>Uraian pekerjaan lembur</span><textarea name="reason" required></textarea></label>`,
      correction: `<label class="field"><span>Tanggal absen</span><input type="date" name="work_date" required max="${today}" value="${presetDate || today}"></label>
        <div class="grid grid-2"><label class="field"><span>Jam masuk sebenarnya</span><input type="time" name="clock_in"></label>
        <label class="field"><span>Jam pulang sebenarnya</span><input type="time" name="clock_out"></label></div>
        <label class="field"><span>Alasan (mis. lupa absen, HP mati)</span><textarea name="reason" required></textarea></label>`,
    };
    const m = UI.modal(`Ajukan ${KINDS[kind]}`, `<form>${forms[kind]}<button class="btn block" type="submit">${icon("check")} Kirim Pengajuan</button></form>`);
    const form = m.el.querySelector("form");
    form.onsubmit = async (e) => {
      e.preventDefault();
      const d = UI.formData(form);
      await UI.busy(form.querySelector("[type=submit]"), async () => {
        try {
          const f = form.querySelector("[name=file]");
          if (f && f.files[0]) d.attachment = await UI.readFile(f.files[0]);
          delete d.file;
          await API.post(`/api/requests/${kind}`, d);
          m.close();
          UI.toast("Pengajuan terkirim, menunggu persetujuan atasan", "success");
          location.hash = `#/pengajuan/${kind}`;
          App.route();
        } catch (err) { UI.toast(err.message, "error", 6000); }
      });
    };
  }

  // ================================================================== NOTIFIKASI
  V.notifikasi = async (el) => {
    const r = await API.get("/api/notifications");
    const ic = { attendance: "clock", approval: "checkCircle", request: "file", late: "alert", security: "shield", announcement: "megaphone", schedule: "calendar" };
    el.innerHTML = `<div class="page-head"><div><h2>Notifikasi</h2><p>${r.unread} belum dibaca</p></div>
      <div class="row">${"Notification" in window && Notification.permission !== "granted" ? `<button class="btn sm outline" id="perm">${icon("bell")} Aktifkan Notifikasi</button>` : ""}
      <button class="btn sm ghost" id="readAll">${icon("check")} Tandai semua dibaca</button></div></div>
      <div class="card"><div class="list">${r.data.length ? r.data.map((n) => `
        <div class="list-item" style="${n.is_read ? "" : "background:var(--green-50);margin:0 -16px;padding:12px 18px"}">
          <div class="avatar" style="background:var(--navy-700)">${icon(ic[n.type] || "bell").replace("<svg", '<svg style="width:20px"')}</div>
          <div class="meta"><b>${esc(n.title)}</b><small style="white-space:normal">${esc(n.body)}</small><small>${UI.ago(n.created_at)}</small></div></div>`).join("")
        : UI.empty("Tidak ada notifikasi", "bell")}</div></div>`;
    UI.$("#readAll").onclick = async () => { await API.post("/api/notifications/read"); App.unread = 0; App.updateBell(); App.route(); };
    const p = UI.$("#perm");
    if (p) p.onclick = async () => { await Notification.requestPermission(); App.route(); };
    if (r.unread) setTimeout(async () => { await API.post("/api/notifications/read"); App.unread = 0; App.updateBell(); }, 2500);
  };

  // ================================================================== PROFIL
  V.profil = async (el) => {
    await App.loadMe().catch(() => {});
    const u = App.user;
    const bioOk = await Bio.available();
    const shifts = await API.get("/api/shifts").then((r) => r.data).catch(() => []);
    const sh = shifts.find((s) => s.id === u.default_shift_id);
    const adm = u.role === "admin";
    const face = await API.get("/api/me/face").then((r) => r.data).catch(() => null);
    const faceCard = !face || adm ? "" : `
      <div class="card"><div class="card-head"><h3>Verifikasi Wajah</h3>${face.required ? `<span class="chip green">Wajib saat absen</span>` : `<span class="chip gray">Belum diwajibkan</span>`}</div>
        ${face.enrolled ? `<div class="row" style="gap:14px;align-items:center">
            <div class="avatar" style="width:72px;height:72px">${face.photo ? `<img src="${API.upload(face.photo)}" alt="">` : UI.initials(u.name)}</div>
            <div><b>Wajah terdaftar</b><br><small>${face.samples} sampel · dipakai untuk verifikasi saat absen</small></div></div>
          <small style="display:block;margin-top:10px">Untuk mendaftar ulang, hubungi admin.</small>`
        : `<p style="margin-top:0">Daftarkan wajah Anda (${face.min_samples}–${face.max_samples} foto dari kamera) agar absen dapat diverifikasi. Foto referensi dapat dilihat admin; yang dipakai mencocokkan adalah vektor terenkripsi.</p>
          <button class="btn block" id="faceEnroll" ${face.engine_ready ? "" : "disabled"}>${icon("camera")} Daftarkan Wajah</button>
          ${face.engine_ready ? "" : `<small>Model pengenalan wajah belum terpasang di server.</small>`}`}</div>`;
    const supers = adm ? (await API.get("/api/admin/users").then((r) => r.data).catch(() => [])).filter((x) => ["atasan", "admin"].includes(x.role) && x.active && x.id !== u.id) : [];
    const opt = (list, val, label, none) => `<option value="">${none}</option>` + list.map((x) => `<option value="${x.id}" ${x.id === val ? "selected" : ""}>${esc(label(x))}</option>`).join("");
    const dataCards = adm ? `
      <div class="card" style="grid-column:1/-1"><div class="card-head"><h3>Data Pegawai</h3><small>NIP ${esc(u.nip)}</small></div>
        <form id="admForm">
          <div class="row" style="gap:14px;align-items:center;margin-bottom:14px">
            <div class="avatar" id="phAv" style="width:76px;height:76px;font-size:24px">${u.face_ref_path ? `<img src="${API.upload(u.face_ref_path)}" alt="">` : UI.initials(u.name)}</div>
            <div><label class="btn sm outline" style="cursor:pointer">${icon("camera")} Unggah Foto<input type="file" accept="image/*" name="photo_file" hidden></label>
              <small style="display:block;margin-top:4px">JPG / PNG / WEBP, maks 6 MB.</small></div></div>
          <label class="field"><span>Nama lengkap</span><input name="name" required value="${esc(u.name)}"></label>
          <div class="grid grid-2"><label class="field"><span>Username</span><input name="username" required minlength="3" value="${esc(u.username)}" autocapitalize="none"></label>
          <label class="field"><span>Email</span><input name="email" type="email" value="${esc(u.email || "")}"></label></div>
          <div class="grid grid-2"><label class="field"><span>No. HP</span><input name="phone" value="${esc(u.phone || "")}"></label>
          <label class="field"><span>Jabatan</span><input name="position" value="${esc(u.position || "")}"></label></div>
          <div class="grid grid-2"><label class="field"><span>Unit / Departemen</span><input name="unit" value="${esc(u.unit || "")}"></label>
          <label class="field"><span>Shift default</span><select name="default_shift_id">${opt(shifts, u.default_shift_id, (x) => `${x.name} (${x.start_time}–${x.end_time})`, "— Tidak ada —")}</select></label></div>
          <label class="field"><span>Atasan</span><select name="supervisor_id">${opt(supers, u.supervisor_id, (x) => x.name, "— Tidak ada —")}</select></label>
          <button class="btn block navy" type="submit">${icon("check")} Simpan Data</button></form></div>` : `
      <div class="card"><div class="card-head"><h3>Data Pegawai</h3></div><dl class="kv">
        <dt>NIP</dt><dd>${esc(u.nip)}</dd><dt>Username</dt><dd>${esc(u.username)}</dd><dt>Email</dt><dd>${esc(u.email || "-")}</dd>
        <dt>Atasan</dt><dd>${esc(u.supervisor_name || "-")}</dd><dt>Shift default</dt><dd>${sh ? esc(sh.name) : "-"}</dd>
        <dt>Kuota cuti</dt><dd>${u.leave_quota} hari/tahun</dd></dl>
        <small style="display:block;margin-top:8px">Atasan, shift default, dan foto pegawai diatur oleh admin.</small></div>
      <div class="card"><div class="card-head"><h3>Ubah Username & Email</h3></div>
        <form id="profForm"><label class="field"><span>Username</span><input name="username" required minlength="3" maxlength="30" value="${esc(u.username)}" autocapitalize="none" autocomplete="off"></label>
        <label class="field"><span>Email</span><input name="email" type="email" maxlength="120" value="${esc(u.email || "")}"></label>
        <button class="btn block navy" type="submit">${icon("check")} Simpan Profil</button></form></div>`;
    el.innerHTML = `
      <div class="card"><div class="profile-head"><div class="avatar">${u.face_ref_path ? `<img src="${API.upload(u.face_ref_path)}" alt="">` : UI.initials(u.name)}</div>
        <div><h2>${esc(u.name)}</h2><div class="muted">${esc(u.position || "")} · ${esc(u.unit || "")}</div>
        <span class="role-badge">${UI.ROLE[u.role]}</span></div></div></div>
      <div class="grid grid-auto" style="margin-top:14px">
      ${dataCards}
      ${faceCard}
      <div class="card"><div class="card-head"><h3>Keamanan Perangkat</h3></div><dl class="kv">
        <dt>Perangkat terdaftar</dt><dd>${u.device_id ? (u.device_id === API.deviceId() ? "HP ini ✓" : "Perangkat lain") : "-"}</dd>
        <dt>Didaftarkan</dt><dd>${u.device_bound_at ? UI.dateTime(u.device_bound_at) : "-"}</dd>
        <dt>Biometrik HP</dt><dd>${u.has_biometric ? "Aktif ✓" : "Belum aktif"}</dd></dl>
        <button class="btn block outline" id="bioReg" style="margin-top:14px" ${bioOk ? "" : "disabled"}>${icon("finger")} ${u.has_biometric ? "Tambah" : "Daftarkan"} Sidik Jari / Face ID</button>
        ${bioOk ? "" : `<small>Perangkat/browser ini tidak mendukung biometrik (butuh HTTPS).</small>`}</div>
      <div class="card"><div class="card-head"><h3>Ubah Password / PIN</h3></div>
        <form id="pwForm"><label class="field"><span>Password saat ini</span><input type="password" name="old_password" required></label>
        <label class="field"><span>Password baru (min. 8 karakter, opsional)</span><input type="password" name="new_password"></label>
        <label class="field"><span>PIN baru 6 digit (opsional)</span><input name="new_pin" inputmode="numeric" maxlength="6" pattern="\\d{6}"></label>
        <button class="btn block navy" type="submit">${icon("lock")} Simpan</button></form></div>
      <div class="card"><div class="card-head"><h3>Aplikasi</h3></div>
        <button class="btn block gold" id="install" ${installPrompt ? "" : "disabled"}>${icon("phone")} Pasang di Layar Utama</button>
        <small style="display:block;margin:8px 0 14px">${installPrompt ? "" : "iPhone: Safari → Bagikan → Tambahkan ke Layar Utama. Android: menu ⋮ → Instal aplikasi."}</small>
        <button class="btn block red" id="logoutBtn">${icon("logout")} Keluar</button></div>
      </div>`;
    UI.$("#bioReg").onclick = (e) => UI.busy(e.currentTarget, async () => {
      try { await Bio.register(); UI.toast("Biometrik berhasil didaftarkan", "success"); App.route(); }
      catch (err) { UI.toast(err.name === "NotAllowedError" ? "Pendaftaran dibatalkan" : err.message, "error"); }
    });
    const faceBtn = UI.$("#faceEnroll");
    if (faceBtn) faceBtn.onclick = () => {
      const MINP = face.min_samples, MAXP = face.max_samples;
      const GUIDE = ["Lurus ke kamera", "Menoleh sedikit ke kiri", "Menoleh sedikit ke kanan", "Tersenyum", "Lurus ke kamera lagi"];
      const photos = [];
      const m = UI.modal("Daftarkan Wajah", `
        <p style="margin-top:0">Ambil <b>${MINP}–${MAXP} foto</b> wajah Anda sendiri. Hanya satu orang di depan kamera, cahaya cukup, tanpa masker atau topi.</p>
        <div class="cam" style="max-height:300px"><video playsinline muted class="mirror"></video><div class="oval"></div><div class="hint" data-hint>Menyalakan kamera…</div></div>
        <button type="button" class="btn block" data-snap style="margin:10px 0" disabled>${icon("camera")} Ambil Foto</button>
        <div class="row wrap" data-thumbs style="gap:8px;margin-bottom:10px"></div>
        <div data-msg></div>
        <button type="button" class="btn block navy" data-save disabled></button>`);
      const q = (s) => m.el.querySelector(s);
      const video = q("video"), hint = q("[data-hint]"), snap = q("[data-snap]"), save = q("[data-save]");
      const refresh = () => {
        q("[data-thumbs]").innerHTML = photos.map((p, i) => `<div style="position:relative"><img src="${p}" alt="foto ${i + 1}" style="width:64px;height:80px;object-fit:cover;border-radius:8px">
          <button type="button" data-rm="${i}" class="icon-btn" style="position:absolute;top:-6px;right:-6px;width:22px;height:22px;background:var(--red);color:#fff" aria-label="Hapus foto ${i + 1}">×</button></div>`).join("");
        q("[data-thumbs]").querySelectorAll("[data-rm]").forEach((b) => (b.onclick = () => { photos.splice(+b.dataset.rm, 1); refresh(); }));
        save.textContent = `Simpan Pendaftaran Wajah (${photos.length}/${MAXP})`;
        save.disabled = photos.length < MINP;
        snap.disabled = !Camera.stream || photos.length >= MAXP;
        if (Camera.stream) hint.textContent = photos.length < MAXP ? `Foto ${photos.length + 1}: ${GUIDE[photos.length]}` : "Cukup, tekan Simpan";
      };
      m.el.addEventListener("closed", () => Camera.stop());
      Camera.open(video, "user").then(refresh).catch((e) => { hint.textContent = e.message; refresh(); });
      snap.onclick = () => { if (photos.length < MAXP) { photos.push(Camera.grab(video, 640, 0.85)); refresh(); } };
      refresh();
      save.onclick = () => UI.busy(save, async () => {
        q("[data-msg]").innerHTML = "";
        try {
          const r = (await API.post("/api/me/face-enroll", { photos })).data;
          m.close();
          UI.toast(`Wajah terdaftar (${r.samples} sampel)`, "success");
          App.route();
        } catch (err) {
          q("[data-msg]").innerHTML = `<div class="banner warn" style="margin-bottom:10px">${icon("alert")}<span>${esc(err.message)}</span></div>`;
        }
      });
    };
    const profForm = UI.$("#profForm");
    if (profForm) profForm.onsubmit = async (e) => {
      e.preventDefault();
      await UI.busy(e.target.querySelector("[type=submit]"), async () => {
        try { await API.put("/api/me/profile", UI.formData(e.target)); UI.toast("Profil diperbarui", "success"); App.route(); }
        catch (err) { UI.toast(err.message, "error", 6000); }
      });
    };
    const admForm = UI.$("#admForm");
    if (admForm) {
      let picked = null;
      admForm.elements.photo_file.onchange = async (e) => {
        try {
          picked = await UI.readFile(e.target.files[0], 1024);
          if (picked) UI.$("#phAv").innerHTML = `<img src="${picked}" alt="">`;
        } catch (err) { picked = null; UI.toast(err.message, "error"); }
      };
      admForm.onsubmit = async (e) => {
        e.preventDefault();
        const f = UI.formData(admForm);
        delete f.photo_file;
        await UI.busy(admForm.querySelector("[type=submit]"), async () => {
          try {
            await API.put(`/api/admin/users/${u.id}`, f);
            if (picked) await API.post(`/api/admin/users/${u.id}/photo`, { photo: picked });
            UI.toast("Data pegawai disimpan", "success");
            await App.loadMe();
            App.renderShell();
            App.route();
          } catch (err) { UI.toast(err.message, "error", 6000); }
        });
      };
    }
    UI.$("#pwForm").onsubmit = async (e) => {
      e.preventDefault();
      const d = UI.formData(e.target);
      try { await API.post("/api/me/password", d); UI.toast("Kredensial diperbarui", "success"); e.target.reset(); }
      catch (err) { UI.toast(err.message, "error"); }
    };
    UI.$("#install").onclick = async () => { if (installPrompt) { installPrompt.prompt(); installPrompt = null; } };
    UI.$("#logoutBtn").onclick = () => App.logout();
  };
})();
