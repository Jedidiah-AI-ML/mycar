// Service worker for the AutoCare push test page: shows each push as a system notification.
self.addEventListener("push", (event) => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch { data = { title: "AutoCare", body: event.data.text() }; }
  event.waitUntil(self.registration.showNotification(data.title || "AutoCare", {
    body: data.body || "",
    tag: data.alert_id ? "alert-" + data.alert_id : "autocare",
    data: { url: data.url || "/" },
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil(clients.openWindow(event.notification.data.url));
});
