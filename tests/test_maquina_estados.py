"""Testes da máquina de estados — spec §12, itens 5, 6 e 7."""

import pytest

from nucleo.maquina_estados import (
    MaquinaEstados,
    Transicao,
    classificar_tendencia,
)
from nucleo.modelo import FaixaAlvo, Posicao, Tendencia

FAIXA = FaixaAlvo(2.0, 5.0, "cerveja")


def maquina(**kwargs) -> MaquinaEstados:
    return MaquinaEstados(FAIXA, **kwargs)


class TestClassificacaoBasica:
    def test_comeca_sem_dados(self):
        assert maquina().posicao is Posicao.SEM_DADOS

    def test_entra_no_ponto(self):
        m = maquina()
        transicao = m.atualizar(4.0, segundos_desde_ultima=1.0)
        assert m.posicao is Posicao.NO_PONTO
        assert transicao == Transicao(Posicao.SEM_DADOS, Posicao.NO_PONTO)

    def test_quente_demais(self):
        m = maquina()
        m.atualizar(12.0, segundos_desde_ultima=1.0)
        assert m.posicao is Posicao.QUENTE_DEMAIS

    def test_gelada_demais(self):
        m = maquina()
        m.atualizar(1.5, segundos_desde_ultima=1.0)
        assert m.posicao is Posicao.GELADA_DEMAIS

    def test_limites_da_faixa_contam_como_no_ponto(self):
        m = maquina()
        m.atualizar(2.0, segundos_desde_ultima=1.0)
        assert m.posicao is Posicao.NO_PONTO
        m2 = maquina()
        m2.atualizar(5.0, segundos_desde_ultima=1.0)
        assert m2.posicao is Posicao.NO_PONTO


class TestHisterese:
    """Sem histerese, bebida parada na fronteira faz o buzzer tocar em looping."""

    def test_oscilacao_na_fronteira_nao_sai_do_ponto(self):
        m = maquina(histerese_c=0.3)
        m.atualizar(4.0, segundos_desde_ultima=1.0)
        for temperatura in (4.9, 5.1, 4.9, 5.2, 5.05, 4.95):
            assert m.atualizar(temperatura, segundos_desde_ultima=1.0) is None
            assert m.posicao is Posicao.NO_PONTO

    def test_sai_do_ponto_ao_ultrapassar_a_histerese(self):
        m = maquina(histerese_c=0.3)
        m.atualizar(4.0, segundos_desde_ultima=1.0)
        transicao = m.atualizar(5.4, segundos_desde_ultima=1.0)
        assert m.posicao is Posicao.QUENTE_DEMAIS
        assert transicao == Transicao(Posicao.NO_PONTO, Posicao.QUENTE_DEMAIS)

    def test_sai_do_ponto_para_baixo(self):
        m = maquina(histerese_c=0.3)
        m.atualizar(3.0, segundos_desde_ultima=1.0)
        m.atualizar(1.6, segundos_desde_ultima=1.0)
        assert m.posicao is Posicao.GELADA_DEMAIS

    def test_borda_exata_da_histerese_ainda_esta_dentro(self):
        m = maquina(histerese_c=0.3)
        m.atualizar(4.0, segundos_desde_ultima=1.0)
        m.atualizar(5.3, segundos_desde_ultima=1.0)
        assert m.posicao is Posicao.NO_PONTO

    def test_histerese_nao_atrasa_a_entrada(self):
        """A histerese segura a saída, nunca a entrada — o alerta não pode atrasar."""
        m = maquina(histerese_c=0.3)
        m.atualizar(9.0, segundos_desde_ultima=1.0)
        m.atualizar(5.0, segundos_desde_ultima=1.0)
        assert m.posicao is Posicao.NO_PONTO


class TestTransicoes:
    def test_transicao_so_na_borda(self):
        m = maquina()
        assert m.atualizar(12.0, segundos_desde_ultima=1.0) is not None
        assert m.atualizar(11.5, segundos_desde_ultima=1.0) is None
        assert m.atualizar(11.0, segundos_desde_ultima=1.0) is None

    def test_troca_de_faixa_reavalia(self):
        m = maquina()
        m.atualizar(10.0, segundos_desde_ultima=1.0)
        assert m.posicao is Posicao.QUENTE_DEMAIS
        m.definir_faixa(FaixaAlvo(8.0, 12.0, "vinho_branco"))
        transicao = m.atualizar(10.0, segundos_desde_ultima=1.0)
        assert m.posicao is Posicao.NO_PONTO
        assert transicao is not None


class TestOffline:
    def test_timeout_leva_a_offline(self):
        m = maquina(timeout_offline_s=10.0)
        m.atualizar(4.0, segundos_desde_ultima=1.0)
        transicao = m.atualizar(None, segundos_desde_ultima=30.0)
        assert m.posicao is Posicao.OFFLINE
        assert transicao == Transicao(Posicao.NO_PONTO, Posicao.OFFLINE)

    def test_offline_tem_prioridade_sobre_a_temperatura(self):
        """Dado velho não vira estado atual: melhor dizer 'sem sinal'."""
        m = maquina(timeout_offline_s=10.0)
        m.atualizar(4.0, segundos_desde_ultima=1.0)
        m.atualizar(4.0, segundos_desde_ultima=45.0)
        assert m.posicao is Posicao.OFFLINE

    def test_volta_de_offline_reclassifica(self):
        m = maquina(timeout_offline_s=10.0)
        m.atualizar(4.0, segundos_desde_ultima=1.0)
        m.atualizar(None, segundos_desde_ultima=30.0)
        m.atualizar(9.0, segundos_desde_ultima=0.5)
        assert m.posicao is Posicao.QUENTE_DEMAIS

    def test_sem_leitura_nenhuma_continua_sem_dados(self):
        m = maquina()
        assert m.atualizar(None, segundos_desde_ultima=None) is None
        assert m.posicao is Posicao.SEM_DADOS


class TestTendencia:
    def test_esfriando(self):
        assert classificar_tendencia(-0.01) is Tendencia.ESFRIANDO

    def test_esquentando(self):
        assert classificar_tendencia(0.01) is Tendencia.ESQUENTANDO

    def test_ruido_e_estavel(self):
        assert classificar_tendencia(0.0005) is Tendencia.ESTAVEL
        assert classificar_tendencia(-0.0005) is Tendencia.ESTAVEL

    def test_sem_inclinacao_e_estavel(self):
        assert classificar_tendencia(None) is Tendencia.ESTAVEL

    def test_limiar_configuravel(self):
        assert classificar_tendencia(-0.01, limiar=0.05) is Tendencia.ESTAVEL


class TestConstrucao:
    def test_histerese_negativa_e_rejeitada(self):
        with pytest.raises(ValueError):
            MaquinaEstados(FAIXA, histerese_c=-0.1)
