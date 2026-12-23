// Service worker del panel del Observatorio de Turismo Sostenible de Puerto Williams.
// Red primero: siempre muestra lo más reciente y, sin señal, abre la última versión guardada.
const CACHE = 'observatorio-pw-v2';
const BASE = ['./', 'index.html', 'maplibre-gl.js', 'maplibre-gl.css', 'manifest.webmanifest', 'icono-192.png', 'icono-512.png'];
self.addEventListener('install', (e) => { e.waitUntil(caches.open(CACHE).then((c) => c.addAll(BASE)).then(() => self.skipWaiting())); });
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k.startsWith('observatorio-pw-') && k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', (e) => {
  const u = new URL(e.request.url);
  // solo el panel principal y sus datos; los paneles de las subcarpetas y los servicios externos van directo a la red
  if (e.request.method !== 'GET' || u.origin !== location.origin) return;
  const ruta = u.pathname.replace(/^.*?\/paneles\//, '');
  if (/^(empresas|buenas-practicas)\//.test(ruta)) return;
  e.respondWith(fetch(e.request).then((r) => {
    if (r.ok) { const copia = r.clone(); caches.open(CACHE).then((c) => c.put(e.request, copia)); }
    return r;
  }).catch(() => caches.match(e.request, { ignoreSearch: true }).then((r) => r || caches.match('index.html'))));
});
