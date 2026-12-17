// Notification delivery only. Leave all page and API requests to the browser.
self.addEventListener("push", (event) => {
  const { title, body, tag, url } = event.data?.json() ?? {};
  event.waitUntil(
    self.registration.showNotification(title || "달빛신호등", {
      body,
      tag,
      data: { url },
      icon: "/icon-192.png",
      badge: "/badge.png",
    }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil(openNotification(event.notification.data?.url));
});

async function openNotification(path) {
  const url = new URL(path || "/", self.location.origin);
  if (url.origin !== self.location.origin) return;
  const windows = await self.clients.matchAll({
    type: "window",
    includeUncontrolled: true,
  });
  const tab =
    windows.find((w) => w.url === url.href) ??
    windows.find((w) => w.frameType === "top-level") ??
    windows[0];
  if (tab) {
    try {
      const next = tab.url === url.href ? tab : await tab.navigate(url.href);
      if (next) return next.focus();
    } catch {
      // The tab may have closed since matchAll().
    }
  }
  return self.clients.openWindow(url.href);
}
