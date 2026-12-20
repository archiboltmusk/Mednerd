const CACHE_NAME = 'mednerd-v7-cache';
const STATIC_ASSETS = [
  './',
  './index.html',
  './college.html',
  './manifest.json',
  './assets/icon-192.png',
  './assets/icon-512.png',
  './data/seats.json',
  './data/notices.json',
  './data/live/2026/meta.json',
  './data/live/2026/vacancies_summary.json',
];
const LIVE_JSON_PATHS = [
  '/data/live/2026/closing_ranks.json',
  '/data/live/2026/meta.json',
  '/data/live/2026/vacancies_summary.json',
  '/data/quarantine/quarantine_report.json',
];
// Skip caching huge raw JSON payloads (>5MB) to avoid mobile Cache Storage eviction
const SKIP_CACHE_PATHS = ['/data/live/2026/vacancies.json'];

function normalizedCacheKey(request) {
  const url = new URL(request.url);
  if (url.pathname.endsWith('.json')) {
    url.search = '';
    return new Request(url.toString(), { method: 'GET' });
  }
  return request;
}

self.addEventListener('install', event => {
  event.waitUntil(
    caches.open(CACHE_NAME).then(cache => cache.addAll(STATIC_ASSETS)).catch(() => {})
  );
  self.skipWaiting();
});

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys().then(keys =>
      Promise.all(keys.filter(k => k !== CACHE_NAME).map(k => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener('fetch', event => {
  if (event.request.method !== 'GET') return;
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;

  if (SKIP_CACHE_PATHS.some(p => url.pathname.endsWith(p))) {
    event.respondWith(fetch(event.request));
    return;
  }

  const isLiveJson = LIVE_JSON_PATHS.some(p => url.pathname.endsWith(p)) || url.pathname.endsWith('.json');
  const key = normalizedCacheKey(event.request);

  if (isLiveJson) {
    // Stale-while-revalidate without query-string cache leaks
    event.respondWith(
      caches.open(CACHE_NAME).then(async cache => {
        const cached = await cache.match(key);
        const networkPromise = fetch(event.request)
          .then(res => {
            if (res && res.ok) {
              cache.put(key, res.clone()).catch(() => {});
            }
            return res;
          })
          .catch(() => null);
        return cached || (await networkPromise) || new Response('{"records":[]}', {
          status: 503,
          headers: { 'Content-Type': 'application/json' },
        });
      })
    );
    return;
  }

  // Network-first for HTML/assets, caching only valid 2xx responses
  event.respondWith(
    fetch(event.request)
      .then(res => {
        if (res && res.ok) {
          const clone = res.clone();
          caches.open(CACHE_NAME).then(cache => cache.put(key, clone)).catch(() => {});
        }
        return res;
      })
      .catch(() => caches.match(key))
  );
});
