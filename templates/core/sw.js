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

// Notifications (apps/notifications/push.py): show each one; tapping it opens the page it's about.
self.addEventListener("push", (event) => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch (error) { data = { body: event.data && event.data.text() }; }
  event.waitUntil(self.registration.showNotification(data.title || "{{ site_name|escapejs }}", {
    body: data.body || "",
    icon: "{{ icon_url }}",
    tag: data.tag,
    data: { url: data.url || "/notifications/" },
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = new URL(event.notification.data && event.notification.data.url || "/notifications/", self.location.origin);
  if (url.origin !== self.location.origin) return;
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const client of windows) {
      if (new URL(client.url).origin === url.origin && "focus" in client) {
        await client.focus();
        return client.navigate(url.href).catch(() => self.clients.openWindow(url.href));
      }
    }
    return self.clients.openWindow(url.href);
  })());
});
