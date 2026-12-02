/* Service worker: cache app shell agar aplikasi tetap terbuka tanpa internet (mode offline). */
const CACHE = "absensi-satpam-v2";
const SHELL = [
  "/", "/index.html", "/css/app.css", "/manifest.webmanifest",
  "/js/icons.js", "/js/api.js", "/js/offline.js", "/js/ui.js", "/js/capture.js",
  "/js/views-employee.js", "/js/views-admin.js", "/js/app.js", "/vendor/jsQR.js",
  "/img/logo-ptpn.jpg", "/img/logo-satpam.jpg", "/img/icon-192.png", "/img/icon-512.png", "/img/favicon.png",
];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin) return;
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/uploads/")) return;
  // network-first agar pembaruan langsung terpakai, fallback ke cache saat offline
  e.respondWith(
    fetch(e.request)
      .then((res) => {
        if (res.ok) caches.open(CACHE).then((c) => c.put(e.request, res.clone()));
        return res;
      })
      .catch(() => caches.match(e.request).then((r) => r || caches.match("/index.html")))
  );
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  e.waitUntil(
    self.clients.matchAll({ type: "window" }).then((list) => {
      for (const c of list) if ("focus" in c) return c.focus();
      return self.clients.openWindow(e.notification.data?.url || "/");
    })
  );
});

self.addEventListener("message", (e) => {
  if (e.data?.type === "notify") {
    self.registration.showNotification(e.data.title, {
      body: e.data.body, icon: "/img/icon-192.png", badge: "/img/icon-192.png",
      tag: e.data.tag, data: { url: e.data.url || "/#/notifikasi" }, vibrate: [120, 60, 120],
    });
  }
});
