#include "status_led.h"

#include "config.h"

static EstadoNo estado_atual = EstadoNo::INICIANDO;
static bool aceso = false;
static unsigned long instante_troca = 0;
static unsigned long fim_pulso = 0;

/// Traduz "aceso/apagado" para o nivel eletrico correto. O LED embutido da
/// SuperMini e ligado ao 3V3 pelo anodo, entao acende em nivel BAIXO.
static void escrever(bool ligar) {
  aceso = ligar;
#if LED_ATIVO_BAIXO
  digitalWrite(PIN_LED, ligar ? LOW : HIGH);
#else
  digitalWrite(PIN_LED, ligar ? HIGH : LOW);
#endif
}

void ledInit() {
  pinMode(PIN_LED, OUTPUT);
  escrever(true);
  estado_atual = EstadoNo::INICIANDO;
  instante_troca = millis();
}

void ledDefinirEstado(EstadoNo estado) {
  if (estado == estado_atual) {
    return;
  }
  estado_atual = estado;
  instante_troca = millis();
  escrever(estado != EstadoNo::OPERANDO);
}

void ledPulsar() {
  if (estado_atual != EstadoNo::OPERANDO) {
    return;
  }
  escrever(true);
  fim_pulso = millis() + 40;
}

void ledAtualizar() {
  const unsigned long agora = millis();

  switch (estado_atual) {
    case EstadoNo::INICIANDO:
      escrever(true);
      break;

    case EstadoNo::SEM_REDE:
      if ((agora - instante_troca) >= 500) {  // 1 Hz
        instante_troca = agora;
        escrever(!aceso);
      }
      break;

    case EstadoNo::FALHA_SENSOR:
      if ((agora - instante_troca) >= 100) {  // 5 Hz
        instante_troca = agora;
        escrever(!aceso);
      }
      break;

    case EstadoNo::OPERANDO:
      if (aceso && agora >= fim_pulso) {
        escrever(false);
      }
      break;
  }
}
