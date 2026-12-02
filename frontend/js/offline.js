/* Mode offline: antrean absen di IndexedDB, disinkronkan otomatis saat koneksi kembali. */
(function () {
  const DB_NAME = "absensi-offline", STORE = "queue";

  function open() {
    return new Promise((resolve, reject) => {
      const req = indexedDB.open(DB_NAME, 1);
      req.onupgradeneeded = () => req.result.createObjectStore(STORE, { keyPath: "id", autoIncrement: true });
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
  }

  async function tx(mode, fn) {
    const db = await open();
    return new Promise((resolve, reject) => {
      const t = db.transaction(STORE, mode);
      const out = fn(t.objectStore(STORE));
      t.oncomplete = () => resolve(out && out.result !== undefined ? out.result : out);
      t.onerror = () => reject(t.error);
    });
  }

  let syncing = false;
  const Offline = {
    async enqueue(payload) {
      const item = { payload, captured_at: Date.now(), user: (window.App && App.user && App.user.id) || null };
      await tx("readwrite", (s) => s.add(item));
      window.dispatchEvent(new Event("offline:changed"));
    },
    async list() { return (await tx("readonly", (s) => s.getAll())) || []; },
    async remove(id) { await tx("readwrite", (s) => s.delete(id)); },
    async count() { return (await this.list()).length; },

    async sync() {
      if (syncing || !navigator.onLine || !API.token) return { synced: 0 };
      syncing = true;
      let synced = 0;
      const failed = [];
      try {
        for (const item of await this.list()) {
          const body = Object.assign({}, item.payload, {
            offline: { captured_at: item.captured_at, device_now: Date.now() },
          });
          try {
            const r = await API.post("/api/attendance/clock", body);
            await this.remove(item.id);
            synced++;
            UI.toast(`Absen offline tersinkron: ${r.data.message}`, "success");
          } catch (e) {
            if (e.code === "offline" || e.status === 0) break;
            await this.remove(item.id);
            failed.push(e.message);
          }
        }
      } finally {
        syncing = false;
        window.dispatchEvent(new Event("offline:changed"));
      }
      failed.forEach((m) => UI.toast(`Absen offline ditolak server: ${m}`, "error", 7000));
      return { synced, failed };
    },

    cache(key, value) {
      try { localStorage.setItem("absensi.cache." + key, JSON.stringify(value)); } catch (_) { /* penuh */ }
    },
    cached(key) {
      try { return JSON.parse(localStorage.getItem("absensi.cache." + key)); } catch (_) { return null; }
    },
  };

  window.addEventListener("online", () => { Offline.sync(); window.dispatchEvent(new Event("offline:changed")); });
  window.addEventListener("offline", () => window.dispatchEvent(new Event("offline:changed")));
  setInterval(() => Offline.sync(), 60000);
  window.Offline = Offline;
})();
