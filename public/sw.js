/* NoticeLens Service Worker – Browser Reminder Notifications */
self.addEventListener("install", (event) => {
    self.skipWaiting();
});

self.addEventListener("activate", (event) => {
    event.waitUntil(self.clients.claim());
});

self.addEventListener("message", (event) => {
    const data = event.data || {};
    if (data.type === "SHOW_REMINDER" && self.registration) {
        const title = data.title || "NoticeLens Deadline Reminder";
        const body = data.body || "You have an approaching notice deadline.";
        const url = data.url || "/student/reminders";
        event.waitUntil(
            self.registration.showNotification(title, {
                body: body,
                tag: data.tag || "noticelens-reminder",
                data: { url: url },
                requireInteraction: false
            })
        );
    }
});

self.addEventListener("notificationclick", (event) => {
    event.notification.close();
    const targetUrl = (event.notification.data && event.notification.data.url) || "/student/reminders";
    event.waitUntil(
        self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clientList) => {
            for (const client of clientList) {
                if ("focus" in client) {
                    client.navigate(targetUrl);
                    return client.focus();
                }
            }
            if (self.clients.openWindow) {
                return self.clients.openWindow(targetUrl);
            }
        })
    );
});
