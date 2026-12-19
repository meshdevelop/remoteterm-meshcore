/* Service worker for Web Push notifications. Only registered while this browser
   has a push subscription (see usePushSubscription.ts). */

self.addEventListener("install", () => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

// Deliberately no "fetch" handler, not even a no-op one. With one, page loads
// go through the service worker, and with HTTP Basic auth enabled a browser
// restart then shows the bare 401 body ({"detail": "Unauthorized"}) instead of
// the login dialog, so saved credentials are never offered either (seen in
// Safari; Firefox has the same issue). Push and notification clicks don't need
// it, and browsers no longer require it for installing the app.

self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch {
    data = { title: "New message", body: event.data?.text() || "" };
  }

  const title = data.title || "New message";
  const options = {
    body: data.body || "",
    icon: "./favicon-256x256.png",
    badge: "./favicon-96x96.png",
    tag: data.tag || "meshcore-push",
    data: { url_hash: data.url_hash || "" },
  };

  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const urlHash = event.notification.data?.url_hash || "";
  // Use the SW registration scope as the base URL so subpath deployments
  // (e.g. archworks.co/meshcore/) navigate correctly.
  const base = self.registration.scope;

  event.waitUntil(
    clients
      .matchAll({ type: "window", includeUncontrolled: true })
      .then((windowClients) => {
        // Focus an existing tab if one is open
        for (const client of windowClients) {
          if (client.url.startsWith(base)) {
            client.focus();
            if (urlHash) {
              client.navigate(base + urlHash);
            }
            return;
          }
        }
        // Otherwise open a new tab
        return clients.openWindow(base + (urlHash || ""));
      })
  );
});
