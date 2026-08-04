#ifndef CONFIG_H
#define CONFIG_H

// =============================================================================
// PontoCerto - No sensor (ESP32-C3 SuperMini)
// PCS3732 - Laboratorio de Processadores - EPUSP
//
// Tudo que muda entre bancadas mora neste arquivo. Nenhum outro modulo deve
// conter numero magico de pino, credencial ou intervalo.
// =============================================================================

// -----------------------------------------------------------------------------
// Identificacao do no
// -----------------------------------------------------------------------------
// O sistema opera hoje com UMA lata. O campo existe para que a generalizacao
// futura para varias latas nao exija mudar o formato do payload.
#define NODE_ID              "lata01"

// -----------------------------------------------------------------------------
// Rede
// -----------------------------------------------------------------------------
// O Raspberry cria a propria rede Wi-Fi (hotspot do NetworkManager). Sendo o
// ponto de acesso, ele e o gateway da rede -- por isso SERVIDOR_HOST pode ficar
// vazio: o firmware pergunta ao DHCP quem e o roteador e usa esse endereco.
// Preencher SERVIDOR_HOST so para forcar um IP (ex.: hotspot de celular).
#define WIFI_SSID            "PontoCerto"
#define WIFI_SENHA           "pontocerto2026"
#define SERVIDOR_HOST        ""              // vazio = usa o gateway do DHCP
#define SERVIDOR_PORTA       8000
#define ROTA_TELEMETRIA      "/api/telemetria"
#define TIMEOUT_HTTP_MS      3000
#define RETENTATIVA_WIFI_MS  5000            // intervalo entre tentativas de reconexao

// -----------------------------------------------------------------------------
// Pinos (GPIO do ESP32-C3)
// -----------------------------------------------------------------------------
// GPIO 2, 8 e 9 sao strapping pins: o nivel deles no boot decide o modo de
// inicializacao. O 1-Wire fica no GPIO 4, que e livre dessa funcao.
// O GPIO 8 e o LED embutido da SuperMini (ativo em nivel BAIXO).
#define PIN_ONEWIRE          4
#define PIN_LED              8
#define LED_ATIVO_BAIXO      1

// -----------------------------------------------------------------------------
// Aquisicao
// -----------------------------------------------------------------------------
// A 12 bits o DS18B20 leva 750 ms para converter. 1 Hz ja e o teto do sensor:
// nao existe amostrar mais rapido sem baixar a resolucao (9 bits = 93 ms, mas
// 0,5 C de resolucao e grosso demais para distinguir "no ponto" de "quase").
#define RESOLUCAO_BITS       12
#define TEMPO_CONVERSAO_MS   800             // 750 ms de datasheet + margem
#define INTERVALO_AMOSTRA_MS 1000
#define JANELA_MEDIANA       5               // impar, para a mediana ter centro

// Faixa plausivel para bebida. Fora disso a leitura e descartada.
#define TEMP_MIN_PLAUSIVEL   -30.0f
#define TEMP_MAX_PLAUSIVEL   60.0f

// -----------------------------------------------------------------------------
// Buffer de leituras nao enviadas
// -----------------------------------------------------------------------------
// Preserva a curva quando a lata fica sem rede (cooler ou congelador fechado
// atenuam bastante o 2,4 GHz). 8 bytes por leitura: 1800 leituras = ~15 KB,
// irrelevante para os ~400 KB de RAM do C3.
#define BUFFER_CAPACIDADE    1800            // 30 min a 1 Hz
#define MAX_LEITURAS_POR_POST 60             // limita o tamanho de cada lote

#endif  // CONFIG_H
