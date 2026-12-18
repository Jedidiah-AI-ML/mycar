// AutoCare service worker. Step 2: push notifications. Step 6 adds the offline
// "last seen" cache. Plain JS on purpose: it's served as-is from /sw.js, never cached
// by the browser (see next.config.ts), so an update reaches everyone on the next visit.

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

// Payload from the API (app/services/notify): {title, body, url, alert_id?}.
self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch {
    data = { title: "AutoCare", body: event.data ? event.data.text() : "" };
  }
  event.waitUntil(
    self.registration.showNotification(data.title || "AutoCare", {
      body: data.body || "",
      icon: "/icon-192.png",
      badge: "/icon-192.png",
      tag: data.alert_id ? "alert-" + data.alert_id : "autocare",
      data: { url: typeof data.url === "string" && data.url.startsWith("/") ? data.url : "/garage" },
    }),
  );
});

// Focus an open AutoCare window if there is one, else open a new one.
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = new URL(event.notification.data.url, self.location.origin).href;
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((wins) => {
      for (const w of wins) {
        if (w.url.startsWith(self.location.origin) && "focus" in w) {
          w.navigate(url);
          return w.focus();
        }
      }
      return self.clients.openWindow(url);
    }),
  );
});
