"""Testes dos drivers em modo simulado.

Verificam o contrato que os drivers precisam cumprir para não atrapalhar o resto
do sistema: instanciar sem hardware, truncar o que não cabe e nunca bloquear.
"""

import time

import pytest

import config
from drivers.buzzer import Buzzer
from drivers.display import COLUNAS, Display
from drivers.led import LedStatus
from nucleo.modelo import FaixaAlvo


class TestModoSimulado:
    def test_led(self):
        led = LedStatus(pino=17, simulado=True)
        try:
            led.ligar()
            assert led.aceso
            led.desligar()
            assert not led.aceso
        finally:
            led.fechar()

    def test_buzzer(self):
        buzzer = Buzzer(pino=4, simulado=True)
        try:
            buzzer.bipes(2, duracao_s=0.01, intervalo_s=0.01)
            buzzer.tom_grave(duracao_s=0.01)
        finally:
            buzzer.fechar()

    def test_display(self):
        display = Display(simulado=True)
        try:
            display.mostrar("ola", "mundo")
            assert display.linhas[0].strip() == "ola"
        finally:
            display.fechar()


class TestDisplay:
    def test_trunca_em_16_colunas(self):
        display = Display(simulado=True)
        display.mostrar("A" * 30, "B" * 30)
        assert len(display.linhas[0]) == COLUNAS
        assert len(display.linhas[1]) == COLUNAS

    def test_completa_com_espacos(self):
        """Sem preenchimento, sobra do texto anterior continua na tela."""
        display = Display(simulado=True)
        display.mostrar("texto bem longo", "")
        display.mostrar("curto", "")
        assert display.linhas[0] == "curto".ljust(COLUNAS)

    def test_limpar_zera(self):
        display = Display(simulado=True)
        display.mostrar("algo", "coisa")
        display.limpar()
        assert display.linhas == ("", "")


class TestNaoBloqueia:
    """Um driver bloqueante seguraria a ingestão de telemetria."""

    def test_bipes_retorna_imediatamente(self):
        buzzer = Buzzer(simulado=True)
        try:
            inicio = time.monotonic()
            buzzer.bipes(3, duracao_s=0.5, intervalo_s=0.5)
            assert time.monotonic() - inicio < 0.05
        finally:
            buzzer.fechar()

    def test_piscar_retorna_imediatamente(self):
        led = LedStatus(simulado=True)
        try:
            inicio = time.monotonic()
            led.piscar(5, intervalo_s=0.5)
            assert time.monotonic() - inicio < 0.05
        finally:
            led.fechar()

    def test_silenciar_interrompe(self):
        buzzer = Buzzer(simulado=True)
        try:
            buzzer.bipes(10, duracao_s=0.05, intervalo_s=0.05)
            buzzer.silenciar()
            assert not buzzer.tocando
        finally:
            buzzer.fechar()


class TestConfig:
    def test_perfis_sao_faixas_validas(self):
        assert config.PERFIS
        for rotulo, faixa in config.PERFIS.items():
            assert isinstance(faixa, FaixaAlvo)
            assert faixa.minimo_c < faixa.maximo_c
            assert faixa.rotulo == rotulo

    def test_faixa_padrao_esta_nos_perfis(self):
        assert config.FAIXA_PADRAO in config.PERFIS.values()

    def test_pinos_conferem_com_a_freenove(self):
        """Convenção do grupo desde a aula9 — spec §6."""
        assert config.PIN_BUZZER == 4
        assert config.PIN_LED == 17

    def test_faixa_invalida_e_rejeitada(self):
        with pytest.raises(ValueError):
            FaixaAlvo(5.0, 2.0, "invertida")
