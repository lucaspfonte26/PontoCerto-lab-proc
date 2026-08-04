#ifndef SENSOR_TEMP_H
#define SENSOR_TEMP_H

#include <Arduino.h>

// =============================================================================
// Interface com o DS18B20 (barramento 1-Wire)
//
// Toda a aquisicao e NAO BLOQUEANTE. A conversao a 12 bits leva 750 ms; parar o
// laco esperando por ela travaria a reconexao de Wi-Fi e o envio do buffer.
// O modulo opera como maquina de estados: pede a conversao, devolve o controle,
// e so le quando o tempo do datasheet ja passou.
// =============================================================================

/// Motivo pelo qual uma leitura foi recusada.
enum class FalhaLeitura {
  NENHUMA,        ///< leitura valida
  DESCONECTADO,   ///< -127 C: o sensor nao respondeu no barramento
  RESET,          ///< 85,0 C: valor de reset, lido antes da conversao terminar
  IMPLAUSIVEL     ///< fora da faixa esperada para uma bebida
};

/// Inicializa o barramento 1-Wire e configura a resolucao do sensor.
///
/// Returns:
///   true se ao menos um DS18B20 respondeu no barramento.
bool sensorInit();

/// Avanca a maquina de estados da aquisicao. Deve ser chamada a cada iteracao
/// do laco principal.
///
/// Args:
///   temperatura_c: recebe a temperatura filtrada quando o retorno e true.
///
/// Returns:
///   true quando uma nova leitura VALIDA ficou pronta neste instante.
bool sensorAtualizar(float* temperatura_c);

/// Motivo da ultima recusa. Vale ate a proxima leitura valida.
FalhaLeitura sensorUltimaFalha();

/// Numero de leituras recusadas desde o boot. Usado para diagnostico no Serial.
uint32_t sensorTotalFalhas();

/// Valida uma leitura crua contra os sentinelas de falha do DS18B20.
///
/// Isolada da aquisicao de proposito: e a regra que mais causa bug silencioso
/// (85 C e -127 C sao valores que o sensor devolve como SINTOMA, nao como
/// medida) e assim ela pode ser conferida sem hardware.
FalhaLeitura sensorValidar(float bruta);

#endif  // SENSOR_TEMP_H
