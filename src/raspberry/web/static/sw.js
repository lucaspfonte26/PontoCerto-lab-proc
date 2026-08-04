/*
  Service worker do PontoCerto.

  Guarda apenas a casca da aplicacao (HTML, CSS, JS). As rotas de /api/ passam
  direto para a rede, sempre: servir telemetria de cache mostraria uma
  temperatura velha como se fosse atual, que e exatamente o erro que o resto do
  sistema trabalha para nao cometer.

  O ganho pratico e no arranque - o Android costuma sair da rede da central para
  os dados moveis quando percebe que nao ha internet. Com a casca em cache, a
  tela ainda abre e diz "central inacessivel" em vez de ficar em branco.
*/
'use strict';

var CACHE = 'pontocerto-v1';
var CASCA = ['index.html', 'style.css', 'app.js', 'manifest.json'];

self.addEventListener('install', function (evento) {
  evento.waitUntil(
    caches.open(CACHE).then(function (cache) {
      return cache.addAll(CASCA);
    }).then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener('activate', function (evento) {
  evento.waitUntil(
    caches.keys().then(function (nomes) {
      return Promise.all(nomes.map(function (nome) {
        return nome === CACHE ? null : caches.delete(nome);
      }));
    }).then(function () { return self.clients.claim(); })
  );
});

self.addEventListener('fetch', function (evento) {
  var url = new URL(evento.request.url);

  if (url.pathname.indexOf('/api/') !== -1) {
    return; // telemetria nunca vem do cache
  }

  evento.respondWith(
    caches.match(evento.request).then(function (guardado) {
      return guardado || fetch(evento.request);
    })
  );
});
