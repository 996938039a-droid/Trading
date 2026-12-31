// Keeps the app's own files for offline opening. Data is never cached.
const CACHE = "shell-v1";
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/api/")) return;
  e.respondWith(
    fetch(e.request)
      .then((r) => {
        const copy = r.clone();
        caches.open(CACHE).then((c) => c.put(e.request, copy));
        return r;
      })
      .catch(() => caches.match(e.request).then((r) => r ?? caches.match("/"))),
  );
});

self.addEventListener("push", (e) => {
  const note = e.data ? e.data.json() : {};
  e.waitUntil(self.registration.showNotification(note.title ?? "Trading", { body: note.body ?? "", icon: "/icon.svg", data: note.url ?? "/" }));
});
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const url = new URL(e.notification.data, location.origin);
  if (url.origin !== location.origin) return;
  e.waitUntil(self.clients.openWindow(url.href));
});
