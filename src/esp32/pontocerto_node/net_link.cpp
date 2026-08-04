#include "net_link.h"

#include <HTTPClient.h>
#include <WiFi.h>

#include "config.h"

// =============================================================================
// Buffer circular
// =============================================================================
static Leitura buffer[BUFFER_CAPACIDADE];
static uint16_t inicio = 0;   // posicao da leitura mais antiga
static uint16_t ocupacao = 0;

static uint32_t proximo_seq = 0;
static uint32_t total_enviadas = 0;
static uint32_t total_descartadas = 0;

static unsigned long instante_ultima_tentativa_wifi = 0;
static bool estava_conectado = false;

// =============================================================================
// Wi-Fi
// =============================================================================

/// Reconexao nao bloqueante: tenta no maximo uma vez a cada RETENTATIVA_WIFI_MS
/// e devolve o controle imediatamente, conectado ou nao.
static void manterWifi() {
  const bool conectado = (WiFi.status() == WL_CONNECTED);

  if (conectado) {
    if (!estava_conectado) {
      estava_conectado = true;
      Serial.print(F("[REDE] Conectado. IP do no: "));
      Serial.print(WiFi.localIP());
      Serial.print(F(" | central: "));
      Serial.println(netEnderecoCentral());
    }
    return;
  }

  if (estava_conectado) {
    estava_conectado = false;
    Serial.println(F("[REDE] Conexao perdida. Leituras seguem para o buffer."));
  }

  const unsigned long agora = millis();
  if ((agora - instante_ultima_tentativa_wifi) < RETENTATIVA_WIFI_MS) {
    return;
  }
  instante_ultima_tentativa_wifi = agora;

  Serial.println(F("[REDE] Tentando conectar..."));
  WiFi.disconnect();
  WiFi.begin(WIFI_SSID, WIFI_SENHA);
}

String netEnderecoCentral() {
  // SERVIDOR_HOST vazio significa "use o gateway". Como o Raspberry E o ponto de
  // acesso, ele e o gateway por construcao -- o endereco dele nao precisa ser
  // adivinhado nem fixado no codigo.
  const String fixo = String(SERVIDOR_HOST);
  if (fixo.length() > 0) {
    return fixo;
  }
  return WiFi.gatewayIP().toString();
}

// =============================================================================
// Montagem do payload
// =============================================================================

/// Monta o corpo do POST com ate `quantidade` leituras a partir da mais antiga.
///
/// O campo `leituras` e SEMPRE um array, mesmo com um unico item: operacao
/// normal e um lote de 1, e a recuperacao de uma queda e um lote de N. Um
/// caminho de codigo so, sem caso especial.
///
/// O `uptime_ms` no topo do objeto e o relogio do NO no instante do envio, e nao
/// o de nenhuma leitura. Ele existe porque o buffer e drenado do mais antigo
/// para o mais novo: no primeiro POST de uma recuperacao, a leitura mais recente
/// do lote pode ter meia hora de idade. Sem esse campo, a central so consegue
/// supor que ela acabou de ser medida — e empurraria meia hora de curva para o
/// presente. Com ele, a central calcula de uma vez a diferenca entre os dois
/// relogios e posiciona cada leitura onde ela realmente aconteceu.
static String montarPayload(uint16_t quantidade) {
  String corpo;
  corpo.reserve(80 + quantidade * 56);

  corpo += F("{\"id\":\"");
  corpo += NODE_ID;
  corpo += F("\",\"rssi\":");
  corpo += WiFi.RSSI();
  corpo += F(",\"uptime_ms\":");
  corpo += millis();
  corpo += F(",\"leituras\":[");

  for (uint16_t i = 0; i < quantidade; i++) {
    const Leitura& l = buffer[(inicio + i) % BUFFER_CAPACIDADE];
    if (i > 0) corpo += ',';
    corpo += F("{\"seq\":");
    corpo += l.seq;
    corpo += F(",\"t\":");
    corpo += String(l.temperatura_c, 2);
    corpo += F(",\"uptime_ms\":");
    corpo += l.uptime_ms;
    corpo += '}';
  }

  corpo += F("]}");
  return corpo;
}

/// Envia um lote e confirma a remocao do buffer somente em caso de sucesso.
static void despacharBuffer() {
  if (ocupacao == 0 || WiFi.status() != WL_CONNECTED) {
    return;
  }

  const uint16_t quantidade =
      (ocupacao < MAX_LEITURAS_POR_POST) ? ocupacao : MAX_LEITURAS_POR_POST;

  String url = F("http://");
  url += netEnderecoCentral();
  url += ':';
  url += SERVIDOR_PORTA;
  url += ROTA_TELEMETRIA;

  HTTPClient http;
  http.setTimeout(TIMEOUT_HTTP_MS);
  if (!http.begin(url)) {
    Serial.println(F("[REDE] URL invalida."));
    return;
  }
  http.addHeader(F("Content-Type"), F("application/json"));

  const int codigo = http.POST(montarPayload(quantidade));
  http.end();

  if (codigo >= 200 && codigo < 300) {
    // Só agora as leituras saem do buffer. Falha em qualquer ponto acima as
    // mantem la para a proxima tentativa.
    inicio = (inicio + quantidade) % BUFFER_CAPACIDADE;
    ocupacao -= quantidade;
    total_enviadas += quantidade;

    if (quantidade > 1) {
      Serial.print(F("[REDE] Lote de recuperacao enviado: "));
      Serial.print(quantidade);
      Serial.print(F(" leituras | restam no buffer: "));
      Serial.println(ocupacao);
    }
  } else {
    Serial.print(F("[REDE] POST falhou (codigo "));
    Serial.print(codigo);
    Serial.print(F("). Buffer retido com "));
    Serial.print(ocupacao);
    Serial.println(F(" leituras."));
  }
}

// =============================================================================
// Interface publica
// =============================================================================

void netInit() {
  WiFi.mode(WIFI_STA);
  // A reconexao e conduzida por manterWifi(): explicita, temporizada e visivel
  // no Serial, em vez de escondida no automatismo da pilha.
  WiFi.setAutoReconnect(false);
  instante_ultima_tentativa_wifi = 0;
  WiFi.begin(WIFI_SSID, WIFI_SENHA);
  Serial.print(F("[REDE] Procurando a rede "));
  Serial.println(F(WIFI_SSID));
}

void netAtualizar() {
  manterWifi();
  despacharBuffer();
}

bool netEnfileirar(float temperatura_c) {
  bool houve_descarte = false;

  if (ocupacao == BUFFER_CAPACIDADE) {
    // Buffer cheio: abre espaco descartando a MAIS ANTIGA. Numa curva de
    // resfriamento, o dado recente vale mais que o dado velho.
    inicio = (inicio + 1) % BUFFER_CAPACIDADE;
    ocupacao--;
    total_descartadas++;
    houve_descarte = true;
  }

  const uint16_t fim = (inicio + ocupacao) % BUFFER_CAPACIDADE;
  buffer[fim].seq = proximo_seq++;
  buffer[fim].uptime_ms = millis();
  buffer[fim].temperatura_c = temperatura_c;
  ocupacao++;

  return !houve_descarte;
}

bool     netConectado()        { return WiFi.status() == WL_CONNECTED; }
int      netRssi()             { return WiFi.RSSI(); }
uint16_t netOcupacaoBuffer()   { return ocupacao; }
uint32_t netTotalEnviadas()    { return total_enviadas; }
uint32_t netTotalDescartadas() { return total_descartadas; }
