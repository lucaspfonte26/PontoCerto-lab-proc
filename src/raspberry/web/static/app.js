/*
  PontoCerto - aplicacao do celular.

  Escrita sem framework e sem biblioteca de grafico de proposito: a central e o
  ponto de acesso da rede e nao tem internet, entao nenhum CDN e alcancavel. Uma
  tag de script apontando para fora deixaria a tela em branco exatamente na hora
  da demonstracao. O grafico e desenhado a mao no <canvas>.

  `tests/test_estaticos.py` recusa qualquer URL absoluta nesta pasta, inclusive
  dentro de comentario - regra sem excecao e mais dificil de furar por descuido.
*/
'use strict';

var PERIODO_MS = 1000;
var JANELA_S = 900;

var ROTULO_POSICAO = {
  SEM_DADOS: 'aguardando o no',
  OFFLINE: 'sem sinal do no',
  QUENTE_DEMAIS: 'quente demais',
  NO_PONTO: 'no ponto',
  GELADA_DEMAIS: 'gelada demais'
};

var CLASSE_POSICAO = {
  SEM_DADOS: 'sem',
  OFFLINE: 'sem',
  QUENTE_DEMAIS: 'quente',
  NO_PONTO: 'ponto',
  GELADA_DEMAIS: 'gelada'
};

var SETA_TENDENCIA = {
  ESFRIANDO: 'esfriando',
  ESQUENTANDO: 'esquentando',
  ESTAVEL: 'estavel'
};

var elementos = {};
var estadoAtual = null;
var historicoAtual = { pontos: [], agora: 0 };
var jaAvisouDoPonto = false;

function elemento(id) {
  return document.getElementById(id);
}

function formatarDuracao(segundos) {
  var total = Math.max(0, Math.round(segundos));
  if (total < 60) { return total + ' s'; }
  if (total < 3600) { return Math.round(total / 60) + ' min'; }
  var horas = Math.floor(total / 3600);
  var minutos = Math.round((total % 3600) / 60);
  return horas + ' h ' + minutos + ' min';
}

/* ------------------------------------------------------------------ estado */

function pintarEstado(estado) {
  estadoAtual = estado;
  var cartao = elementos.cartao;
  cartao.className = 'cartao leitura ' + (CLASSE_POSICAO[estado.posicao] || 'sem');

  var temperatura = estado.temperatura_c;
  elementos.temperatura.textContent =
    temperatura === null || temperatura === undefined ? '--.-' : temperatura.toFixed(1);

  var posicao = ROTULO_POSICAO[estado.posicao] || estado.posicao;
  if (estado.posicao !== 'SEM_DADOS' && estado.posicao !== 'OFFLINE') {
    posicao += ' · ' + (SETA_TENDENCIA[estado.tendencia] || '');
  }
  elementos.posicao.textContent = posicao;

  pintarPrevisao(estado);
  pintarDiagnostico(estado);
  pintarEnlace(estado);
  sincronizarPerfil(estado.faixa);
  avisarChegada(estado);
}

function pintarPrevisao(estado) {
  var estimativa = estado.estimativa || {};
  var texto = ' ';
  var nota = ' ';

  if (estado.posicao === 'NO_PONTO') {
    texto = 'pronta para beber';
  } else if (estado.posicao === 'SEM_DADOS' || estado.posicao === 'OFFLINE') {
    texto = ' ';
  } else if (estimativa.alcancavel === false) {
    texto = 'nao chega nessa faixa';
    nota = 'a bebida tende a temperatura ambiente';
  } else if (estimativa.segundos_restantes === null ||
             estimativa.segundos_restantes === undefined) {
    texto = 'calculando...';
    nota = 'juntando amostras para ajustar a curva';
  } else {
    texto = 'faltam ' + formatarDuracao(estimativa.segundos_restantes);
    // Mostrar a confianca e deliberado: a medicao e por contato, atraves da
    // parede da lata. Esconder a incerteza seria vender precisao que nao existe.
    nota = estimativa.confianca === 'BOA'
      ? 'ajuste da curva de resfriamento'
      : 'estimativa aproximada (extrapolacao linear)';
  }

  elementos.previsao.textContent = texto;
  elementos.confianca.textContent = nota;
}

function pintarDiagnostico(estado) {
  var enlace = estado.enlace || {};
  var estimativa = estado.estimativa || {};

  elementos.rssi.textContent =
    enlace.rssi_dbm === null || enlace.rssi_dbm === undefined
      ? '--' : enlace.rssi_dbm + ' dBm';

  elementos.perda.textContent =
    (enlace.perda_percentual || 0).toFixed(1) + ' % (' +
    (enlace.pacotes_perdidos || 0) + ' pacotes)';

  elementos.idade.textContent =
    enlace.segundos_desde_ultima === null || enlace.segundos_desde_ultima === undefined
      ? '--' : 'ha ' + formatarDuracao(enlace.segundos_desde_ultima);

  // Os dois so coincidem em operacao normal. Enquanto o no despeja um buffer
  // represado, ele falou agora e entregou medicao de meia hora atras.
  elementos.contato.textContent =
    enlace.segundos_desde_contato === null || enlace.segundos_desde_contato === undefined
      ? '--' : 'ha ' + formatarDuracao(enlace.segundos_desde_contato);

  elementos.ambiente.textContent =
    estimativa.temperatura_ambiente_c === null || estimativa.temperatura_ambiente_c === undefined
      ? '--' : estimativa.temperatura_ambiente_c.toFixed(1) + ' °C';

  elementos.tau.textContent =
    estimativa.tau_s === null || estimativa.tau_s === undefined
      ? '--' : formatarDuracao(estimativa.tau_s);
}

function pintarEnlace(estado) {
  var enlace = estado.enlace || {};
  var offline = estado.posicao === 'OFFLINE' || estado.posicao === 'SEM_DADOS';

  if (offline) {
    elementos.enlace.className = 'enlace offline';
    elementos.enlace.textContent = 'no offline';
    return;
  }

  // No conversando, mas entregando medicao antiga: e o buffer sendo drenado
  // depois de uma queda de rede. Dizer "online" e verdade e dizer que a
  // temperatura e atual nao seria.
  var atraso = enlace.segundos_desde_ultima;
  var recuperando = atraso !== null && atraso !== undefined && atraso > 30;
  elementos.enlace.className = 'enlace';
  elementos.enlace.textContent = recuperando
    ? 'recuperando dados (' + formatarDuracao(atraso) + ' de atraso)'
    : 'no online';
}

function avisarChegada(estado) {
  // O aviso sonoro definitivo e o buzzer da central, que toca perto da pessoa.
  // Aqui a vibracao e so um reforco: o celular pode estar no bolso.
  if (estado.posicao === 'NO_PONTO') {
    if (!jaAvisouDoPonto) {
      jaAvisouDoPonto = true;
      if (navigator.vibrate) { navigator.vibrate([180, 90, 180]); }
    }
  } else if (estado.posicao !== 'OFFLINE') {
    jaAvisouDoPonto = false;
  }
}

/* ----------------------------------------------------------------- grafico */

function desenharGrafico() {
  var canvas = elementos.grafico;
  var ctx = canvas.getContext('2d');
  var largura = canvas.width;
  var altura = canvas.height;
  var margem = { esquerda: 38, direita: 10, topo: 12, base: 24 };

  ctx.clearRect(0, 0, largura, altura);

  var pontos = historicoAtual.pontos || [];
  if (pontos.length < 2) {
    ctx.fillStyle = '#939dc8';
    ctx.font = '14px system-ui, sans-serif';
    ctx.textAlign = 'center';
    ctx.fillText('aguardando leituras...', largura / 2, altura / 2);
    return;
  }

  var faixa = estadoAtual && estadoAtual.faixa ? estadoAtual.faixa : null;

  var minT = Infinity, maxT = -Infinity;
  for (var i = 0; i < pontos.length; i++) {
    if (pontos[i][1] < minT) { minT = pontos[i][1]; }
    if (pontos[i][1] > maxT) { maxT = pontos[i][1]; }
  }
  if (faixa) {
    minT = Math.min(minT, faixa.minimo_c);
    maxT = Math.max(maxT, faixa.maximo_c);
  }
  var folga = Math.max(0.5, (maxT - minT) * 0.12);
  minT -= folga;
  maxT += folga;

  var t0 = pontos[0][0];
  var t1 = pontos[pontos.length - 1][0];
  if (t1 - t0 < 1) { t1 = t0 + 1; }

  var larguraUtil = largura - margem.esquerda - margem.direita;
  var alturaUtil = altura - margem.topo - margem.base;

  function px(t) { return margem.esquerda + ((t - t0) / (t1 - t0)) * larguraUtil; }
  function py(v) { return margem.topo + (1 - (v - minT) / (maxT - minT)) * alturaUtil; }

  // Faixa ideal como banda de fundo: da para ver de relance se a curva ja entrou.
  if (faixa) {
    ctx.fillStyle = 'rgba(56, 211, 159, 0.16)';
    var topoFaixa = py(faixa.maximo_c);
    ctx.fillRect(margem.esquerda, topoFaixa, larguraUtil, py(faixa.minimo_c) - topoFaixa);
  }

  ctx.strokeStyle = '#263056';
  ctx.lineWidth = 1;
  ctx.fillStyle = '#939dc8';
  ctx.font = '11px system-ui, sans-serif';
  ctx.textAlign = 'right';
  ctx.textBaseline = 'middle';
  for (var k = 0; k <= 4; k++) {
    var valor = minT + (maxT - minT) * (k / 4);
    var y = py(valor);
    ctx.beginPath();
    ctx.moveTo(margem.esquerda, y);
    ctx.lineTo(largura - margem.direita, y);
    ctx.stroke();
    ctx.fillText(valor.toFixed(1), margem.esquerda - 6, y);
  }

  ctx.textAlign = 'center';
  ctx.textBaseline = 'top';
  var agora = historicoAtual.agora || t1;
  for (var m = 0; m <= 3; m++) {
    var t = t0 + (t1 - t0) * (m / 3);
    ctx.fillText(
      '-' + formatarDuracao(agora - t),
      Math.min(largura - margem.direita, Math.max(margem.esquerda, px(t))),
      altura - margem.base + 6
    );
  }

  ctx.strokeStyle = '#38d39f';
  ctx.lineWidth = 2;
  ctx.lineJoin = 'round';
  ctx.beginPath();
  ctx.moveTo(px(pontos[0][0]), py(pontos[0][1]));
  for (var j = 1; j < pontos.length; j++) {
    ctx.lineTo(px(pontos[j][0]), py(pontos[j][1]));
  }
  ctx.stroke();

  var ultimo = pontos[pontos.length - 1];
  ctx.fillStyle = '#38d39f';
  ctx.beginPath();
  ctx.arc(px(ultimo[0]), py(ultimo[1]), 3.5, 0, Math.PI * 2);
  ctx.fill();
}

/* ------------------------------------------------------------------ perfis */

function montarPerfis(perfis) {
  elementos.perfis.innerHTML = '';
  Object.keys(perfis).forEach(function (nome) {
    var botao = document.createElement('button');
    botao.type = 'button';
    botao.dataset.perfil = nome;
    botao.textContent = nome.replace('_', ' ');
    botao.addEventListener('click', function () { aplicarPerfil(nome); });
    elementos.perfis.appendChild(botao);
  });
}

function sincronizarPerfil(faixa) {
  if (!faixa) { return; }
  var botoes = elementos.perfis.querySelectorAll('button');
  for (var i = 0; i < botoes.length; i++) {
    botoes[i].classList.toggle('ativo', botoes[i].dataset.perfil === faixa.rotulo);
  }
  if (document.activeElement !== elementos.minimo) {
    elementos.minimo.value = faixa.minimo_c;
  }
  if (document.activeElement !== elementos.maximo) {
    elementos.maximo.value = faixa.maximo_c;
  }
}

function enviarAlvo(corpo) {
  elementos.avisoAlvo.textContent = '';
  return fetch('api/alvo', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(corpo)
  }).then(function (resposta) {
    return resposta.json().then(function (dados) {
      if (!resposta.ok) { throw new Error(dados.erro || 'falha ao definir a faixa'); }
      jaAvisouDoPonto = false;
      return dados;
    });
  }).catch(function (erro) {
    elementos.avisoAlvo.textContent = erro.message;
  });
}

function aplicarPerfil(nome) {
  enviarAlvo({ perfil: nome });
}

/* -------------------------------------------------------------------- ciclo */

function atualizar() {
  fetch('api/estado')
    .then(function (r) { return r.json(); })
    .then(function (lista) {
      // Lista de um elemento hoje; varias latas amanha nao quebram esta tela.
      if (lista && lista.length) { pintarEstado(lista[0]); }
    })
    .catch(function () {
      elementos.enlace.className = 'enlace offline';
      elementos.enlace.textContent = 'central inacessivel';
    });

  var id = estadoAtual ? estadoAtual.id : 'lata01';
  fetch('api/historico/' + encodeURIComponent(id) + '?janela=' + JANELA_S)
    .then(function (r) { return r.json(); })
    .then(function (dados) {
      historicoAtual = dados;
      desenharGrafico();
    })
    .catch(function () { /* a proxima volta tenta de novo */ });
}

function iniciar() {
  [
    'cartao', 'temperatura', 'posicao', 'previsao', 'confianca', 'enlace',
    'grafico', 'perfis', 'minimo', 'maximo', 'rssi', 'perda', 'idade',
    'contato', 'ambiente', 'tau'
  ].forEach(function (id) { elementos[id] = elemento(id); });
  elementos.avisoAlvo = elemento('aviso-alvo');

  elemento('form-alvo').addEventListener('submit', function (evento) {
    evento.preventDefault();
    var minimo = parseFloat(elementos.minimo.value);
    var maximo = parseFloat(elementos.maximo.value);
    if (isNaN(minimo) || isNaN(maximo)) {
      elementos.avisoAlvo.textContent = 'preencha os dois valores';
      return;
    }
    enviarAlvo({ minimo_c: minimo, maximo_c: maximo, rotulo: 'personalizado' });
  });

  fetch('api/perfis')
    .then(function (r) { return r.json(); })
    .then(montarPerfis)
    .catch(function () { /* sem perfis, resta a faixa personalizada */ });

  window.addEventListener('resize', desenharGrafico);

  atualizar();
  setInterval(atualizar, PERIODO_MS);

  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('sw.js').catch(function () { /* opcional */ });
  }
}

document.addEventListener('DOMContentLoaded', iniciar);
