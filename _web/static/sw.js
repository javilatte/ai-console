'use strict';
// Service worker: only receives pushes and handles taps on them. It caches nothing and never touches a request,
// so the session and the API behave exactly as without it.

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));

// Some Chrome versions on Android only offer "Install app" when the worker has a fetch handler. It does nothing:
// without respondWith() every request goes to the network exactly as if the worker did not exist.
self.addEventListener('fetch', () => {});

self.addEventListener('push', (e) => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch (_) { /* a push without text */ }
  e.waitUntil((async () => {
    const wins = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    // somebody is looking at the app right now: no banner, the page refreshes itself
    // (the test button always shows its banner: it exists to prove the banner works)
    if (d.kind !== 'test' && wins.some((w) => w.focused && w.visibilityState === 'visible')) {
      wins.forEach((w) => w.postMessage({ push: d }));
      return;
    }
    await self.registration.showNotification(d.title || 'AI Console', {
      body: d.body || '', tag: d.tag || undefined, renotify: !!d.tag, icon: 'icon-192.png', badge: 'icon-192.png', data: { url: d.url || '/' },
    });
  })());
});

self.addEventListener('notificationclick', (e) => {
  e.notification.close();
  const url = (e.notification.data && e.notification.data.url) || '/';
  e.waitUntil((async () => {
    const wins = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    if (wins.length) {
      await wins[0].focus();
      wins[0].postMessage({ open: url });
    } else {
      await self.clients.openWindow(url);
    }
  })());
});
