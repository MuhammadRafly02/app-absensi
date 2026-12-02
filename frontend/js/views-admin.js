/* Tampilan admin HR & atasan */
(function () {
  const V = (window.Views = window.Views || {});
  const esc = UI.esc;
  const isAdmin = () => App.user.role === "admin";
  const MANAGE = ["persetujuan", "absensi", "pegawai", "jadwal", "libur", "lokasi", "laporan", "payroll", "pengumuman", "audit", "pengaturan", "qr-display"];
  V.isManageRoute = (n) => MANAGE.includes(n);

  // ================================================================== KELOLA (menu mobile)
  V.kelola = async (el) => {
    const items = [
      ["persetujuan", "Persetujuan", "checkCircle", "c-green"], ["absensi", "Data Absensi", "list", "c-blue"],
      ["pegawai", "Pegawai", "users", "c-gold"], ["jadwal", "Jadwal & Shift", "calendar", "c-orange"],
      ["libur", "Hari Libur", "sun", "c-red", true], ["lokasi", "Lokasi & QR", "pin", "c-green"],
      ["laporan", "Laporan", "download", "c-blue"], ["payroll", "Payroll", "wallet", "c-gold"],
      ["pengumuman", "Pengumuman", "megaphone", "c-orange"], ["audit", "Audit Log", "audit", "c-gray", true],
      ["pengaturan", "Pengaturan", "settings", "c-gray", true], ["riwayat", "Riwayat Saya", "history", "c-blue"],
    ].filter((x) => !x[4] || isAdmin());
    el.innerHTML = `<div class="page-head"><div><h2>Menu Kelola</h2><p>${UI.ROLE[App.user.role]}</p></div></div>
      <div class="menu-grid">${items.map(([r, t, i, c]) => `<a href="#/${r}" class="${c}"><span class="qi">${icon(i)}</span>${t}</a>`).join("")}</div>`;
  };

  // ================================================================== DASHBOARD
  V.dashboard = async (el, params) => {
    const date = params[0] || UI.ymd();
    let filter = "all", q = "", dept = "";
    const H = { start: null, end: null, q: "", department: "", data: null, timer: null };
    const load = async () => {
      const r = await API.get(`/api/admin/dashboard?date=${date}`);
      API.syncTime(r.data.server_time);
      return r.data;
    };
    let d = await load();

    // ---- tambah anggota baru (admin)
    const addMember = async () => {
      const shifts = (await API.get("/api/shifts")).data;
      const depts = [...new Set(d.people.map((p) => p.user.unit).filter(Boolean))];
      const m = UI.modal("Tambah Anggota Baru", `<form>
        <div class="grid grid-2"><label class="field"><span>ID Pegawai (NIP)</span><input name="nip" required placeholder="contoh: SAT003" autocapitalize="characters"></label>
        <label class="field"><span>Nama lengkap</span><input name="name" required></label></div>
        <div class="grid grid-2"><label class="field"><span>Departemen / Bagian</span><input name="unit" list="deptList" required value="${esc(depts[0] || "Satpam")}">
          <datalist id="deptList">${depts.map((x) => `<option value="${esc(x)}">`).join("")}</datalist></label>
        <label class="field"><span>Jabatan</span><input name="position" value="Anggota Satpam"></label></div>
        <label class="field"><span>Shift</span><select name="default_shift_id" required>${shifts.map((s) => `<option value="${s.id}" ${s.code === "P" ? "selected" : ""}>${esc(s.name)} (${s.start_time}–${s.end_time})</option>`).join("")}</select></label>
        <div class="grid grid-2"><label class="field"><span>Password</span><input name="password" type="password" required minlength="8"></label>
        <label class="field"><span>PIN 6 digit (opsional)</span><input name="pin" inputmode="numeric" maxlength="6" pattern="\\d{6}"></label></div>
        <small>Username login otomatis sama dengan ID pegawai. Data juga dicatat ke dataset/pegawai.xlsx.</small>
        <button class="btn block" type="submit" style="margin-top:12px">${icon("check")} Simpan</button></form>`);
      const form = m.el.querySelector("form");
      form.onsubmit = async (e) => {
        e.preventDefault();
        const f = UI.formData(form);
        f.role = "satpam";
        if (!f.pin) delete f.pin;
        await UI.busy(form.querySelector("[type=submit]"), async () => {
          try {
            const r = await API.post("/api/admin/users", f);
            m.close();
            if (r.data.dataset?.synced) UI.toast(`Anggota ${f.name} ditambahkan dan dicatat ke pegawai.xlsx`, "success");
            else UI.toast(`Anggota ditambahkan, tetapi ${r.data.dataset?.error || "dataset Excel belum terbarui"}`, "error", 8000);
            d = await load();
            render();
          } catch (err) { UI.toast(err.message, "error", 6000); }
        });
      };
    };

    // ---- atur profil pegawai (admin): username, email, shift default, atasan, foto
    const editProfile = async (u) => {
      const [shifts, users] = await Promise.all([API.get("/api/shifts").then((r) => r.data), API.get("/api/admin/users").then((r) => r.data)]);
      const sups = users.filter((x) => ["atasan", "admin"].includes(x.role) && x.active && x.id !== u.id);
      const opt = (list, val, label, none) => `<option value="">${none}</option>` + list.map((x) => `<option value="${x.id}" ${x.id === val ? "selected" : ""}>${esc(label(x))}</option>`).join("");
      const avatar = (path) => (path ? `<img src="${API.upload(path)}" alt="">` : UI.initials(u.name));
      const m = UI.modal(`Profil ${u.name}`, `<form>
        <div class="row" style="gap:14px;align-items:center;margin-bottom:14px">
          <div class="avatar" id="phAv" style="width:76px;height:76px;font-size:24px">${avatar(u.face_ref_path)}</div>
          <div><label class="btn sm outline" style="cursor:pointer">${icon("camera")} Unggah Foto<input type="file" accept="image/*" name="photo_file" hidden></label>
            ${u.face_ref_path ? `<button type="button" class="btn sm ghost" data-rm-photo>${icon("trash")} Hapus Foto</button>` : ""}
            <small style="display:block;margin-top:4px">JPG / PNG / WEBP, maks 6 MB. Dipakai sebagai foto referensi wajah dan disalin ke dataset/foto_wajah/.</small></div></div>
        <label class="field"><span>Nama lengkap</span><input name="name" required value="${esc(u.name)}"></label>
        <div class="grid grid-2"><label class="field"><span>Username</span><input name="username" required value="${esc(u.username)}" autocapitalize="none"></label>
        <label class="field"><span>Email</span><input name="email" type="email" value="${esc(u.email || "")}"></label></div>
        <div class="grid grid-2"><label class="field"><span>Shift default</span><select name="default_shift_id">${opt(shifts, u.default_shift_id, (x) => `${x.name} (${x.start_time}–${x.end_time})`, "— Tidak ada —")}</select></label>
        <label class="field"><span>Atasan</span><select name="supervisor_id">${opt(sups, u.supervisor_id, (x) => x.name, "— Tidak ada —")}</select></label></div>
        <button class="btn block" type="submit" style="margin-top:12px">${icon("check")} Simpan</button></form>`);
      const form = m.el.querySelector("form");
      let picked = null;
      form.elements.photo_file.onchange = async (e) => {
        try {
          picked = await UI.readFile(e.target.files[0], 1024);
          if (picked) m.el.querySelector("#phAv").innerHTML = `<img src="${picked}" alt="">`;
        } catch (err) { picked = null; UI.toast(err.message, "error"); }
      };
      const rm = form.querySelector("[data-rm-photo]");
      if (rm) rm.onclick = async () => {
        if (!(await UI.confirm("Hapus foto", `Foto referensi ${u.name} akan dihapus (termasuk salinan di dataset). Foto absensi lama tidak ikut terhapus.`, { danger: true, okText: "Hapus" }))) return;
        try { await API.post(`/api/admin/users/${u.id}/reset-face`); m.close(); UI.toast("Foto dihapus", "success"); d = await load(); render(); }
        catch (err) { UI.toast(err.message, "error"); }
      };
      form.onsubmit = async (e) => {
        e.preventDefault();
        const f = UI.formData(form);
        delete f.photo_file;
        await UI.busy(form.querySelector("[type=submit]"), async () => {
          try {
            await API.put(`/api/admin/users/${u.id}`, f);
            let warn = null;
            if (picked) warn = (await API.post(`/api/admin/users/${u.id}/photo`, { photo: picked })).data.dataset;
            m.close();
            UI.toast("Profil pegawai disimpan", "success");
            if (warn && !warn.synced) UI.toast(warn.error, "error", 8000);
            d = await load();
            render();
          } catch (err) { UI.toast(err.message, "error", 6000); }
        });
      };
    };

    // ---- reset password (admin): password asli tidak tersimpan sehingga tidak bisa dilihat
    const resetPassword = (u) => {
      const m = UI.modal("Reset password pegawai", `<form>
        <p style="margin-top:0">Password lama <b>${esc(u.name)}</b> (${esc(u.nip)}) tersimpan terenkripsi sehingga tidak dapat dilihat. Anda dapat membuat password baru; pegawai harus login ulang dengan password tersebut.</p>
        <label class="field"><span>Password baru (kosongkan untuk dibuat otomatis)</span><input name="password" minlength="8" autocomplete="off"></label>
        <div class="row" style="justify-content:flex-end"><button type="button" class="btn ghost" data-close>Batal</button>
          <button type="submit" class="btn">${icon("key")} Reset Password</button></div></form>`);
      const form = m.el.querySelector("form");
      form.onsubmit = async (e) => {
        e.preventDefault();
        const f = UI.formData(form);
        if (!f.password) delete f.password;
        await UI.busy(form.querySelector("[type=submit]"), async () => {
          try {
            const r = (await API.post(`/api/admin/users/${u.id}/reset-password`, f)).data;
            m.body.innerHTML = `<p style="margin-top:0">Password baru untuk <b>${esc(u.name)}</b>. Catat dan berikan ke pegawai — password ini <b>hanya ditampilkan sekarang</b>.</p>
              <div class="card" style="text-align:center"><small>Username</small><div style="font-size:18px;font-weight:700">${esc(r.username)}</div>
              <small>Password</small><div style="font-size:22px;font-weight:800;letter-spacing:1px;user-select:all" id="newPw">${esc(r.password)}</div></div>
              <div class="row" style="justify-content:flex-end"><button class="btn ghost" id="copyPw">Salin</button><button class="btn" data-close>Selesai</button></div>`;
            m.body.querySelector("#copyPw").onclick = () => navigator.clipboard?.writeText(r.password).then(() => UI.toast("Password disalin", "success"), () => UI.toast("Gagal menyalin, salin manual", "error"));
          } catch (err) { UI.toast(err.message, "error", 6000); }
        });
      };
    };

    // ---- pengenalan wajah: pegawai mendaftar sendiri di menu Profil; admin memeriksa foto & mengatur verifikasi
    const F = { data: null, map: {} };
    const viewFace = (u) => {
      const p = (F.data?.people || []).find((x) => x.id === u.id) || {};
      const m = UI.modal(`Wajah — ${u.name}`, `
        <div style="text-align:center">${p.face_ref_path ? `<img src="${API.upload(p.face_ref_path)}" alt="Foto wajah terdaftar" style="max-width:100%;max-height:340px;border-radius:12px">`
          : `<div class="avatar" style="width:96px;height:96px;font-size:30px;margin:0 auto">${UI.initials(u.name)}</div>`}
          <p style="margin:12px 0 4px"><b>${p.samples ? `Terdaftar (${p.samples} sampel)` : "Belum terdaftar"}</b></p>
          <small>${p.samples ? "Foto di atas adalah foto referensi yang diambil pegawai saat mendaftar. Yang dipakai mencocokkan adalah vektor embedding terenkripsi."
            : "Pegawai mendaftarkan wajahnya sendiri lewat menu Profil di akunnya (3–5 foto dari kamera)."}</small></div>
        ${p.samples ? `<button class="btn block red" data-reset style="margin-top:14px">${icon("trash")} Hapus Data Wajah (daftar ulang)</button>` : ""}`);
      const reset = m.el.querySelector("[data-reset]");
      if (reset) reset.onclick = async () => {
        if (!(await UI.confirm("Hapus data wajah", `Foto referensi dan data wajah ${u.name} akan dihapus. Pegawai harus mendaftarkan wajah lagi dari akunnya sebelum bisa absen dengan verifikasi wajah.`, { danger: true, okText: "Hapus" }))) return;
        try {
          await API.del(`/api/admin/users/${u.id}/face-enroll`);
          m.close();
          UI.toast("Data wajah dihapus", "success");
          F.data = null;
          d = await load();
          render();
        } catch (err) { UI.toast(err.message, "error"); }
      };
    };
    const mountFacePanel = async () => {
      if (!UI.$("#faceBox")) return;
      if (!F.data) {
        try { F.data = (await API.get("/api/admin/face/status")).data; } catch (e) { return; }
        F.map = Object.fromEntries(F.data.people.map((p) => [p.id, p.samples]));
        render();  // tombol "Wajah" di daftar pegawai menampilkan jumlah sampel
        return;
      }
      const box = UI.$("#faceBox");
      if (!box) return;
      const f = F.data, missing = f.people.length - f.enrolled;
      box.innerHTML = `<div class="section-title"><h3>Pengenalan Wajah</h3></div><div class="card">
        <div class="row wrap" style="justify-content:space-between;align-items:center;gap:12px">
          <div><b>${f.enrolled} dari ${f.people.length} pegawai sudah terdaftar wajahnya</b>
            <small style="display:block">Model ${esc(f.model)} · ambang kemiripan ${f.threshold} · selisih minimal ${f.margin} dari pegawai lain${f.engine_ready ? "" : " · ⚠ model belum terpasang di server"}</small></div>
          <label class="row" style="gap:8px;font-weight:600"><input type="checkbox" id="faceToggle" ${f.enabled ? "checked" : ""} ${f.engine_ready ? "" : "disabled"}> Wajib verifikasi wajah saat absen</label></div>
        <small style="display:block;margin-top:8px">Pegawai mendaftarkan wajahnya sendiri di menu <b>Profil</b> akunnya (3–5 foto dari kamera); fotonya tampil di sini lewat tombol <b>Wajah</b>. Saat absen, wajah harus dikenali sebagai pemilik akun; jika tidak dikenal (UNKNOWN), mirip pegawai lain, atau tidak sesuai akun, absen ditolak dan tidak dicatat.</small>
        <div class="row wrap" style="margin-top:10px;gap:10px;align-items:center"><button class="btn sm outline" id="dsSync">${icon("refresh")} Sinkronkan Excel & Foto</button>
          <small>Foto tersimpan di database foto <b>dataset/foto_pegawai.db</b> (terenkripsi), tampil sebagai gambar di kolom <b>foto_wajah</b> pada <b>dataset/pegawai.xlsx</b>, dengan salinan berkas di <b>dataset/foto_wajah/&lt;ID&gt;.jpg</b>.</small></div></div>`;
      UI.$("#dsSync").onclick = (e) => UI.busy(e.currentTarget, async () => {
        try {
          const r = (await API.post("/api/admin/dataset/sync")).data;
          UI.toast(`Sinkron selesai: ${r.employees} pegawai, ${r.photos_imported} foto diimpor${r.failed ? `, ${r.failed} gagal` : ""}`, r.failed ? "error" : "success", 6000);
        } catch (err) { UI.toast(err.message, "error"); }
      });
      UI.$("#faceToggle").onchange = async (e) => {
        const on = e.target.checked;
        if (on && missing && !(await UI.confirm("Aktifkan verifikasi wajah", `${missing} pegawai belum terdaftar wajahnya dan tidak akan bisa absen sampai wajahnya didaftarkan. Lanjutkan?`, { okText: "Aktifkan" }))) { e.target.checked = false; return; }
        try {
          await API.put("/api/admin/settings", { require_face_match: on ? "1" : "0", require_selfie: on ? "1" : "0" });
          UI.toast(on ? "Verifikasi wajah diaktifkan" : "Verifikasi wajah dinonaktifkan", "success");
        } catch (err) { UI.toast(err.message, "error"); }
        F.data = null;
        mountFacePanel();
      };
    };

    // ---- hapus permanen (admin): wajib mengetik ID pegawai
    const deleteMember = (u) => {
      const m = UI.modal("Hapus pegawai permanen", `<form>
        <p style="margin-top:0"><b>${esc(u.name)}</b> (${esc(u.nip)}) akan dihapus <b>PERMANEN</b> beserta seluruh riwayat absensi, pengajuan, dan fotonya. Cadangan database dibuat otomatis, tetapi tindakan ini tidak dapat dibatalkan dari aplikasi.</p>
        <label class="field"><span>Ketik <b>${esc(u.nip)}</b> di kolom ini untuk mengonfirmasi</span>
          <input name="confirm_nip" autocomplete="off" autocapitalize="characters" placeholder="${esc(u.nip)}"></label>
        <div class="row" style="justify-content:flex-end"><button type="button" class="btn ghost" data-close>Batal</button>
          <button type="submit" class="btn red" disabled>${icon("trash")} Hapus Permanen</button></div></form>`);
      const form = m.el.querySelector("form");
      const input = form.elements.confirm_nip, submit = form.querySelector("[type=submit]");
      input.focus();
      input.oninput = () => { submit.disabled = input.value.trim().toUpperCase() !== String(u.nip).toUpperCase(); };
      form.onsubmit = async (e) => {
        e.preventDefault();
        await UI.busy(submit, async () => {
          try {
            const r = await API.request("DELETE", `/api/admin/users/${u.id}`, { confirm_nip: input.value.trim() });
            m.close();
            UI.toast(`${u.name} dihapus (${r.data.absensi} data absensi ikut dihapus)`, "success");
            if (r.data.dataset && !r.data.dataset.synced) UI.toast(r.data.dataset.error, "error", 8000);
            d = await load();
            H.data = null;
            render();
          } catch (err) { UI.toast(err.message, "error", 6000); }
        });
      };
    };

    // ---- pengumuman ke pegawai (admin)
    const A = { data: null };
    const annList = () => (A.data.length ? A.data.slice(0, 5).map((a) => `
      <div class="list-item" style="align-items:flex-start"><div class="meta"><b>${esc(a.title)}</b><small style="white-space:normal">${esc(a.body)}</small>
        <small>${esc(a.author || "-")} · ${UI.dateTime(a.created_at)}</small></div>
        <button class="btn sm ghost" data-ann-del="${a.id}" aria-label="Hapus pengumuman">${icon("trash")}</button></div>`).join("")
      : UI.empty("Belum ada pengumuman", "megaphone"));
    const mountAnnouncements = async () => {
      if (!UI.$("#annBox")) return;
      if (!A.data) {
        try { A.data = (await API.get("/api/announcements")).data; } catch (e) { A.data = []; }
      }
      const box = UI.$("#annBox");
      if (!box) return;
      box.innerHTML = `<div class="section-title"><h3>Pengumuman</h3></div><div class="card">
        <div class="card-head"><small>Terkirim sebagai notifikasi ke semua pegawai aktif dan tampil di beranda mereka.</small>
          <button class="btn" id="annNew">${icon("megaphone")} Buat Pengumuman</button></div>
        <div class="list">${annList()}</div></div>`;
      UI.$("#annNew").onclick = newAnnouncement;
      UI.$$("[data-ann-del]", box).forEach((b) => (b.onclick = async () => {
        if (!(await UI.confirm("Hapus pengumuman", "Pengumuman ini akan dihapus dari beranda pegawai. Notifikasi yang sudah terkirim tidak ditarik.", { danger: true, okText: "Hapus" }))) return;
        try { await API.del(`/api/admin/announcements/${b.dataset.annDel}`); UI.toast("Pengumuman dihapus", "success"); A.data = null; mountAnnouncements(); }
        catch (err) { UI.toast(err.message, "error"); }
      }));
    };
    const newAnnouncement = () => {
      const m = UI.modal("Buat Pengumuman", `<form>
        <label class="field"><span>Judul</span><input name="title" required maxlength="120"></label>
        <label class="field"><span>Isi pengumuman</span><textarea name="body" required rows="5"></textarea></label>
        <button class="btn block" type="submit">${icon("megaphone")} Kirim ke Semua Pegawai</button></form>`);
      const form = m.el.querySelector("form");
      form.onsubmit = async (e) => {
        e.preventDefault();
        await UI.busy(form.querySelector("[type=submit]"), async () => {
          try {
            const r = (await API.post("/api/admin/announcements", UI.formData(form))).data;
            m.close();
            UI.toast(`Pengumuman terkirim ke ${r.recipients} pegawai`, "success");
            A.data = null;
            mountAnnouncements();
          } catch (err) { UI.toast(err.message, "error"); }
        });
      };
    };

    // ---- riwayat absensi + ekspor Excel/CSV (admin)
    const histQuery = () => {
      const p = new URLSearchParams({ start: H.start, end: H.end });
      if (H.q) p.set("q", H.q);
      if (H.department) p.set("department", H.department);
      return p.toString();
    };
    const loadHistory = async () => { H.data = (await API.get(`/api/admin/history?${histQuery()}`)).data; };
    const histBody = () => {
      const h = H.data, s = h.summary, MAXROWS = 500;
      const chips = [["hadir", "Hadir", s.hadir], ["terlambat", "Terlambat", s.terlambat], ["cuti", "Cuti", s.cuti], ["izin", "Izin", s.izin],
        ["sakit", "Sakit", s.sakit], ["belum_absen", "Belum Absen", s.belum_absen], ["alpha", "Tanpa Ket.", s.alpha]];
      return `<div class="row wrap" style="gap:6px;margin-bottom:10px">${chips.map(([k, t, n]) => UI.chip(k, `${t}: ${n}`)).join("")}</div>
        <div class="table-wrap" style="max-height:60vh"><table><thead><tr><th>Tanggal</th><th>ID</th><th>Nama</th><th>Departemen</th><th>Masuk</th><th>Pulang</th><th>Status</th><th class="num">Telat</th><th>Keterangan</th></tr></thead>
        <tbody>${h.rows.length ? h.rows.slice(0, MAXROWS).map((r) => `<tr><td>${UI.dateShort(r.tanggal)}</td><td>${esc(r.id_pegawai)}</td><td><b>${esc(r.nama_pegawai)}</b></td>
          <td>${esc(r.departemen || "-")}</td><td>${esc(r.jam_masuk || "-")}</td><td>${esc(r.jam_keluar || "-")}</td><td>${UI.chip(r.status, r.status_kehadiran)}</td>
          <td class="num">${r.terlambat_menit ? `${r.terlambat_menit} mnt` : "-"}</td><td><small>${esc(r.keterangan)}</small></td></tr>`).join("")
          : `<tr><td colspan="9">${UI.empty("Tidak ada riwayat pada rentang ini", "history")}</td></tr>`}</tbody></table></div>
        ${h.rows.length > MAXROWS ? `<small>Menampilkan ${MAXROWS} dari ${h.rows.length} baris. Unduh Excel untuk data lengkap.</small>` : ""}`;
    };
    const refreshHistory = async () => {
      const body = UI.$("#histBody");
      if (!body) return;
      try { await loadHistory(); } catch (e) { UI.toast(e.message, "error"); return; }
      if (UI.$("#histBody")) UI.$("#histBody").innerHTML = histBody();
    };
    const mountHistory = async () => {
      if (!UI.$("#histBox")) return;
      if (!H.start) {
        H.end = d.date;
        const s = new Date(`${d.date}T12:00:00+08:00`);
        s.setDate(s.getDate() - 6);
        H.start = UI.ymd(s);
      }
      if (!H.data) {
        UI.loading(UI.$("#histBox"));
        try { await loadHistory(); } catch (e) { if (UI.$("#histBox")) UI.$("#histBox").innerHTML = UI.empty(e.message, "alert"); return; }
      }
      const box = UI.$("#histBox");
      if (!box) return;
      box.innerHTML = `<div class="section-title"><h3>Riwayat Absensi</h3></div><div class="card">
        <div class="row wrap" style="margin-bottom:10px;align-items:flex-end">
          <label class="field" style="margin:0"><span>Dari</span><input type="date" id="hS" value="${H.start}" style="width:auto"></label>
          <label class="field" style="margin:0"><span>Sampai</span><input type="date" id="hE" value="${H.end}" style="width:auto"></label>
          <button class="btn sm ghost" id="hToday">Hari ini</button><button class="btn sm ghost" id="hMonth">Bulan ini</button>
          <input id="hQ" placeholder="Cari ID / nama…" value="${esc(H.q)}" style="flex:1;min-width:160px">
          <select id="hD" style="width:auto"><option value="">Semua departemen</option>${H.data.departments.map((x) => `<option value="${esc(x)}" ${x === H.department ? "selected" : ""}>${esc(x)}</option>`).join("")}</select>
          <button class="btn" id="hX">${icon("download")} Excel</button><button class="btn ghost" id="hC">${icon("download")} CSV</button></div>
        <div id="histBody">${histBody()}</div></div>`;
      const setRange = (a, b) => { H.start = a; H.end = b; UI.$("#hS").value = a; UI.$("#hE").value = b; refreshHistory(); };
      UI.$("#hToday").onclick = () => setRange(d.date, d.date);
      UI.$("#hMonth").onclick = () => setRange(`${d.date.slice(0, 7)}-01`, d.date);
      UI.$("#hS").onchange = (e) => { H.start = e.target.value; refreshHistory(); };
      UI.$("#hE").onchange = (e) => { H.end = e.target.value; refreshHistory(); };
      UI.$("#hD").onchange = (e) => { H.department = e.target.value; refreshHistory(); };
      UI.$("#hQ").oninput = (e) => { clearTimeout(H.timer); H.q = e.target.value.trim(); H.timer = setTimeout(refreshHistory, 350); };
      UI.$("#hX").onclick = () => UI.download(`/api/admin/history/export.xlsx?${histQuery()}`);
      UI.$("#hC").onclick = () => UI.download(`/api/admin/history/export.csv?${histQuery()}`);
    };

    const render = () => {
      const c = d.counts;
      const leave = c.cuti + c.izin + c.sakit;
      const maxT = Math.max(1, ...d.trend.map((t) => t.hadir + t.terlambat));
      const depts = [...new Set(d.people.map((p) => p.user.unit).filter(Boolean))].sort();
      const people = d.people.filter((p) => (filter === "all" || p.status === filter ||
        (filter === "izin_all" && ["cuti", "izin", "sakit"].includes(p.status)) ||
        (filter === "flag" && p.flag_labels.length)) && (!dept || p.user.unit === dept) &&
        (!q || (p.user.name + p.user.nip).toLowerCase().includes(q)));
      const pend = d.pending.leave + d.pending.overtime + d.pending.correction;
      el.innerHTML = `
        <div class="page-head"><div><h2>Dashboard Kehadiran</h2><p>${UI.dateLong(d.date)} · diperbarui ${UI.time(d.server_time, true)} ${UI.TZ_LABEL} <span class="chip green" style="margin-left:6px">● Live</span></p></div>
          <div class="row wrap">${isAdmin() ? `<button class="btn" id="addMember">${icon("plus")} Tambah Anggota</button>` : ""}<input type="date" id="dPick" value="${d.date}" style="width:auto"><button class="btn sm ghost" id="refresh">${icon("refresh")}</button></div></div>
        ${!d.location_configured && isAdmin() ? `<a href="#/lokasi" class="banner warn" style="margin-bottom:14px">${icon("alert")}<span>Lokasi kantor belum diatur. Satpam akan ditolak saat absen karena dianggap di luar radius. <u>Atur lokasi sekarang</u></span></a>` : ""}
        <div class="grid grid-4">
          ${stat("c-green", "checkCircle", "Hadir Tepat Waktu", c.hadir, `dari ${d.total} pegawai`, "hadir")}
          ${stat("c-orange", "clock", "Terlambat", c.terlambat, "orang", "terlambat")}
          ${stat("c-blue", "calendar", "Cuti / Izin / Sakit", leave, `C ${c.cuti} · I ${c.izin} · S ${c.sakit}`, "izin_all")}
          ${stat("c-gold", "alert", "Belum Absen", c.belum_absen, `alpha ${c.alpha} · libur ${c.libur}`, "belum_absen")}
        </div>
        <div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(300px,1fr));margin-top:14px">
          <div class="card"><div class="card-head"><h3>Tren 7 Hari</h3><div class="legend"><span><i style="background:var(--green)"></i>Tepat</span><span><i style="background:var(--orange)"></i>Telat</span></div></div>
            <div class="bars">${d.trend.map((t) => `<div class="bar"><small>${t.hadir + t.terlambat}</small><div class="stack">
              <i style="height:${(t.hadir / maxT) * 100}px;background:var(--green)"></i><i style="height:${(t.terlambat / maxT) * 100}px;background:var(--orange)"></i></div>
              <small>${UI.HARI[UI.weekday(t.date)].slice(0, 3)}</small></div>`).join("")}</div></div>
          <div class="card"><div class="card-head"><h3>Menunggu Persetujuan</h3><a href="#/persetujuan" class="btn sm outline">Lihat</a></div>
            <div class="list">
              <a class="list-item" href="#/persetujuan/leave"><div class="meta"><b>Cuti / Izin / Sakit</b></div><span class="chip ${d.pending.leave ? "orange" : "gray"}">${d.pending.leave}</span></a>
              <a class="list-item" href="#/persetujuan/overtime"><div class="meta"><b>Lembur</b></div><span class="chip ${d.pending.overtime ? "orange" : "gray"}">${d.pending.overtime}</span></a>
              <a class="list-item" href="#/persetujuan/correction"><div class="meta"><b>Koreksi Absen</b></div><span class="chip ${d.pending.correction ? "orange" : "gray"}">${d.pending.correction}</span></a>
            </div>${pend ? "" : `<small>Semua pengajuan sudah diproses ✓</small>`}</div>
        </div>
        <div class="section-title"><h3>Status Pegawai (${people.length})</h3></div>
        <div class="card">
          <div class="row wrap" style="margin-bottom:10px">
            <input id="q" placeholder="Cari nama / NIP…" value="${esc(q)}" style="flex:1;min-width:180px">
            <select id="dp" style="width:auto"><option value="">Semua departemen</option>${depts.map((x) => `<option value="${esc(x)}" ${x === dept ? "selected" : ""}>${esc(x)}</option>`).join("")}</select>
            <select id="f" style="width:auto">${[["all", "Semua"], ["hadir", "Hadir"], ["terlambat", "Terlambat"], ["belum_absen", "Belum absen"], ["izin_all", "Cuti/Izin/Sakit"], ["alpha", "Tanpa keterangan"], ["libur", "Libur"], ["flag", "⚠ Mencurigakan"]]
              .map(([v, t]) => `<option value="${v}" ${v === filter ? "selected" : ""}>${t}</option>`).join("")}</select></div>
          <div class="list">${people.length ? people.map((p) => {
            const a = p.attendance || {};
            return `<div class="list-item">
              <div class="avatar">${p.user.face_ref_path || a.in_photo ? `<img src="${API.upload(p.user.face_ref_path || a.in_photo)}" alt="">` : UI.initials(p.user.name)}</div>
              <div class="meta"><b>${esc(p.user.name)}</b><small>${esc(p.user.nip)}${p.user.unit ? ` · ${esc(p.user.unit)}` : ""} · ${p.shift ? esc(p.shift.name) : "Libur"}${a.clock_in ? ` · masuk ${UI.time(a.clock_in)}` : ""}${a.clock_out ? ` · pulang ${UI.time(a.clock_out)}` : ""}</small>
                ${p.flag_labels.length ? `<small style="color:var(--red)">⚠ ${esc(p.flag_labels.join(", "))}</small>` : ""}</div>
              ${UI.chip(p.status, p.status_label)}
              ${isAdmin() ? `<button class="btn sm outline" data-prof="${p.user.id}" title="Atur profil" aria-label="Atur profil ${esc(p.user.name)}">${icon("edit")} Profil</button>
              <button class="btn sm ${F.map[p.user.id] ? "ghost" : "gold"}" data-face="${p.user.id}" title="Lihat data wajah" aria-label="Wajah ${esc(p.user.name)}">${icon("camera")} Wajah${F.map[p.user.id] ? ` (${F.map[p.user.id]})` : ""}</button>
              <button class="btn sm ghost" data-pw="${p.user.id}" title="Reset password" aria-label="Reset password ${esc(p.user.name)}">${icon("key")} Password</button>
              <button class="btn sm red" data-del="${p.user.id}" title="Hapus pegawai" aria-label="Hapus ${esc(p.user.name)}">${icon("trash")} Hapus</button>` : ""}</div>`;
          }).join("") : UI.empty("Tidak ada data", "users")}</div></div>
        ${isAdmin() ? `<div id="faceBox"></div><div id="annBox"></div><div id="histBox"></div>` : ""}`;
      UI.$("#dPick").onchange = (e) => (location.hash = `#/dashboard/${e.target.value}`);
      UI.$("#refresh").onclick = async () => { d = await load(); H.data = null; render(); };
      const add = UI.$("#addMember");
      if (add) add.onclick = () => UI.busy(add, addMember);
      UI.$$("[data-del]", el).forEach((b) => (b.onclick = () => deleteMember(d.people.find((p) => p.user.id === +b.dataset.del).user)));
      UI.$$("[data-face]", el).forEach((b) => (b.onclick = () => viewFace(d.people.find((p) => p.user.id === +b.dataset.face).user)));
      UI.$$("[data-prof]", el).forEach((b) => (b.onclick = () => UI.busy(b, () => editProfile(d.people.find((p) => p.user.id === +b.dataset.prof).user))));
      UI.$$("[data-pw]", el).forEach((b) => (b.onclick = () => resetPassword(d.people.find((p) => p.user.id === +b.dataset.pw).user)));
      UI.$("#f").onchange = (e) => { filter = e.target.value; render(); };
      UI.$("#dp").onchange = (e) => { dept = e.target.value; render(); };
      const qi = UI.$("#q");
      qi.oninput = () => { q = qi.value.toLowerCase(); const pos = qi.selectionStart; render(); const n = UI.$("#q"); n.focus(); n.setSelectionRange(pos, pos); };
      UI.$$("[data-filter]", el).forEach((s) => (s.onclick = () => { filter = s.dataset.filter; render(); }));
      if (isAdmin()) { mountFacePanel(); mountAnnouncements(); mountHistory(); }
    };
    render();
    App._viewTimer = setInterval(async () => {
      if (App.current !== "dashboard" || document.activeElement?.id === "q" || document.activeElement?.closest?.("#histBox")) return;
      try { d = await load(); render(); } catch (_) { /* abaikan */ }
    }, 15000);
  };

  function stat(cls, ic, label, value, sub, filter) {
    return `<div class="stat ${cls}" ${filter ? `data-filter="${filter}" style="cursor:pointer"` : ""}><div class="ico">${icon(ic)}</div>
      <div class="label">${label}</div><div class="value">${value}</div><div class="sub">${sub}</div></div>`;
  }

  // ================================================================== PERSETUJUAN
  V.persetujuan = async (el, params) => {
    const KINDS = { leave: "Cuti / Izin / Sakit", overtime: "Lembur", correction: "Koreksi Absen" };
    const kind = KINDS[params[0]] ? params[0] : "leave";
    const status = params[1] || "pending";
    const r = await API.get(`/api/requests/${kind}?scope=team${status !== "all" ? `&status=${status}` : ""}`);
    el.innerHTML = `
      <div class="page-head"><div><h2>Persetujuan</h2><p>Setujui atau tolak pengajuan ${App.user.role === "atasan" ? "anggota tim Anda" : "pegawai"}</p></div>
        <select id="st" style="width:auto">${[["pending", "Menunggu"], ["approved", "Disetujui"], ["rejected", "Ditolak"], ["all", "Semua"]].map(([v, t]) => `<option value="${v}" ${v === status ? "selected" : ""}>${t}</option>`).join("")}</select></div>
      <div class="tabs" style="margin-bottom:14px">${Object.entries(KINDS).map(([k, t]) => `<button class="${k === kind ? "active" : ""}" data-k="${k}">${t}</button>`).join("")}</div>
      <div class="card"><div class="list">${r.data.length ? r.data.map((x) => requestItem(kind, x, false)).join("") : UI.empty("Tidak ada pengajuan", "checkCircle")}</div></div>`;
    UI.$$("[data-k]", el).forEach((b) => (b.onclick = () => (location.hash = `#/persetujuan/${b.dataset.k}/${status}`)));
    UI.$("#st").onchange = (e) => (location.hash = `#/persetujuan/${kind}/${e.target.value}`);
    UI.$$("[data-att]", el).forEach((b) => (b.onclick = () => {
      const p = b.dataset.att;
      if (p.endsWith(".pdf")) window.open(API.upload(p), "_blank"); else UI.zoom(API.upload(p), "Lampiran");
    }));
    const decide = async (id, decision) => {
      const note = await UI.confirm(decision === "approved" ? "Setujui pengajuan" : "Tolak pengajuan",
        decision === "approved" ? "Pengajuan akan disetujui dan pegawai akan menerima notifikasi." : "Pengajuan akan ditolak.",
        { okText: decision === "approved" ? "Setujui" : "Tolak", danger: decision === "rejected", input: "Catatan (opsional)" });
      if (note === null) return;
      try {
        await API.post(`/api/requests/${kind}/${id}/decide`, { decision, note });
        UI.toast(decision === "approved" ? "Pengajuan disetujui" : "Pengajuan ditolak", "success");
        App.route();
      } catch (e) { UI.toast(e.message, "error"); }
    };
    UI.$$("[data-approve]", el).forEach((b) => (b.onclick = () => decide(b.dataset.approve, "approved")));
    UI.$$("[data-reject]", el).forEach((b) => (b.onclick = () => decide(b.dataset.reject, "rejected")));
  };

  // ================================================================== DATA ABSENSI
  V.absensi = async (el, params) => {
    const date = params[0] || UI.ymd();
    const flagged = params[1] === "flag";
    const r = await API.get(`/api/admin/attendance?date=${date}${flagged ? "&flagged=1" : ""}`);
    el.innerHTML = `
      <div class="page-head"><div><h2>Data Absensi</h2><p>Detail absen, foto selfie, lokasi, dan hasil verifikasi</p></div>
        <div class="row"><input type="date" id="dPick" value="${date}" style="width:auto">
        <label class="row" style="font-size:13px;font-weight:600"><input type="checkbox" id="fl" ${flagged ? "checked" : ""}> Hanya mencurigakan</label></div></div>
      <div class="card"><div class="table-wrap"><table>
        <thead><tr><th>Pegawai</th><th>Shift</th><th>Masuk</th><th>Pulang</th><th>Status</th><th>Foto (ref · masuk · pulang)</th><th>Lokasi</th><th>Verifikasi</th></tr></thead>
        <tbody>${r.data.length ? r.data.map((a) => `<tr>
          <td><b>${esc(a.name)}</b><br><small>${esc(a.nip)}</small></td>
          <td>${esc(a.shift_name || "-")}</td>
          <td>${UI.time(a.clock_in)}<br><small>${esc(a.in_method || "")}${a.in_offline ? " · offline" : ""}</small></td>
          <td>${UI.time(a.clock_out)}<br><small>${esc(a.out_method || "")}${a.out_offline ? " · offline" : ""}</small></td>
          <td>${UI.chip(a.status)}${a.late_minutes ? `<br><small>${a.late_minutes} mnt</small>` : ""}</td>
          <td><div class="photo-pair">${[a.face_ref_path, a.in_photo, a.out_photo].map((p) => p ? `<img src="${API.upload(p)}" data-z="${API.upload(p)}" alt="">` : `<img alt="">`).join("")}</div>
            ${a.in_face_score != null ? `<small>Kemiripan wajah: ${a.in_face_score}%</small>` : ""}</td>
          <td>${a.in_lat != null ? `<a href="https://maps.google.com/?q=${a.in_lat},${a.in_lng}" target="_blank" rel="noopener">${icon("map").replace("<svg", '<svg style="width:14px;vertical-align:-2px"')} ${Math.round(a.in_distance ?? 0)} m</a><br><small>${esc(a.location_name || "")} ±${Math.round(a.in_acc || 0)}m</small>` : "-"}</td>
          <td>${a.flag_labels.length ? `<span style="color:var(--red);font-size:12px">⚠ ${esc(a.flag_labels.join(", "))}</span>` : `<span class="chip green">Valid</span>`}${a.note ? `<br><small>${esc(a.note)}</small>` : ""}</td>
        </tr>`).join("") : `<tr><td colspan="8">${UI.empty("Belum ada data absensi pada tanggal ini", "list")}</td></tr>`}</tbody></table></div></div>`;
    UI.$("#dPick").onchange = (e) => (location.hash = `#/absensi/${e.target.value}${flagged ? "/flag" : ""}`);
    UI.$("#fl").onchange = (e) => (location.hash = `#/absensi/${date}${e.target.checked ? "/flag" : ""}`);
    UI.$$("[data-z]", el).forEach((i) => (i.onclick = () => UI.zoom(i.dataset.z, "Foto selfie")));
  };

  // ================================================================== PEGAWAI
  V.pegawai = async (el) => {
    const [users, shifts, locs] = await Promise.all([
      API.get("/api/admin/users").then((r) => r.data), API.get("/api/shifts").then((r) => r.data),
      API.get("/api/admin/locations").then((r) => r.data)]);
    let q = "";
    const render = () => {
      const list = users.filter((u) => !q || `${u.name} ${u.nip} ${u.username}`.toLowerCase().includes(q));
      el.innerHTML = `
        <div class="page-head"><div><h2>Data Pegawai</h2><p>${users.length} akun terdaftar</p></div>
          ${isAdmin() ? `<button class="btn" id="add">${icon("plus")} Tambah Pegawai</button>` : ""}</div>
        <div class="card"><input id="q" placeholder="Cari nama / NIP / username…" value="${esc(q)}" style="margin-bottom:12px">
        <div class="table-wrap"><table><thead><tr><th>Pegawai</th><th>Peran</th><th>Shift</th><th>Atasan</th><th>Perangkat</th><th class="num">Sisa Cuti</th><th>Status</th><th></th></tr></thead>
        <tbody>${list.map((u) => `<tr>
          <td><div class="row"><div class="avatar" style="width:34px;height:34px;font-size:12px">${u.face_ref_path ? `<img src="${API.upload(u.face_ref_path)}" alt="">` : UI.initials(u.name)}</div>
            <div><b>${esc(u.name)}</b><br><small>${esc(u.nip)} · ${esc(u.username)}</small></div></div></td>
          <td>${esc(UI.ROLE[u.role])}</td><td>${esc(u.shift_name || "-")}</td><td>${esc(u.supervisor_name || "-")}</td>
          <td>${u.device_id ? `<span class="chip green" title="${esc(u.device_info || "")}">Terikat</span>` : `<span class="chip gray">Belum</span>`}</td>
          <td class="num">${u.leave_balance}</td>
          <td>${u.active ? `<span class="chip green">Aktif</span>` : `<span class="chip red">Nonaktif</span>`}</td>
          <td><div class="row">
            <a class="btn sm ghost" href="#/riwayat/${UI.ym()}/${u.id}" title="Riwayat">${icon("history")}</a>
            ${isAdmin() ? `<button class="btn sm ghost" data-edit="${u.id}" title="Ubah">${icon("edit")}</button>` : ""}</div></td>
        </tr>`).join("")}</tbody></table></div></div>`;
      const qi = UI.$("#q");
      qi.oninput = () => { q = qi.value.toLowerCase(); render(); const n = UI.$("#q"); n.focus(); n.setSelectionRange(n.value.length, n.value.length); };
      const add = UI.$("#add");
      if (add) add.onclick = () => userForm(null);
      UI.$$("[data-edit]", el).forEach((b) => (b.onclick = () => userForm(users.find((u) => u.id === +b.dataset.edit))));
    };
    const userForm = (u) => {
      const sup = users.filter((x) => ["atasan", "admin"].includes(x.role));
      const opt = (list, val, lab, none) => `<option value="">${none}</option>` + list.map((x) => `<option value="${x.id}" ${x.id === val ? "selected" : ""}>${esc(lab(x))}</option>`).join("");
      const m = UI.modal(u ? "Ubah Pegawai" : "Tambah Pegawai", `<form>
        <div class="grid grid-2"><label class="field"><span>NIP</span><input name="nip" required value="${esc(u?.nip || "")}"></label>
        <label class="field"><span>Username</span><input name="username" required value="${esc(u?.username || "")}" autocapitalize="none"></label></div>
        <label class="field"><span>Nama lengkap</span><input name="name" required value="${esc(u?.name || "")}"></label>
        <div class="grid grid-2"><label class="field"><span>Email</span><input name="email" type="email" value="${esc(u?.email || "")}"></label>
        <label class="field"><span>No. HP</span><input name="phone" value="${esc(u?.phone || "")}"></label></div>
        <div class="grid grid-2"><label class="field"><span>Peran</span><select name="role">${Object.entries(UI.ROLE).map(([k, t]) => `<option value="${k}" ${u?.role === k || (!u && k === "satpam") ? "selected" : ""}>${t}</option>`).join("")}</select></label>
        <label class="field"><span>Jabatan</span><input name="position" value="${esc(u?.position || "Anggota Satpam")}"></label></div>
        <div class="grid grid-2"><label class="field"><span>Unit</span><input name="unit" value="${esc(u?.unit || "Satpam")}"></label>
        <label class="field"><span>Atasan</span><select name="supervisor_id">${opt(sup, u?.supervisor_id, (x) => x.name, "— Tidak ada —")}</select></label></div>
        <div class="grid grid-2"><label class="field"><span>Shift default</span><select name="default_shift_id">${opt(shifts, u?.default_shift_id, (x) => `${x.name} (${x.start_time}–${x.end_time})`, "— Tidak ada —")}</select></label>
        <label class="field"><span>Lokasi tugas</span><select name="location_id">${opt(locs, u?.location_id, (x) => x.name, "— Semua lokasi —")}</select></label></div>
        <div class="grid grid-2"><label class="field"><span>Gaji pokok (Rp)</span><input name="base_salary" type="number" min="0" value="${u?.base_salary || 0}"></label>
        <label class="field"><span>Kuota cuti / tahun</span><input name="leave_quota" type="number" min="0" value="${u?.leave_quota ?? 12}"></label></div>
        <div class="grid grid-2"><label class="field"><span>${u ? "Password baru (opsional)" : "Password"}</span><input name="password" type="password" ${u ? "" : "required"} minlength="8"></label>
        <label class="field"><span>${u ? "PIN baru (opsional)" : "PIN 6 digit"}</span><input name="pin" inputmode="numeric" maxlength="6" pattern="\\d{6}"></label></div>
        ${u ? `<div class="switch"><div><b>Akun aktif</b><small>Nonaktifkan untuk memblokir login</small></div><input type="checkbox" name="active" ${u.active ? "checked" : ""}></div>` : ""}
        <button class="btn block" type="submit" style="margin-top:12px">${icon("check")} Simpan</button>
        ${u ? `<div class="grid grid-2" style="margin-top:10px">
          <button type="button" class="btn ghost" data-reset-dev ${u.device_id ? "" : "disabled"}>${icon("phone")} Reset Perangkat</button>
          <button type="button" class="btn ghost" data-reset-face ${u.face_ref_path ? "" : "disabled"}>${icon("camera")} Reset Foto Ref.</button></div>
          ${u.device_info ? `<small>Perangkat: ${esc(u.device_info)}</small>` : ""}` : ""}
      </form>`);
      const form = m.el.querySelector("form");
      form.onsubmit = async (e) => {
        e.preventDefault();
        const d = UI.formData(form);
        if (!u) delete d.active;
        if (!d.password) delete d.password;
        if (!d.pin) delete d.pin;
        await UI.busy(form.querySelector("[type=submit]"), async () => {
          try {
            if (u) await API.put(`/api/admin/users/${u.id}`, d); else await API.post("/api/admin/users", d);
            m.close(); UI.toast("Data pegawai disimpan", "success"); App.route();
          } catch (err) { UI.toast(err.message, "error"); }
        });
      };
      const rd = form.querySelector("[data-reset-dev]");
      if (rd) rd.onclick = async () => {
        if (!(await UI.confirm("Reset perangkat", `Perangkat ${u.name} akan dilepas sehingga dapat login dari HP baru.`, { danger: true }))) return;
        await API.post(`/api/admin/users/${u.id}/reset-device`); m.close(); UI.toast("Perangkat direset", "success"); App.route();
      };
      const rf = form.querySelector("[data-reset-face]");
      if (rf) rf.onclick = async () => {
        if (!(await UI.confirm("Reset foto referensi", "Selfie berikutnya akan menjadi foto referensi wajah baru."))) return;
        await API.post(`/api/admin/users/${u.id}/reset-face`); m.close(); UI.toast("Foto referensi direset", "success"); App.route();
      };
    };
    render();
  };

  // ================================================================== JADWAL & SHIFT
  V.jadwal = async (el, params) => {
    const month = params[0] || UI.ym();
    const [sched, shifts] = await Promise.all([
      API.get(`/api/admin/schedules?month=${month}`).then((r) => r.data), API.get("/api/shifts").then((r) => r.data)]);
    const byId = Object.fromEntries(shifts.map((s) => [s.id, s]));
    const hol = Object.fromEntries(sched.holidays.map((h) => [h.date, h.name]));
    el.innerHTML = `
      <div class="page-head"><div><h2>Jadwal & Shift</h2><p>Atur rotasi shift pagi / siang / malam dan hari libur</p></div>
        <div class="row"><input type="month" id="mPick" value="${month}" style="width:auto"><button class="btn" id="assign">${icon("calendar")} Atur Jadwal</button></div></div>
      <div class="card"><div class="card-head"><h3>Master Shift</h3>${isAdmin() ? `<button class="btn sm outline" id="addShift">${icon("plus")} Shift</button>` : ""}</div>
        <div class="row wrap">${shifts.map((s) => `<div class="chip" style="background:${esc(s.color)}22;color:${esc(s.color)};padding:8px 12px;cursor:${isAdmin() ? "pointer" : "default"}" data-shift="${s.id}">
          <b>${esc(s.code)}</b>&nbsp;${esc(s.name)} · ${s.start_time}–${s.end_time} · toleransi ${s.tolerance_min}m</div>`).join("")}</div></div>
      <div class="card"><div class="card-head"><h3>Jadwal ${UI.monthLabel(month)}</h3><small>Kolom merah = Minggu / hari libur</small></div>
        <div class="table-wrap" style="max-height:65vh"><table class="sched"><thead><tr><th>Pegawai</th>${sched.dates.map((d) => {
          const wd = UI.weekday(d);
          return `<th class="${hol[d] ? "hol" : wd === 0 ? "sun" : ""}" title="${esc(hol[d] || "")}">${+d.slice(8)}<br><small style="color:inherit;opacity:.8">${UI.HARI[wd].slice(0, 2)}</small></th>`;
        }).join("")}</tr></thead>
        <tbody>${sched.grid.map((g) => `<tr><td><b>${esc(g.user.name)}</b><br><small>${esc(g.user.nip)}</small></td>${sched.dates.map((d) => {
          const s = byId[g.cells[d]];
          return `<td>${s ? `<span class="cell" style="background:${esc(s.color)}" title="${esc(s.name)}">${esc(s.code)}</span>` : `<span class="cell off">L</span>`}</td>`;
        }).join("")}</tr>`).join("")}</tbody></table></div></div>`;
    UI.$("#mPick").onchange = (e) => (location.hash = `#/jadwal/${e.target.value}`);
    UI.$("#assign").onclick = () => {
      const m = UI.modal("Atur Jadwal / Rotasi Shift", `<form>
        <label class="field"><span>Pegawai</span><div class="card" style="max-height:180px;overflow:auto;padding:8px 12px;box-shadow:none;border:1.5px solid var(--gray-300)">
          <label class="row" style="padding:4px 0"><input type="checkbox" data-all> <b>Pilih semua</b></label>
          ${sched.grid.map((g) => `<label class="row" style="padding:4px 0"><input type="checkbox" name="u" value="${g.user.id}"> ${esc(g.user.name)} <small>${esc(g.user.nip)}</small></label>`).join("")}</div></label>
        <div class="grid grid-2"><label class="field"><span>Dari tanggal</span><input type="date" name="start_date" required value="${month}-01"></label>
        <label class="field"><span>Sampai tanggal</span><input type="date" name="end_date" required value="${sched.dates[sched.dates.length - 1]}"></label></div>
        <label class="field"><span>Pola rotasi (diulang berurutan)</span><input name="pattern" placeholder="contoh: P,P,S,S,M,M,L,L" value="P,P,S,S,M,M,L,L"></label>
        <small>Kode: ${shifts.map((s) => `<b>${esc(s.code)}</b>=${esc(s.name)}`).join(", ")}, <b>L</b>=Libur. Isi satu kode saja untuk shift tetap.</small>
        <div class="row" style="margin-top:14px"><button type="button" class="btn ghost block" data-clear>Hapus jadwal khusus</button><button class="btn block" type="submit">${icon("check")} Terapkan</button></div></form>`);
      const form = m.el.querySelector("form");
      form.querySelector("[data-all]").onchange = (e) => UI.$$("[name=u]", form).forEach((c) => (c.checked = e.target.checked));
      const collect = () => {
        const ids = UI.$$("[name=u]:checked", form).map((c) => +c.value);
        if (!ids.length) throw new Error("Pilih minimal satu pegawai");
        return { user_ids: ids, start_date: form.start_date.value, end_date: form.end_date.value };
      };
      form.onsubmit = async (e) => {
        e.preventDefault();
        try {
          const base = collect();
          const codes = form.pattern.value.split(",").map((x) => x.trim().toUpperCase()).filter(Boolean);
          const pattern = codes.map((c) => {
            if (c === "L") return null;
            const s = shifts.find((x) => x.code === c);
            if (!s) throw new Error(`Kode shift "${c}" tidak dikenal`);
            return s.id;
          });
          if (!pattern.length) throw new Error("Isi pola rotasi");
          await API.post("/api/admin/schedules", { ...base, pattern });
          m.close(); UI.toast("Jadwal diterapkan", "success"); App.route();
        } catch (err) { UI.toast(err.message, "error"); }
      };
      form.querySelector("[data-clear]").onclick = async () => {
        try { await API.post("/api/admin/schedules/clear", collect()); m.close(); UI.toast("Jadwal khusus dihapus (kembali ke shift default)", "success"); App.route(); }
        catch (err) { UI.toast(err.message, "error"); }
      };
    };
    const shiftForm = (s) => {
      const m = UI.modal(s ? "Ubah Shift" : "Tambah Shift", `<form>
        <div class="grid grid-2"><label class="field"><span>Kode</span><input name="code" required maxlength="3" value="${esc(s?.code || "")}"></label>
        <label class="field"><span>Nama</span><input name="name" required value="${esc(s?.name || "")}"></label></div>
        <div class="grid grid-2"><label class="field"><span>Jam mulai</span><input type="time" name="start_time" required value="${s?.start_time || ""}"></label>
        <label class="field"><span>Jam selesai</span><input type="time" name="end_time" required value="${s?.end_time || ""}"></label></div>
        <div class="grid grid-2"><label class="field"><span>Toleransi telat (menit)</span><input type="number" name="tolerance_min" min="0" value="${s?.tolerance_min ?? 10}"></label>
        <label class="field"><span>Warna</span><input type="color" name="color" value="${s?.color || "#2db24a"}" style="height:48px;padding:4px"></label></div>
        <small>Shift yang melewati tengah malam (mis. 22:00–06:00) otomatis dihitung lintas hari.</small>
        <div class="row" style="margin-top:14px">${s ? `<button type="button" class="btn red" data-del>${icon("trash")}</button>` : ""}<button class="btn block" type="submit">${icon("check")} Simpan</button></div></form>`);
      const form = m.el.querySelector("form");
      form.onsubmit = async (e) => {
        e.preventDefault();
        try { s ? await API.put(`/api/admin/shifts/${s.id}`, UI.formData(form)) : await API.post("/api/admin/shifts", UI.formData(form)); m.close(); App.route(); }
        catch (err) { UI.toast(err.message, "error"); }
      };
      const del = form.querySelector("[data-del]");
      if (del) del.onclick = async () => {
        if (!(await UI.confirm("Hapus shift", `Hapus ${s.name}?`, { danger: true }))) return;
        try { await API.del(`/api/admin/shifts/${s.id}`); m.close(); App.route(); } catch (err) { UI.toast(err.message, "error"); }
      };
    };
    if (isAdmin()) {
      UI.$("#addShift").onclick = () => shiftForm(null);
      UI.$$("[data-shift]", el).forEach((c) => (c.onclick = () => shiftForm(byId[c.dataset.shift])));
    }
  };

  // ================================================================== HARI LIBUR
  V.libur = async (el, params) => {
    const year = params[0] || UI.ymd().slice(0, 4);
    const r = await API.get(`/api/holidays?year=${year}`);
    el.innerHTML = `
      <div class="page-head"><div><h2>Hari Libur</h2><p>Libur nasional & cuti bersama — satpam tetap mengikuti jadwal shift</p></div>
        <div class="row"><input type="number" id="yPick" value="${year}" style="width:110px"></div></div>
      <div class="grid grid-auto">
        <div class="card"><div class="card-head"><h3>Tambah Hari Libur</h3></div><form id="hForm">
          <label class="field"><span>Tanggal</span><input type="date" name="date" required></label>
          <label class="field"><span>Keterangan</span><input name="name" required placeholder="mis. Hari Kemerdekaan RI"></label>
          <button class="btn block" type="submit">${icon("plus")} Tambah</button></form></div>
        <div class="card"><div class="card-head"><h3>Daftar ${year} (${r.data.length})</h3></div><div class="list">${r.data.length ? r.data.map((h) => `
          <div class="list-item"><div class="date-box"><b>${+h.date.slice(8)}</b><span>${UI.BULAN[+h.date.slice(5, 7) - 1].slice(0, 3)}</span></div>
          <div class="meta"><b>${esc(h.name)}</b><small>${UI.dateLong(h.date)}</small></div>
          <button class="btn sm ghost" data-del="${h.id}">${icon("trash")}</button></div>`).join("") : UI.empty("Belum ada hari libur", "sun")}</div></div></div>`;
    UI.$("#yPick").onchange = (e) => (location.hash = `#/libur/${e.target.value}`);
    UI.$("#hForm").onsubmit = async (e) => {
      e.preventDefault();
      try { await API.post("/api/admin/holidays", UI.formData(e.target)); UI.toast("Hari libur ditambahkan", "success"); App.route(); }
      catch (err) { UI.toast(err.message, "error"); }
    };
    UI.$$("[data-del]", el).forEach((b) => (b.onclick = async () => {
      if (!(await UI.confirm("Hapus", "Hapus hari libur ini?", { danger: true }))) return;
      await API.del(`/api/admin/holidays/${b.dataset.del}`); App.route();
    }));
  };

  // ================================================================== LOKASI, QR, NFC
  V.lokasi = async (el) => {
    const locs = (await API.get("/api/admin/locations")).data;
    el.innerHTML = `
      <div class="page-head"><div><h2>Lokasi, QR & NFC</h2><p>Titik geofence pos jaga / kantor beserta kode QR dan tag NFC</p></div>
        ${isAdmin() ? `<button class="btn" id="add">${icon("plus")} Tambah Lokasi</button>` : ""}</div>
      <div class="grid grid-auto">${locs.map((l) => `
        <div class="card"><div class="card-head"><div><h3>${esc(l.name)}</h3><small>${esc(l.address || "")}</small></div>
          ${l.active ? `<span class="chip green">Aktif</span>` : `<span class="chip red">Nonaktif</span>`}</div>
          <dl class="kv"><dt>Koordinat</dt><dd><a href="https://maps.google.com/?q=${l.lat},${l.lng}" target="_blank" rel="noopener">${l.lat.toFixed(6)}, ${l.lng.toFixed(6)}</a></dd>
          <dt>Radius</dt><dd>${l.radius_m} m</dd></dl>
          <div style="text-align:center;margin:14px 0"><img src="${API.withToken(`/api/admin/locations/${l.id}/qr`)}" alt="QR" style="width:160px;border-radius:12px;border:1px solid var(--gray-200)"><br><small>QR statis — cetak & tempel di pos</small></div>
          <div class="grid grid-2">
            <a class="btn sm navy" href="#/qr-display/${l.id}">${icon("qr")} QR Dinamis</a>
            <button class="btn sm ghost" data-print="${l.id}">${icon("download")} Cetak QR</button>
            ${isAdmin() ? `<button class="btn sm blue" data-nfc="${esc(l.nfc_payload)}">${icon("nfc")} Tulis Tag NFC</button>
            <button class="btn sm ghost" data-edit="${l.id}">${icon("edit")} Ubah</button>` : ""}</div></div>`).join("")}</div>`;
    UI.$$("[data-print]", el).forEach((b) => (b.onclick = () => {
      const l = locs.find((x) => x.id === +b.dataset.print);
      const w = window.open("", "_blank");
      w.document.write(`<html><head><title>QR ${esc(l.name)}</title></head><body style="font-family:Segoe UI,sans-serif;text-align:center;padding:30px">
        <div><img src="/img/logo-ptpn.jpg" height="80"> &nbsp; <img src="/img/logo-satpam.jpg" height="80"></div>
        <h1 style="color:#0f2a44">${esc(l.name)}</h1><p>Scan QR ini dengan aplikasi Absensi Satpam untuk absen</p>
        <img src="${API.withToken(`/api/admin/locations/${l.id}/qr`)}" style="width:420px" onload="setTimeout(()=>print(),300)">
        <p style="color:#777">${esc(App.settings.company_name || "")}</p></body></html>`);
      w.document.close();
    }));
    UI.$$("[data-nfc]", el).forEach((b) => (b.onclick = async () => {
      UI.toast("Tempelkan tag NFC ke bagian belakang HP…", "info", 8000);
      try { await NFC.write(b.dataset.nfc); UI.toast("Tag NFC berhasil ditulis", "success"); }
      catch (e) { UI.toast(e.message, "error", 7000); }
    }));
    const form = (l) => {
      const m = UI.modal(l ? "Ubah Lokasi" : "Tambah Lokasi", `<form>
        <div id="map"></div>
        <label class="field"><span>Nama lokasi / pos</span><input name="name" required value="${esc(l?.name || "")}"></label>
        <label class="field"><span>Alamat</span><input name="address" value="${esc(l?.address || "")}"></label>
        <div class="grid grid-3"><label class="field"><span>Latitude</span><input name="lat" required value="${l?.lat ?? ""}"></label>
        <label class="field"><span>Longitude</span><input name="lng" required value="${l?.lng ?? ""}"></label>
        <label class="field"><span>Radius (m)</span><input name="radius_m" type="number" min="10" max="5000" required value="${l?.radius_m ?? 100}"></label></div>
        <button type="button" class="btn ghost block" data-here>${icon("pin")} Gunakan lokasi saya saat ini</button>
        ${l ? `<div class="switch"><div><b>Aktif</b></div><input type="checkbox" name="active" ${l.active ? "checked" : ""}></div>
        <div class="switch"><div><b>Buat ulang kode QR & NFC</b><small>Kode lama tidak berlaku lagi</small></div><input type="checkbox" name="regenerate_codes"></div>` : ""}
        <button class="btn block" type="submit" style="margin-top:12px">${icon("check")} Simpan</button></form>`);
      const f = m.el.querySelector("form");
      let map, marker, circle;
      const sync = () => {
        if (!map) return;
        const lat = +f.lat.value, lng = +f.lng.value;
        if (!isFinite(lat) || !isFinite(lng) || (!lat && !lng)) return;
        marker.setLatLng([lat, lng]); circle.setLatLng([lat, lng]).setRadius(+f.radius_m.value || 100);
        map.setView([lat, lng]);
      };
      loadLeaflet().then(() => {
        const c = [l?.lat ?? -2.5, l?.lng ?? 118];
        map = L.map(m.el.querySelector("#map")).setView(c, l ? 17 : 5);
        L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "© OpenStreetMap" }).addTo(map);
        marker = L.marker(c, { draggable: true }).addTo(map);
        circle = L.circle(c, { radius: l?.radius_m || 100, color: "#2db24a" }).addTo(map);
        marker.on("dragend", () => { const p = marker.getLatLng(); f.lat.value = p.lat.toFixed(7); f.lng.value = p.lng.toFixed(7); sync(); });
        map.on("click", (e) => { f.lat.value = e.latlng.lat.toFixed(7); f.lng.value = e.latlng.lng.toFixed(7); sync(); });
        setTimeout(() => map.invalidateSize(), 250);
      }).catch(() => (m.el.querySelector("#map").outerHTML = `<div class="banner warn">${icon("alert")}Peta tidak tersedia (offline). Isi koordinat manual.</div>`));
      ["lat", "lng", "radius_m"].forEach((n) => f[n].addEventListener("change", sync));
      f.querySelector("[data-here]").onclick = (e) => UI.busy(e.currentTarget, async () => {
        try { const p = await Geo.sample(3); f.lat.value = p.lat.toFixed(7); f.lng.value = p.lng.toFixed(7); sync(); map && map.setZoom(18); }
        catch (err) { UI.toast(err.message, "error"); }
      });
      f.onsubmit = async (e) => {
        e.preventDefault();
        const d = UI.formData(f);
        d.regenerate_codes = d.regenerate_codes === "1";
        try { l ? await API.put(`/api/admin/locations/${l.id}`, d) : await API.post("/api/admin/locations", d); m.close(); UI.toast("Lokasi disimpan", "success"); App.route(); }
        catch (err) { UI.toast(err.message, "error"); }
      };
    };
    const add = UI.$("#add");
    if (add) add.onclick = () => form(null);
    UI.$$("[data-edit]", el).forEach((b) => (b.onclick = () => form(locs.find((x) => x.id === +b.dataset.edit))));
  };

  function loadLeaflet() {
    if (window.L) return Promise.resolve();
    return new Promise((resolve, reject) => {
      const css = document.createElement("link");
      css.rel = "stylesheet"; css.href = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.css";
      document.head.appendChild(css);
      const s = document.createElement("script");
      s.src = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js";
      s.onload = resolve; s.onerror = reject;
      document.head.appendChild(s);
    });
  }

  // QR dinamis: kode berganti tiap 30 detik, ditampilkan di tablet/monitor pos jaga (anti foto QR)
  V["qr-display"] = async (el, params) => {
    const id = params[0];
    const info = (await API.get(`/api/admin/locations/${id}/qr?format=json&dynamic=1`)).data;
    el.innerHTML = `<div class="card qr-display">
      <div class="row" style="justify-content:center;gap:12px;margin-bottom:10px"><div class="logo-badge" style="width:56px;height:56px"><img src="/img/logo-ptpn.jpg"></div>
        <div class="logo-badge" style="width:56px;height:56px"><img src="/img/logo-satpam.jpg"></div></div>
      <h2>${esc(info.name)}</h2><p class="muted">Pindai QR ini dengan aplikasi Absensi Satpam. Kode berganti otomatis.</p>
      <img id="qrImg" alt="QR dinamis"><div class="countdown"><i id="cd" style="width:100%"></i></div>
      <div style="font-size:32px;font-weight:800;margin-top:12px;color:var(--navy-800)" id="qrClock"></div>
      <button class="btn ghost" style="margin-top:12px" onclick="document.documentElement.requestFullscreen?.()">${icon("eye")} Layar Penuh</button></div>`;
    const refresh = () => (UI.$("#qrImg").src = API.withToken(`/api/admin/locations/${id}/qr?dynamic=1&t=${Date.now()}`));
    refresh();
    let last = -1;
    App._viewTimer = setInterval(() => {
      if (!UI.$("#qrImg")) return;
      const s = Math.floor(API.serverNow().getTime() / 1000);
      const w = Math.floor(s / 30);
      if (w !== last) { last = w; refresh(); }
      UI.$("#cd").style.width = `${((30 - (s % 30)) / 30) * 100}%`;
      UI.$("#qrClock").textContent = UI.time(API.serverNow().toISOString(), true) + " " + UI.TZ_LABEL;
    }, 1000);
  };

  // ================================================================== LAPORAN
  const REPORTS = { summary: "Rekap Kehadiran", attendance: "Detail Absensi Harian", late: "Keterlambatan", overtime: "Lembur", payroll: "Penggajian (Payroll)" };
  V.laporan = async (el, params) => {
    const kind = REPORTS[params[0]] ? params[0] : "summary";
    const month = params[1] || UI.ym();
    const r = (await API.get(`/api/reports/${kind}.json?month=${month}`)).data;
    const money = new Set(r.money_cols);
    el.innerHTML = `
      <div class="page-head"><div><h2>Laporan & Ekspor</h2><p>${esc(r.title)} — ${esc(r.month_label)}</p></div>
        <div class="row wrap"><select id="kind" style="width:auto">${Object.entries(REPORTS).map(([k, t]) => `<option value="${k}" ${k === kind ? "selected" : ""}>${t}</option>`).join("")}</select>
          <input type="month" id="mPick" value="${month}" style="width:auto">
          <button class="btn" data-x="xlsx">${icon("download")} Excel</button><button class="btn red" data-x="pdf">${icon("download")} PDF</button></div></div>
      <div class="card"><div class="table-wrap" style="max-height:70vh"><table><thead><tr>${r.columns.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
        <tbody>${r.rows.length ? r.rows.map((row) => `<tr ${row[1] === "TOTAL" ? 'style="font-weight:800"' : ""}>${row.map((v, i) => `<td class="${money.has(i) ? "num" : ""}">${money.has(i) && typeof v === "number" ? UI.rupiah(v) : esc(v)}</td>`).join("")}</tr>`).join("")
          : `<tr><td colspan="${r.columns.length}">${UI.empty("Tidak ada data", "file")}</td></tr>`}</tbody></table></div></div>`;
    UI.$("#kind").onchange = (e) => (location.hash = `#/laporan/${e.target.value}/${month}`);
    UI.$("#mPick").onchange = (e) => (location.hash = `#/laporan/${kind}/${e.target.value}`);
    UI.$$("[data-x]", el).forEach((b) => (b.onclick = () => UI.download(`/api/reports/${kind}.${b.dataset.x}?month=${month}`)));
  };

  // ================================================================== PAYROLL
  V.payroll = async (el, params) => {
    const month = params[0] || UI.ym();
    const [data, settings] = await Promise.all([
      API.get(`/api/payroll?month=${month}`).then((r) => r.data),
      isAdmin() ? API.get("/api/admin/settings").then((r) => r.data) : Promise.resolve(null)]);
    const tot = data.reduce((a, p) => ({ base: a.base + p.base_salary, ot: a.ot + p.overtime_pay, ded: a.ded + p.late_deduction + p.alpha_deduction, net: a.net + p.net_salary }), { base: 0, ot: 0, ded: 0, net: 0 });
    el.innerHTML = `
      <div class="page-head"><div><h2>Integrasi Payroll</h2><p>Perhitungan otomatis dari data absensi — ${UI.monthLabel(month)}</p></div>
        <div class="row"><input type="month" id="mPick" value="${month}" style="width:auto">
        <button class="btn" id="xl">${icon("download")} Excel</button><button class="btn red" id="pdf">${icon("download")} PDF</button></div></div>
      <div class="grid grid-4">
        ${stat("c-blue", "wallet", "Total Gaji Pokok", UI.rupiah(tot.base).replace("Rp ", ""), "Rupiah")}
        ${stat("c-green", "timer", "Upah Lembur", UI.rupiah(tot.ot).replace("Rp ", ""), "Kepmenaker 102/2004")}
        ${stat("c-red", "alert", "Potongan", UI.rupiah(tot.ded).replace("Rp ", ""), "telat + alpha")}
        ${stat("c-gold", "briefcase", "Total Gaji Bersih", UI.rupiah(tot.net).replace("Rp ", ""), `${data.length} pegawai`)}
      </div>
      <div class="card" style="margin-top:14px"><div class="table-wrap"><table><thead><tr><th>Pegawai</th><th class="num">Gaji Pokok</th><th class="num">Hadir</th><th class="num">Telat</th><th class="num">Alpha</th>
        <th class="num">Lembur</th><th class="num">Upah Lembur</th><th class="num">Pot. Telat</th><th class="num">Pot. Alpha</th><th class="num">Gaji Bersih</th></tr></thead>
        <tbody>${data.map((p) => `<tr><td><b>${esc(p.name)}</b><br><small>${esc(p.nip)}</small></td><td class="num">${UI.rupiah(p.base_salary)}</td><td class="num">${p.hadir}</td>
          <td class="num">${p.late_minutes} mnt</td><td class="num">${p.alpha}</td><td class="num">${UI.mins(p.overtime_minutes)}</td><td class="num">${UI.rupiah(p.overtime_pay)}</td>
          <td class="num">${UI.rupiah(p.late_deduction)}</td><td class="num">${UI.rupiah(p.alpha_deduction)}</td><td class="num"><b>${UI.rupiah(p.net_salary)}</b></td></tr>`).join("")}</tbody></table></div>
        <small style="display:block;margin-top:10px">Upah lembur/jam = 1/173 × gaji pokok. Hari kerja: jam ke-1 ×1,5, berikutnya ×2. Hari libur: 8 jam pertama ×2, jam ke-9 ×3, jam ke-10+ ×4. Hanya lembur yang disetujui yang dibayar.</small></div>
      ${settings ? `<div class="card"><div class="card-head"><h3>Parameter Payroll</h3></div><form id="pf" class="grid grid-2">
        <label class="field"><span>Potongan telat per menit (Rp)</span><input type="number" name="late_deduction_per_minute" value="${esc(settings.late_deduction_per_minute)}"></label>
        <label class="field"><span>Hari kerja per bulan (pembagi potongan alpha)</span><input type="number" name="work_days_per_month" value="${esc(settings.work_days_per_month)}"></label>
        <button class="btn navy" type="submit">${icon("check")} Simpan Parameter</button></form></div>` : ""}`;
    UI.$("#mPick").onchange = (e) => (location.hash = `#/payroll/${e.target.value}`);
    UI.$("#xl").onclick = () => UI.download(`/api/reports/payroll.xlsx?month=${month}`);
    UI.$("#pdf").onclick = () => UI.download(`/api/reports/payroll.pdf?month=${month}`);
    const pf = UI.$("#pf");
    if (pf) pf.onsubmit = async (e) => { e.preventDefault(); await API.put("/api/admin/settings", UI.formData(pf)); UI.toast("Parameter disimpan", "success"); App.route(); };
  };

  // ================================================================== PENGUMUMAN
  V.pengumuman = async (el) => {
    const list = (await API.get("/api/announcements")).data;
    el.innerHTML = `<div class="page-head"><div><h2>Pengumuman</h2><p>Kirim informasi ke seluruh ${App.user.role === "atasan" ? "anggota tim" : "pegawai"} (notifikasi)</p></div></div>
      <div class="grid grid-auto">
        <div class="card"><div class="card-head"><h3>Buat Pengumuman</h3></div><form id="aForm">
          <label class="field"><span>Judul</span><input name="title" required></label>
          <label class="field"><span>Isi</span><textarea name="body" required></textarea></label>
          <button class="btn block" type="submit">${icon("megaphone")} Kirim</button></form></div>
        <div class="card"><div class="card-head"><h3>Riwayat</h3></div><div class="list">${list.length ? list.map((a) => `
          <div class="list-item" style="align-items:flex-start"><div class="meta"><b>${esc(a.title)}</b><small style="white-space:normal">${esc(a.body)}</small><small>${esc(a.author || "")} · ${UI.dateTime(a.created_at)}</small></div>
          ${isAdmin() ? `<button class="btn sm ghost" data-del="${a.id}">${icon("trash")}</button>` : ""}</div>`).join("") : UI.empty("Belum ada pengumuman", "megaphone")}</div></div></div>`;
    UI.$("#aForm").onsubmit = async (e) => {
      e.preventDefault();
      await UI.busy(e.target.querySelector("button"), async () => {
        try { await API.post("/api/admin/announcements", UI.formData(e.target)); UI.toast("Pengumuman terkirim", "success"); App.route(); }
        catch (err) { UI.toast(err.message, "error"); }
      });
    };
    UI.$$("[data-del]", el).forEach((b) => (b.onclick = async () => {
      if (!(await UI.confirm("Hapus", "Hapus pengumuman ini?", { danger: true }))) return;
      await API.del(`/api/admin/announcements/${b.dataset.del}`); App.route();
    }));
  };

  // ================================================================== AUDIT LOG
  V.audit = async (el, params) => {
    const page = +(params[0] || 1);
    const q = decodeURIComponent(params[1] || "");
    const r = await API.get(`/api/admin/audit?page=${page}&q=${encodeURIComponent(q)}`);
    const short = (s) => { if (!s) return ""; const t = s.length > 160 ? s.slice(0, 160) + "…" : s; return esc(t); };
    el.innerHTML = `<div class="page-head"><div><h2>Audit Log</h2><p>Jejak seluruh perubahan data: siapa, apa, dan kapan</p></div>
      <form id="sf" class="row"><input name="q" placeholder="Cari aksi / pengguna / data…" value="${esc(q)}"><button class="btn navy">${icon("search")}</button></form></div>
      <div class="card"><div class="table-wrap"><table><thead><tr><th>Waktu</th><th>Pengguna</th><th>Aksi</th><th>Data</th><th>Sebelum</th><th>Sesudah</th><th>IP</th></tr></thead>
      <tbody>${r.data.map((a) => `<tr><td style="white-space:nowrap">${UI.dateTime(a.created_at)}</td><td>${esc(a.user_name || "Sistem")}<br><small>${esc(a.user_nip || "")}</small></td>
        <td><span class="chip ${/gagal|ditolak|hapus|reset|fake|lain/.test(a.action) ? "red" : /login|logout/.test(a.action) ? "gray" : "blue"}">${esc(a.action)}</span></td>
        <td>${esc(a.entity)}${a.entity_id ? ` #${esc(a.entity_id)}` : ""}</td>
        <td><div class="code" style="max-width:260px">${short(a.before) || "-"}</div></td><td><div class="code" style="max-width:260px">${short(a.after) || "-"}</div></td>
        <td><small>${esc(a.ip || "")}</small></td></tr>`).join("")}</tbody></table></div>
      <div class="row" style="justify-content:center;margin-top:12px">
        <button class="btn sm ghost" ${page <= 1 ? "disabled" : ""} data-p="${page - 1}">‹ Sebelumnya</button><span class="muted">Hal. ${page}</span>
        <button class="btn sm ghost" ${r.data.length < 50 ? "disabled" : ""} data-p="${page + 1}">Berikutnya ›</button></div></div>`;
    UI.$("#sf").onsubmit = (e) => { e.preventDefault(); location.hash = `#/audit/1/${encodeURIComponent(e.target.q.value)}`; };
    UI.$$("[data-p]", el).forEach((b) => (b.onclick = () => (location.hash = `#/audit/${b.dataset.p}/${encodeURIComponent(q)}`)));
  };

  // ================================================================== PENGATURAN
  V.pengaturan = async (el) => {
    const s = (await API.get("/api/admin/settings")).data;
    const sw = (k, t, d) => `<div class="switch"><div><b>${t}</b><small>${d}</small></div><input type="checkbox" name="${k}" ${s[k] === "1" ? "checked" : ""}></div>`;
    el.innerHTML = `<div class="page-head"><div><h2>Pengaturan Sistem</h2><p>Kebijakan verifikasi, keamanan, dan integrasi</p></div></div>
      <form id="sf"><div class="grid grid-auto">
        <div class="card"><div class="card-head"><h3>Identitas</h3></div>
          <label class="field"><span>Nama perusahaan</span><input name="company_name" value="${esc(s.company_name)}"></label>
          <label class="field"><span>Nama unit</span><input name="unit_name" value="${esc(s.unit_name)}"></label></div>
        <div class="card"><div class="card-head"><h3>Metode Verifikasi Kehadiran</h3></div>
          ${sw("require_geofence", "GPS & Geofencing", "Absen hanya di dalam radius lokasi")}
          ${sw("require_selfie", "Wajib selfie", "Foto wajah setiap absen + liveness")}
          ${sw("require_face_detect", "Tolak jika wajah tidak terdeteksi", "Bila nonaktif, absen tetap diterima dan ditandai di Data Absensi. Aktifkan hanya jika perlu — dapat menolak satpam bertopi/helm atau saat cahaya redup")}
          ${sw("require_qr", "Wajib scan QR / tap NFC", "Pegawai harus memindai kode di pos jaga")}
          ${sw("require_biometric", "Wajib sidik jari / Face ID HP", "Verifikasi biometrik perangkat (WebAuthn)")}</div>
        <div class="card"><div class="card-head"><h3>Keamanan</h3></div>
          ${sw("block_suspicious_gps", "Blokir fake GPS", "Tolak absen jika lokasi terindikasi palsu")}
          ${sw("device_binding", "Satu akun satu HP", "Cegah titip absen dengan perangkat lain")}</div>
        <div class="card"><div class="card-head"><h3>Aturan Waktu</h3></div>
          <label class="field"><span>Boleh absen masuk lebih awal (menit sebelum shift)</span><input type="number" name="early_clock_in_minutes" value="${esc(s.early_clock_in_minutes)}"></label>
          <label class="field"><span>Minimal lembur terdeteksi (menit)</span><input type="number" name="overtime_min_minutes" value="${esc(s.overtime_min_minutes)}"></label>
          <label class="field"><span>Pengingat absen (menit sebelum shift)</span><input type="number" name="reminder_minutes_before" value="${esc(s.reminder_minutes_before)}"></label></div>
        <div class="card"><div class="card-head"><h3>Integrasi Mesin Fingerprint</h3></div>
          <p class="muted" style="margin-top:0;font-size:13px">Mesin sidik jari (via middleware/ADMS) mengirim data ke endpoint berikut:</p>
          <div class="code">POST ${location.origin}/api/integrations/fingerprint<br>Header: X-API-Key: ${esc(s.fingerprint_api_key)}<br>Body: {"nip":"SAT001","type":"auto","timestamp":"2026-12-01T07:00:00+08:00"}</div>
          <button type="button" class="btn sm ghost" id="regen" style="margin-top:10px">${icon("key")} Buat ulang API key</button></div>
      </div><button class="btn block" type="submit" style="margin-top:16px;padding:15px">${icon("check")} Simpan Pengaturan</button></form>`;
    UI.$("#sf").onsubmit = async (e) => {
      e.preventDefault();
      await UI.busy(e.target.querySelector("[type=submit]"), async () => {
        try { await API.put("/api/admin/settings", UI.formData(e.target)); await App.loadMe(); UI.toast("Pengaturan disimpan", "success"); }
        catch (err) { UI.toast(err.message, "error"); }
      });
    };
    UI.$("#regen").onclick = async () => {
      if (!(await UI.confirm("Buat ulang API key", "Mesin fingerprint harus dikonfigurasi ulang dengan key baru.", { danger: true }))) return;
      await API.put("/api/admin/settings", { regenerate_fingerprint_key: true }); App.route();
    };
  };
})();
