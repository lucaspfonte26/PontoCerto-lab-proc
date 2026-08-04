#ifndef NET_LINK_H
#define NET_LINK_H

#include <Arduino.h>

// =============================================================================
// Enlace com a central: Wi-Fi + buffer circular + POST em lote
//
// Duas responsabilidades que andam juntas:
//
//  1. Manter o Wi-Fi de pe SEM BLOQUEAR. Se a reconexao travasse o laco, a
//     amostragem pararia junto -- exatamente no momento em que os dados mais
//     importam (lata entrando no cooler ou no congelador).
//
//  2. Nunca perder leitura por falta de rede. Toda leitura entra num buffer
//     circular e so sai de la depois que a central confirmar o recebimento.
//     E isso que preserva a curva de resfriamento inteira durante o periodo em
//     que a lata fica incomunicavel dentro de um recipiente metalico.
// =============================================================================

/// Uma leitura aguardando envio. 8 bytes empacotados.
struct Leitura {
  uint32_t seq;         ///< contador monotonico; permite a central medir perda
  uint32_t uptime_ms;   ///< millis() da amostragem; reconstroi a linha do tempo
  float temperatura_c;
};

/// Configura a interface Wi-Fi em modo estacao e dispara a primeira conexao.
void netInit();

/// Avanca a maquina de estados da rede: reconecta se preciso e despacha o
/// buffer. Deve ser chamada a cada iteracao do laco principal.
void netAtualizar();

/// Enfileira uma leitura para envio.
///
/// Args:
///   temperatura_c: valor ja validado e filtrado.
///
/// Returns:
///   true se coube no buffer; false se o buffer estava cheio e a leitura mais
///   antiga precisou ser descartada para abrir espaco.
bool netEnfileirar(float temperatura_c);

bool     netConectado();
int      netRssi();
uint16_t netOcupacaoBuffer();
uint32_t netTotalEnviadas();
uint32_t netTotalDescartadas();

/// Endereco da central em uso (gateway do DHCP ou SERVIDOR_HOST fixo).
String netEnderecoCentral();

#endif  // NET_LINK_H
