// =============================================================================
// PontoCerto -- No sensor
// PCS3732 Laboratorio de Processadores | Escola Politecnica da USP
//
// Alvo: ESP32-C3 SuperMini (nucleo RISC-V RV32IMC, single-core)
//
// Papel deste processador no sistema: aquisicao periodica deterministica e
// processamento de sinal na borda. Ele vai preso a lata -- pequeno, alimentado
// por powerbank, exposto a frio e condensacao. Tudo que precisa de tela, disco,
// alto-falante ou servidor fica na central (Raspberry Pi 3), porque nada disso
// se prende a uma lata que a pessoa carrega.
//
// -----------------------------------------------------------------------------
// FIACAO
//
//   DS18B20 (sonda estanque)          ESP32-C3 SuperMini
//     vermelho .................... 3V3
//     preto ....................... GND
//     amarelo/branco (dados) ...... GPIO 4
//     resistor 4,7 kOhm entre GPIO 4 e 3V3   <-- pull-up obrigatorio do 1-Wire
//
//   Alimentacao: powerbank na porta USB-C.
//
// -----------------------------------------------------------------------------
// BIBLIOTECAS (Gerenciador de Bibliotecas da Arduino IDE)
//   - OneWire (Paul Stoffregen)
//   - DallasTemperature (Miles Burton)
//   Placa: "ESP32C3 Dev Module" com USB CDC On Boot habilitado.
//
// -----------------------------------------------------------------------------
// NOTA DE PROJETO -- por que nao ha deep sleep aqui
//
// Powerbanks cortam a saida quando o consumo cai abaixo de ~50-100 mA, porque
// interpretam corrente baixa como "aparelho terminou de carregar". Um no em
// deep sleep consome microamperes e seria desligado pela propria fonte. O no
// fica permanentemente acordado de proposito: o consumo continuo e o que
// mantem a powerbank ativa. Autonomia nao e restricao (dezenas de horas), e o
// firmware fica mais simples.
// =============================================================================

#include "config.h"
#include "net_link.h"
#include "sensor_temp.h"
#include "status_led.h"

static bool sensor_ok = false;
static unsigned long instante_ultimo_log = 0;
static const unsigned long INTERVALO_LOG_MS = 5000;

void setup() {
  Serial.begin(115200);
  delay(300);  // unica espera bloqueante do firmware: da tempo do CDC USB subir
  Serial.println(F("\n================================================"));
  Serial.println(F(" PontoCerto - no sensor (ESP32-C3 / RISC-V)"));
  Serial.println(F("================================================"));

  ledInit();

  sensor_ok = sensorInit();
  if (!sensor_ok) {
    Serial.println(F("[BOOT] Sensor ausente. O no sobe assim mesmo e segue"));
    Serial.println(F("       tentando -- a rede continua util para diagnostico."));
    ledDefinirEstado(EstadoNo::FALHA_SENSOR);
  }

  netInit();
  Serial.println(F("[BOOT] Pronto.\n"));
}

void loop() {
  // Nenhuma chamada abaixo bloqueia. A conversao do DS18B20 leva 750 ms e a
  // reconexao de Wi-Fi pode levar segundos: esperar por qualquer uma das duas
  // pararia a outra, e a amostragem e justamente o que nao pode parar.
  netAtualizar();

  float temperatura_c = 0.0f;
  if (sensorAtualizar(&temperatura_c)) {
    netEnfileirar(temperatura_c);
    ledPulsar();
  }

  // Diagnostico consolidado num unico ponto, a partir do estado dos modulos.
  if (!sensor_ok || sensorUltimaFalha() != FalhaLeitura::NENHUMA) {
    ledDefinirEstado(EstadoNo::FALHA_SENSOR);
  } else if (!netConectado()) {
    ledDefinirEstado(EstadoNo::SEM_REDE);
  } else {
    ledDefinirEstado(EstadoNo::OPERANDO);
  }
  ledAtualizar();

  // Telemetria de bancada, para a fase de integracao e para os experimentos.
  const unsigned long agora = millis();
  if ((agora - instante_ultimo_log) >= INTERVALO_LOG_MS) {
    instante_ultimo_log = agora;
    Serial.print(F(">> "));
    Serial.print(netConectado() ? F("online ") : F("OFFLINE "));
    Serial.print(F("| buffer: "));
    Serial.print(netOcupacaoBuffer());
    Serial.print('/');
    Serial.print(BUFFER_CAPACIDADE);
    Serial.print(F(" | enviadas: "));
    Serial.print(netTotalEnviadas());
    Serial.print(F(" | descartadas: "));
    Serial.print(netTotalDescartadas());
    Serial.print(F(" | falhas de leitura: "));
    Serial.print(sensorTotalFalhas());
    if (netConectado()) {
      Serial.print(F(" | RSSI: "));
      Serial.print(netRssi());
      Serial.print(F(" dBm"));
    }
    Serial.println();
  }
}
