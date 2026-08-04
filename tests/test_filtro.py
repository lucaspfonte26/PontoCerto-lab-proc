"""Testes de validação e filtragem — spec §12, itens 1 e 2."""

import pytest

from nucleo.filtro import (
    FalhaLeitura,
    MedianaMovel,
    e_valida,
    inclinacao,
    regressao,
    validar,
)


class TestValidar:
    """Os sentinelas do DS18B20 enganam porque parecem números legítimos."""

    def test_desconectado(self):
        assert validar(-127.0) is FalhaLeitura.DESCONECTADO

    def test_reset(self):
        assert validar(85.0) is FalhaLeitura.RESET

    def test_quente_demais_para_bebida(self):
        assert validar(70.0) is FalhaLeitura.IMPLAUSIVEL

    def test_fria_demais_para_bebida(self):
        assert validar(-40.0) is FalhaLeitura.IMPLAUSIVEL

    def test_leitura_boa(self):
        assert validar(7.42) is FalhaLeitura.NENHUMA
        assert e_valida(7.42)

    def test_84_graus_nao_e_sentinela(self):
        """84 °C é implausível, mas não é o sentinela de reset."""
        assert validar(84.0) is FalhaLeitura.IMPLAUSIVEL

    def test_limites_da_faixa_plausivel_sao_inclusivos(self):
        assert validar(-30.0) is FalhaLeitura.NENHUMA
        assert validar(60.0) is FalhaLeitura.NENHUMA


class TestMedianaMovel:
    def test_pico_isolado_nao_passa(self):
        """O motivo de ser mediana e não média."""
        filtro = MedianaMovel(tamanho=5)
        for valor in (7.0, 7.1, 7.0, 7.1, 7.0):
            filtro.aplicar(valor)
        assert filtro.aplicar(45.0) == pytest.approx(7.1)

    def test_acompanha_rampa(self):
        filtro = MedianaMovel(tamanho=3)
        saidas = [filtro.aplicar(v) for v in (1.0, 2.0, 3.0, 4.0, 5.0)]
        assert saidas[-1] == pytest.approx(4.0)

    def test_util_antes_de_encher(self):
        filtro = MedianaMovel(tamanho=5)
        assert filtro.aplicar(10.0) == pytest.approx(10.0)

    def test_janela_par_e_rejeitada(self):
        with pytest.raises(ValueError):
            MedianaMovel(tamanho=4)

    def test_limpar_esvazia(self):
        filtro = MedianaMovel(tamanho=3)
        filtro.aplicar(1.0)
        filtro.aplicar(100.0)
        filtro.limpar()
        assert filtro.aplicar(5.0) == pytest.approx(5.0)


class TestRegressao:
    def test_recupera_reta_exata(self):
        pontos = [(x, -2.0 * x + 5.0) for x in range(10)]
        ajuste = regressao(pontos)
        assert ajuste is not None
        assert ajuste.inclinacao == pytest.approx(-2.0)
        assert ajuste.intercepto == pytest.approx(5.0)
        assert ajuste.r2 == pytest.approx(1.0)

    def test_reta_vertical_nao_tem_ajuste(self):
        assert regressao([(3.0, 1.0), (3.0, 2.0), (3.0, 9.0)]) is None

    def test_poucos_pontos(self):
        assert regressao([(1.0, 1.0)]) is None

    def test_serie_constante_tem_r2_definido(self):
        """Sem variação em y, o ajuste é perfeito e a inclinação é zero."""
        ajuste = regressao([(x, 4.0) for x in range(5)])
        assert ajuste is not None
        assert ajuste.inclinacao == pytest.approx(0.0)
        assert ajuste.r2 == pytest.approx(1.0)

    def test_ruido_derruba_r2(self):
        pontos = [(0.0, 0.0), (1.0, 5.0), (2.0, 1.0), (3.0, 6.0), (4.0, 2.0)]
        ajuste = regressao(pontos)
        assert ajuste is not None
        assert ajuste.r2 < 0.5

    def test_inclinacao_delega_para_regressao(self):
        pontos = [(x, 3.0 * x) for x in range(5)]
        assert inclinacao(pontos) == pytest.approx(3.0)
        assert inclinacao([(1.0, 1.0)]) is None
