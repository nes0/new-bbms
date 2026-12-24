// The members' site's service worker (apps/core/pwa.py). It caches no pages: each comes from the server as usual.
// It keeps one plain page to show when the site can't be reached.
const CACHE = "bbms-offline-{{ version }}";
const OFFLINE = "{{ offline_url }}";

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.add(new Request(OFFLINE, { cache: "reload" }))));
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    for (const name of await caches.keys()) {
      if (name !== CACHE) await caches.delete(name);
    }
    if (self.registration.navigationPreload) await self.registration.navigationPreload.enable();
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", (event) => {
  if (event.request.mode !== "navigate") return; // everything but whole pages: the browser as usual
  event.respondWith((async () => {
    try {
      return (await event.preloadResponse) || (await fetch(event.request));
    } catch (error) {
      return (await caches.match(OFFLINE)) || Response.error();
    }
  })());
});
