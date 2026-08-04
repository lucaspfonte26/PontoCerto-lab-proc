#ifndef STATUS_LED_H
#define STATUS_LED_H

#include <Arduino.h>

// =============================================================================
// LED embutido como unico canal de diagnostico do no
//
// O no vai preso a uma lata, dentro de uma bracadeira, sem display e quase
// sempre sem o cabo USB ligado. O LED e a unica forma de saber o que esta
// acontecendo ali dentro -- por isso cada condicao tem um padrao distinguivel
// a olho nu, e nao um "aceso/apagado" generico que nao informa nada.
// =============================================================================

enum class EstadoNo {
  INICIANDO,      ///< aceso continuo
  SEM_REDE,       ///< pisca devagar (1 Hz): amostrando e acumulando no buffer
  FALHA_SENSOR,   ///< pisca rapido (5 Hz): DS18B20 nao respondeu
  OPERANDO        ///< apagado, com um pulso curto a cada leitura enviada
};

void ledInit();

/// Define a condicao corrente. Chamar sempre que o diagnostico mudar.
void ledDefinirEstado(EstadoNo estado);

/// Pisca uma vez, brevemente, para sinalizar atividade em OPERANDO.
void ledPulsar();

/// Avanca a animacao. Deve ser chamada a cada iteracao do laco principal.
void ledAtualizar();

#endif  // STATUS_LED_H
