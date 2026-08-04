"""Testes do estimador — spec §12, item 8.

A verificação central usa uma curva sintética com `tau` e `T_amb` conhecidos: se
a regressão no plano (T, dT/dt) está correta, ela tem de recuperar os dois
parâmetros que geraram a curva, inclusive a temperatura ambiente — que o sistema
não mede com sensor nenhum.
"""

import math
import random

import pytest

from nucleo.estimador import Estimador
from nucleo.modelo import Confianca, FaixaAlvo

TAU_REAL = 900.0
AMBIENTE_REAL = -5.0
TEMPERATURA_INICIAL = 25.0
FAIXA_CERVEJA = FaixaAlvo(2.0, 5.0, "cerveja")


def curva(t: float) -> float:
    """Resfriamento newtoniano exato no instante `t`."""
    return AMBIENTE_REAL + (TEMPERATURA_INICIAL - AMBIENTE_REAL) * math.exp(
        -t / TAU_REAL
    )


def alimentar(estimador: Estimador, duracao_s: int, semente: int = 42) -> float:
    """Injeta a curva a 1 Hz com ruído de amplitude compatível com o DS18B20.

    Returns:
        A última temperatura injetada.
    """
    sorteio = random.Random(semente)
    ultima = 0.0
    for segundo in range(duracao_s + 1):
        # ±0,05 °C: o DS18B20 a 12 bits tem passo de 0,0625 °C.
        ultima = curva(segundo) + sorteio.uniform(-0.05, 0.05)
        estimador.adicionar(1000.0 + segundo, ultima)
    return ultima


class TestRecuperacaoDaCurva:
    def test_recupera_tau(self):
        est = Estimador()
        alimentar(est, 600)
        estimativa = est.estimar(curva(600), FAIXA_CERVEJA)
        assert estimativa.tau_s is not None
        assert estimativa.tau_s == pytest.approx(TAU_REAL, rel=0.15)

    def test_recupera_ambiente_sem_segundo_sensor(self):
        est = Estimador()
        alimentar(est, 600)
        estimativa = est.estimar(curva(600), FAIXA_CERVEJA)
        assert estimativa.temperatura_ambiente_c is not None
        assert estimativa.temperatura_ambiente_c == pytest.approx(
            AMBIENTE_REAL, abs=1.5
        )

    def test_confianca_boa_com_curva_completa(self):
        est = Estimador()
        alimentar(est, 600)
        assert est.estimar(curva(600), FAIXA_CERVEJA).confianca is Confianca.BOA

    def test_eta_confere_com_o_valor_analitico(self):
        est = Estimador()
        alimentar(est, 600)
        atual = curva(600)
        esperado = TAU_REAL * math.log(
            (atual - AMBIENTE_REAL) / (FAIXA_CERVEJA.maximo_c - AMBIENTE_REAL)
        )
        estimativa = est.estimar(atual, FAIXA_CERVEJA)
        assert estimativa.alcancavel
        assert estimativa.segundos_restantes == pytest.approx(esperado, rel=0.25)

    def test_eta_diminui_com_o_tempo(self):
        est = Estimador()
        alimentar(est, 400)
        primeira = est.estimar(curva(400), FAIXA_CERVEJA).segundos_restantes
        alimentar_continuacao = random.Random(7)
        for segundo in range(401, 601):
            est.adicionar(
                1000.0 + segundo,
                curva(segundo) + alimentar_continuacao.uniform(-0.05, 0.05),
            )
        segunda = est.estimar(curva(600), FAIXA_CERVEJA).segundos_restantes
        assert primeira is not None and segunda is not None
        assert segunda < primeira


class TestAlvoInalcancavel:
    def test_alvo_abaixo_do_ambiente(self):
        """A bebida assintota ao ambiente: −15 °C num ambiente de −5 °C não chega."""
        est = Estimador()
        alimentar(est, 600)
        estimativa = est.estimar(curva(600), FaixaAlvo(-20.0, -15.0, "impossivel"))
        assert estimativa.alcancavel is False
        assert estimativa.segundos_restantes is None

    def test_alvo_no_proprio_ambiente_tambem_e_inalcancavel(self):
        """Chegar exatamente ao ambiente leva tempo infinito."""
        est = Estimador()
        alimentar(est, 600)
        estimativa = est.estimar(
            curva(600), FaixaAlvo(AMBIENTE_REAL - 0.5, AMBIENTE_REAL, "limite")
        )
        assert estimativa.alcancavel is False


class TestDadosInsuficientes:
    def test_tres_pontos_nao_estimam(self):
        est = Estimador()
        for segundo in range(3):
            est.adicionar(1000.0 + segundo, 20.0 - segundo)
        estimativa = est.estimar(18.0, FAIXA_CERVEJA)
        assert estimativa.confianca is Confianca.SEM_ESTIMATIVA
        assert estimativa.segundos_restantes is None

    def test_serie_curta_cai_para_aproximada(self):
        est = Estimador()
        for segundo in range(20):
            est.adicionar(1000.0 + segundo, 10.0 - 0.05 * segundo)
        estimativa = est.estimar(9.0, FAIXA_CERVEJA)
        assert estimativa.confianca is Confianca.APROXIMADA
        assert estimativa.segundos_restantes is not None
        assert estimativa.segundos_restantes > 0

    def test_aquecendo_com_alvo_frio_nao_chega(self):
        est = Estimador()
        for segundo in range(20):
            est.adicionar(1000.0 + segundo, 10.0 + 0.05 * segundo)
        estimativa = est.estimar(11.0, FAIXA_CERVEJA)
        assert estimativa.alcancavel is False


class TestJaNoPonto:
    def test_dentro_da_faixa_o_tempo_restante_e_zero(self):
        est = Estimador()
        alimentar(est, 600)
        estimativa = est.estimar(4.0, FAIXA_CERVEJA)
        assert estimativa.segundos_restantes == 0.0
        assert estimativa.alcancavel


class TestHigiene:
    def test_ignora_instante_repetido_ou_retrocedido(self):
        est = Estimador()
        est.adicionar(100.0, 10.0)
        est.adicionar(100.0, 50.0)
        est.adicionar(99.0, 50.0)
        assert est.quantidade_pontos == 1

    def test_descarta_o_que_saiu_da_janela(self):
        est = Estimador(janela_ajuste_s=60.0)
        for segundo in range(200):
            est.adicionar(float(segundo), 10.0)
        assert est.quantidade_pontos <= 62

    def test_limpar_zera(self):
        est = Estimador()
        alimentar(est, 300)
        est.limpar()
        assert est.quantidade_pontos == 0
        assert est.estimar(10.0, FAIXA_CERVEJA).confianca is Confianca.SEM_ESTIMATIVA

    def test_inclinacao_recente_e_negativa_no_resfriamento(self):
        est = Estimador()
        alimentar(est, 300)
        inc = est.inclinacao_recente()
        assert inc is not None and inc < 0
