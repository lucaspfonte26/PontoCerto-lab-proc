#include "sensor_temp.h"

#include <DallasTemperature.h>
#include <OneWire.h>

#include "config.h"

// =============================================================================
// Estado interno do modulo
// =============================================================================
static OneWire barramento(PIN_ONEWIRE);
static DallasTemperature sensores(&barramento);
static DeviceAddress endereco_sensor;

static bool conversao_pendente = false;
static unsigned long instante_pedido = 0;
static unsigned long instante_ultima_amostra = 0;

static FalhaLeitura ultima_falha = FalhaLeitura::NENHUMA;
static uint32_t total_falhas = 0;

// Janela da mediana movel.
static float janela[JANELA_MEDIANA];
static uint8_t janela_preenchida = 0;
static uint8_t janela_proxima = 0;

// =============================================================================
// Filtro
// =============================================================================

/// Mediana movel sobre as ultimas JANELA_MEDIANA amostras validas.
///
/// Mediana e nao media: um pico isolado de ruido de barramento e descartado
/// inteiro, em vez de ser diluido e arrastar a leitura como faria a media.
static float aplicarMediana(float amostra) {
  janela[janela_proxima] = amostra;
  janela_proxima = (janela_proxima + 1) % JANELA_MEDIANA;
  if (janela_preenchida < JANELA_MEDIANA) {
    janela_preenchida++;
  }

  // Copia e ordena (insercao): a janela tem 5 elementos, nao vale algoritmo melhor.
  float copia[JANELA_MEDIANA];
  for (uint8_t i = 0; i < janela_preenchida; i++) {
    copia[i] = janela[i];
  }
  for (uint8_t i = 1; i < janela_preenchida; i++) {
    float chave = copia[i];
    int8_t j = i - 1;
    while (j >= 0 && copia[j] > chave) {
      copia[j + 1] = copia[j];
      j--;
    }
    copia[j + 1] = chave;
  }

  return copia[janela_preenchida / 2];
}

// =============================================================================
// Interface publica
// =============================================================================

FalhaLeitura sensorValidar(float bruta) {
  // -127 C: constante DEVICE_DISCONNECTED_C da biblioteca. O sensor nao
  // respondeu -- cabo solto, pull-up ausente ou barramento em curto.
  if (bruta <= DEVICE_DISCONNECTED_C + 0.5f) {
    return FalhaLeitura::DESCONECTADO;
  }
  // 85,0 C: valor de power-on reset do registrador de temperatura. Aparece
  // quando se le antes da conversao terminar ou com alimentacao instavel.
  if (fabsf(bruta - 85.0f) < 0.01f) {
    return FalhaLeitura::RESET;
  }
  if (bruta < TEMP_MIN_PLAUSIVEL || bruta > TEMP_MAX_PLAUSIVEL) {
    return FalhaLeitura::IMPLAUSIVEL;
  }
  return FalhaLeitura::NENHUMA;
}

bool sensorInit() {
  sensores.begin();

  if (sensores.getDeviceCount() == 0) {
    Serial.println(F("[SENSOR] Nenhum DS18B20 no barramento 1-Wire."));
    return false;
  }
  if (!sensores.getAddress(endereco_sensor, 0)) {
    Serial.println(F("[SENSOR] Falha ao obter a ROM de 64 bits do sensor."));
    return false;
  }

  sensores.setResolution(endereco_sensor, RESOLUCAO_BITS);
  // Nao bloquear esperando a conversao -- esse e o ponto central deste modulo.
  sensores.setWaitForConversion(false);

  Serial.print(F("[SENSOR] DS18B20 pronto. ROM: "));
  for (uint8_t i = 0; i < 8; i++) {
    if (endereco_sensor[i] < 16) Serial.print('0');
    Serial.print(endereco_sensor[i], HEX);
  }
  Serial.print(F(" | resolucao: "));
  Serial.print(RESOLUCAO_BITS);
  Serial.println(F(" bits"));

  return true;
}

bool sensorAtualizar(float* temperatura_c) {
  const unsigned long agora = millis();

  // Fase 1 -- pedir a conversao quando o intervalo de amostragem vencer.
  if (!conversao_pendente &&
      (agora - instante_ultima_amostra) >= INTERVALO_AMOSTRA_MS) {
    sensores.requestTemperatures();
    conversao_pendente = true;
    instante_pedido = agora;
    return false;
  }

  // Fase 2 -- ler depois de decorrido o tempo de conversao do datasheet.
  if (conversao_pendente && (agora - instante_pedido) >= TEMPO_CONVERSAO_MS) {
    conversao_pendente = false;
    instante_ultima_amostra = agora;

    const float bruta = sensores.getTempC(endereco_sensor);
    ultima_falha = sensorValidar(bruta);

    if (ultima_falha != FalhaLeitura::NENHUMA) {
      total_falhas++;
      return false;
    }

    *temperatura_c = aplicarMediana(bruta);
    return true;
  }

  return false;
}

FalhaLeitura sensorUltimaFalha() { return ultima_falha; }

uint32_t sensorTotalFalhas() { return total_falhas; }
