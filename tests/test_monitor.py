"""Testes do monitor — spec §12, itens 4, 6 e 7."""

import json

import pytest

from nucleo.modelo import FaixaAlvo, Leitura, Posicao, Tendencia
from nucleo.monitor import Alerta, MonitorLata

FAIXA = FaixaAlvo(2.0, 5.0, "cerveja")


def leituras(temperaturas, seq_inicial=1, instante_inicial=1000.0, id_no="lata01"):
    """Constrói leituras a 1 Hz a partir de uma lista de temperaturas."""
    return [
        Leitura(
            id_no=id_no,
            seq=seq_inicial + i,
            temperatura_c=temperatura,
            instante_s=instante_inicial + i,
        )
        for i, temperatura in enumerate(temperaturas)
    ]


def monitor(**kwargs) -> MonitorLata:
    return MonitorLata("lata01", FAIXA, **kwargs)


class TestPerdaDePacotes:
    def test_sequencia_completa_nao_perde(self):
        m = monitor()
        m.registrar(leituras([7.0] * 10))
        estado = m.estado(agora_s=1010.0)
        assert estado.enlace.pacotes_recebidos == 10
        assert estado.enlace.pacotes_perdidos == 0
        assert estado.enlace.perda_percentual == pytest.approx(0.0)

    def test_lacuna_de_seq_e_contabilizada(self):
        m = monitor()
        m.registrar(
            [
                Leitura("lata01", 1, 7.0, 1000.0),
                Leitura("lata01", 2, 7.0, 1001.0),
                Leitura("lata01", 5, 7.0, 1002.0),
            ]
        )
        estado = m.estado(agora_s=1003.0)
        assert estado.enlace.pacotes_recebidos == 3
        assert estado.enlace.pacotes_perdidos == 2

    def test_perda_percentual(self):
        """seq 1 e 4: dois recebidos, dois perdidos (2 e 3) — metade do tráfego."""
        m = monitor()
        m.registrar(
            [Leitura("lata01", 1, 7.0, 1000.0), Leitura("lata01", 4, 7.0, 1001.0)]
        )
        estado = m.estado(agora_s=1002.0)
        assert estado.enlace.pacotes_perdidos == 2
        assert estado.enlace.perda_percentual == pytest.approx(50.0)

    def test_reinicio_do_no_zera_contadores(self):
        """`seq` voltando para trás só pode significar que o ESP32 reiniciou."""
        m = monitor()
        m.registrar(
            [
                Leitura("lata01", 1, 7.0, 1000.0),
                Leitura("lata01", 2, 7.0, 1001.0),
                Leitura("lata01", 9, 7.0, 1002.0),
            ]
        )
        m.registrar(
            [
                Leitura("lata01", 0, 7.0, 1010.0),
                Leitura("lata01", 1, 7.0, 1011.0),
            ]
        )
        estado = m.estado(agora_s=1012.0)
        assert estado.enlace.pacotes_recebidos == 2
        assert estado.enlace.pacotes_perdidos == 0

    def test_rssi_do_pacote_chega_ao_estado(self):
        m = monitor()
        m.registrar(leituras([7.0]), rssi_dbm=-58)
        assert m.estado(agora_s=1001.0).enlace.rssi_dbm == -58


class TestFiltragem:
    def test_pico_isolado_nao_muda_a_posicao(self):
        m = monitor(janela_mediana=5)
        m.registrar(leituras([9.0] * 5))
        assert m.estado(agora_s=1005.0).posicao is Posicao.QUENTE_DEMAIS
        m.registrar(leituras([4.0], seq_inicial=6, instante_inicial=1005.0))
        assert m.estado(agora_s=1006.0).posicao is Posicao.QUENTE_DEMAIS

    def test_temperatura_exposta_e_a_filtrada(self):
        m = monitor(janela_mediana=5)
        m.registrar(leituras([7.0, 7.0, 7.0, 7.0, 30.0]))
        assert m.estado(agora_s=1005.0).temperatura_c == pytest.approx(7.0)


class TestAlertas:
    def test_chegada_ao_ponto_alerta_uma_vez(self):
        m = monitor(janela_mediana=5)
        assert m.registrar(leituras([9.0] * 6)) == []
        alertas = m.registrar(
            leituras([4.0] * 6, seq_inicial=7, instante_inicial=1006.0)
        )
        assert alertas == [Alerta.CHEGOU_NO_PONTO]
        seguintes = m.registrar(
            leituras([4.0] * 6, seq_inicial=13, instante_inicial=1012.0)
        )
        assert seguintes == []

    def test_alerta_dispara_dentro_do_lote(self):
        """Um lote represado de meia hora não pode engolir a transição."""
        m = monitor(janela_mediana=5)
        m.registrar(leituras([9.0] * 6))
        alertas = m.registrar(
            leituras([9.0] * 3 + [4.0] * 6, seq_inicial=7, instante_inicial=1006.0)
        )
        assert alertas == [Alerta.CHEGOU_NO_PONTO]

    def test_gelou_demais(self):
        m = monitor(janela_mediana=5)
        m.registrar(leituras([4.0] * 6))
        alertas = m.registrar(
            leituras([0.0] * 6, seq_inicial=7, instante_inicial=1006.0)
        )
        assert alertas == [Alerta.GELOU_DEMAIS]

    def test_esquentou_demais(self):
        m = monitor(janela_mediana=5)
        m.registrar(leituras([4.0] * 6))
        alertas = m.registrar(
            leituras([12.0] * 6, seq_inicial=7, instante_inicial=1006.0)
        )
        assert alertas == [Alerta.ESQUENTOU_DEMAIS]

    def test_primeira_classificacao_nao_alerta(self):
        """Bebida já gelada quando a central sobe não é uma transição."""
        m = monitor(janela_mediana=5)
        assert m.registrar(leituras([4.0] * 6)) == []

    def test_volta_de_offline_nao_alerta(self):
        """Senão cada piscada do Wi-Fi faria o buzzer tocar — RNF04."""
        m = monitor(janela_mediana=5, timeout_offline_s=10.0)
        m.registrar(leituras([4.0] * 6))
        m.estado(agora_s=2000.0)
        assert m.estado(agora_s=2000.0).posicao is Posicao.OFFLINE
        alertas = m.registrar(
            leituras([4.0] * 6, seq_inicial=7, instante_inicial=2001.0)
        )
        assert alertas == []


class TestEstado:
    def test_sem_leitura_nenhuma(self):
        estado = monitor().estado(agora_s=1000.0)
        assert estado.posicao is Posicao.SEM_DADOS
        assert estado.temperatura_c is None
        assert estado.enlace.segundos_desde_ultima is None
        assert estado.enlace.segundos_desde_contato is None

    def test_offline_e_falta_de_contato_e_nao_dado_velho(self):
        """O nó drenando o buffer está online entregando medição antiga.

        Declará-lo offline no instante em que o sinal voltou diria ao usuário o
        oposto do que está acontecendo.
        """
        m = monitor(timeout_offline_s=10.0)
        # Leituras de três minutos atrás, entregues agora.
        m.registrar(
            leituras([7.0] * 5, instante_inicial=820.0), instante_contato_s=1000.0
        )
        estado = m.estado(agora_s=1000.0)
        assert estado.posicao is not Posicao.OFFLINE
        assert estado.enlace.segundos_desde_contato == pytest.approx(0.0)
        assert estado.enlace.segundos_desde_ultima == pytest.approx(176.0)

    def test_silencio_apos_o_dreno_ainda_leva_a_offline(self):
        m = monitor(timeout_offline_s=10.0)
        m.registrar(
            leituras([7.0] * 5, instante_inicial=820.0), instante_contato_s=1000.0
        )
        assert m.estado(agora_s=1060.0).posicao is Posicao.OFFLINE

    def test_offline_por_timeout(self):
        m = monitor(timeout_offline_s=10.0)
        m.registrar(leituras([7.0] * 5))
        estado = m.estado(agora_s=1035.0)
        assert estado.posicao is Posicao.OFFLINE
        assert estado.enlace.segundos_desde_ultima == pytest.approx(31.0)

    def test_offline_nao_congela_o_ultimo_valor(self):
        """Mostrar 7,4 °C parado é pior que dizer 'sem sinal' — spec §11."""
        m = monitor(timeout_offline_s=10.0)
        m.registrar(leituras([7.0] * 5))
        assert m.estado(agora_s=1035.0).temperatura_c is None

    def test_tendencia_de_resfriamento(self):
        m = monitor(janela_mediana=3)
        m.registrar(leituras([20.0 - 0.05 * i for i in range(40)]))
        assert m.estado(agora_s=1040.0).tendencia is Tendencia.ESFRIANDO

    def test_faixa_acompanha_o_estado(self):
        m = monitor()
        nova = FaixaAlvo(8.0, 12.0, "vinho_branco")
        m.definir_faixa(nova)
        m.registrar(leituras([10.0] * 5))
        estado = m.estado(agora_s=1005.0)
        assert estado.faixa == nova
        assert estado.posicao is Posicao.NO_PONTO

    def test_estado_e_serializavel(self):
        """Contrato C3: o que o núcleo produz tem de virar JSON sem tratamento."""
        m = monitor()
        m.registrar(leituras([7.0] * 10), rssi_dbm=-60)
        texto = json.dumps(m.estado(agora_s=1010.0).para_dicionario())
        recuperado = json.loads(texto)
        assert recuperado["id"] == "lata01"
        assert recuperado["posicao"] == "QUENTE_DEMAIS"
        assert recuperado["faixa"]["rotulo"] == "cerveja"

    def test_estimativa_aparece_no_estado(self):
        m = monitor(janela_mediana=3)
        m.registrar(leituras([20.0 - 0.05 * i for i in range(60)]))
        estimativa = m.estado(agora_s=1060.0).estimativa
        assert estimativa.segundos_restantes is not None
        assert estimativa.segundos_restantes > 0
