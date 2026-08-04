"""Constantes da central.

Tudo que se ajusta na bancada mora aqui: pinos, tempos, limiares e perfis de
bebida. Nenhum outro módulo repete um número mágico destes.
"""

from __future__ import annotations

from nucleo.modelo import FaixaAlvo

# --- Rede e armazenamento ---------------------------------------------------

PORTA_HTTP = 8000
CAMINHO_BANCO = "pontocerto.db"
ID_NO_PADRAO = "lata01"

# --- Temporização -----------------------------------------------------------

# 1 Hz é o teto do DS18B20: a conversão a 12 bits leva 750 ms. Amostrar mais
# rápido só devolveria o mesmo valor duas vezes.
PERIODO_PAINEL_S = 1.0

# Dez segundos de silêncio: o nó publica a 1 Hz, então isso é uma dezena de
# publicações perdidas seguidas — folga suficiente para não acusar offline a cada
# retransmissão do Wi-Fi.
TIMEOUT_OFFLINE_S = 10.0

# --- Processamento ----------------------------------------------------------

JANELA_MEDIANA = 5
HISTERESE_C = 0.3

# --- Pinos da Freenove Projects Board (validados na aula9 e na aula10) -------

PIN_BUZZER = 4
PIN_LED = 17
# LCD1602 vai no barramento I2C: GPIO 2 (SDA) e GPIO 3 (SCL).

# --- Perfis de bebida -------------------------------------------------------

PERFIS = {
    "chopp": FaixaAlvo(0.0, 3.0, "chopp"),
    "cerveja": FaixaAlvo(2.0, 5.0, "cerveja"),
    "refrigerante": FaixaAlvo(3.0, 6.0, "refrigerante"),
    "agua": FaixaAlvo(5.0, 10.0, "agua"),
    "vinho_branco": FaixaAlvo(8.0, 12.0, "vinho_branco"),
    "vinho_tinto": FaixaAlvo(14.0, 18.0, "vinho_tinto"),
}

FAIXA_PADRAO = PERFIS["cerveja"]
