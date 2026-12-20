/* CroonQueue service worker: installable app shell + offline fallback.
 * Kept as plain ES5-compatible JavaScript so legacy TV browsers that support
 * service workers (Chromium 61+) can parse it.
 */
var CACHE_PREFIX = 'croonqueue-';
var CACHE_NAME = CACHE_PREFIX + 'shell-__BUILD_ID__';
var BUILD_PRECACHE_URLS = /* @__BUILD_PRECACHE__ */ [];
var PRECACHE_URLS = [
	'/',
	'/manifest.webmanifest',
	'/app-icon.png',
	'/app-mark.png',
	'/app-logo-light.png',
	'/legacy-polyfills.js',
	'/fonts/plus-jakarta-sans-latin-wght-normal-5.3.1.woff2',
	'/icons/icon-192.png',
	'/icons/icon-512.png',
	'/icons/icon-maskable-192.png',
	'/icons/icon-maskable-512.png',
	'/icons/apple-touch-icon.png'
].concat(BUILD_PRECACHE_URLS);

self.addEventListener('install', function (event) {
	event.waitUntil(
		caches
			.open(CACHE_NAME)
			.then(function (cache) {
				return Promise.all(
					PRECACHE_URLS.map(function (url) {
						var request = new Request(url, { cache: 'reload' });
						return fetch(request)
							.then(function (response) {
								if (response && response.ok && response.status === 200) {
									return cache.put(url, response);
								}
							})
							.catch(function () {
								// Ignore individual precache misses; runtime caching fills them later.
							});
					})
				);
			})
	);
});

self.addEventListener('activate', function (event) {
	event.waitUntil(
		caches
			.keys()
			.then(function (names) {
				return Promise.all(
					names.map(function (name) {
						if (name.indexOf(CACHE_PREFIX) === 0 && name !== CACHE_NAME) {
							return caches.delete(name);
						}
					})
				);
			})
			.then(function () {
				return self.clients.claim();
			})
	);
});

self.addEventListener('message', function (event) {
	if (event.data && event.data.type === 'SKIP_WAITING') {
		self.skipWaiting();
	}
});

function cacheResponse(request, response) {
	if (!response || !response.ok || response.status !== 200) return Promise.resolve();
	var copy = response.clone();
	return caches
		.open(CACHE_NAME)
		.then(function (cache) {
			return cache.put(request, copy);
		})
		.catch(function () {});
}

function handleNavigation(request) {
	return fetch(request)
		.then(function (response) {
			if (response && response.ok && response.status === 200) {
				// All SPA routes share the same shell; store it under "/" so any
				// offline route can boot from the cached app shell.
				return cacheResponse('/', response).then(function () {
					return response;
				});
			}
			return response;
		})
		.catch(function () {
			return caches
				.match(request)
				.then(function (cached) {
					return cached || caches.match('/', { ignoreSearch: true });
				})
				.then(function (shell) {
					if (shell) return shell;
					return new Response(
						'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>CroonQueue offline</title></head><body style="margin:0;display:flex;min-height:100vh;align-items:center;justify-content:center;background:#0a0514;color:#f8f4ff;font-family:Arial,Helvetica,sans-serif;text-align:center;padding:24px"><div><h1 style="font-size:22px;margin:0 0 10px">CroonQueue is offline</h1><p style="margin:0;color:#d8cff0">Reconnect to the internet to start or join a karaoke room.</p></div></body></html>',
						{ status: 503, headers: { 'Content-Type': 'text/html; charset=utf-8' } }
					);
				});
		});
}

function cacheFirst(request) {
	return caches.match(request).then(function (cached) {
		if (cached) return cached;
		return fetch(request).then(function (response) {
			return cacheResponse(request, response).then(function () {
				return response;
			});
		});
	});
}

function networkFirst(request) {
	return fetch(request)
		.then(function (response) {
			return cacheResponse(request, response).then(function () {
				return response;
			});
		})
		.catch(function () {
			return caches.match(request).then(function (cached) {
				return cached || Response.error();
			});
		});
}

self.addEventListener('fetch', function (event) {
	var request = event.request;
	if (request.method !== 'GET') return;
	if (request.headers.get('range')) return;

	var url;
	try {
		url = new URL(request.url);
	} catch (err) {
		return;
	}
	if (url.origin !== self.location.origin) return;

	var path = url.pathname;
	if (
		path === '/service-worker.js' ||
		path === '/health' ||
		path === '/tv' ||
		path === '/tv-check.html' ||
		path.indexOf('/tv/') === 0 ||
		path === '/api' ||
		path.indexOf('/api/') === 0 ||
		path === '/ws' ||
		path.indexOf('/ws/') === 0
	) {
		return;
	}

	if (request.mode === 'navigate') {
		event.respondWith(handleNavigation(request));
		return;
	}

	if (path.indexOf('/_app/immutable/') === 0 || path.indexOf('/fonts/') === 0) {
		event.respondWith(cacheFirst(request));
		return;
	}

	event.respondWith(networkFirst(request));
});
