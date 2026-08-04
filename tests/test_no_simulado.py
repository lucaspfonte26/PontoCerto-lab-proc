"""Verificação do nó virtual.

Ele é uma ferramenta de desenvolvimento, mas é também o nó que a banca vai ver
se a bancada falhar na hora da demonstração — e o único jeito de exercitar a
central antes de o hardware estar pronto. Um simulador que mente sobre o
contrato ou sobre a física esconde defeito em vez de revelar.
"""

import math

import pytest

from ferramentas.no_simulado import (
    MAX_LEITURAS_POR_POST,
    TEMPERATURA_SENTINELA_C,
    Lata,
    NoSimulado,
)
from infra.receptor import AncoraTempo, interpretar
from nucleo.estimador import Estimador
from nucleo.modelo import FaixaAlvo


def montar(tau_s=300.0, ruido_c=0.0, **extra):
    """Nó virtual com curva determinística, salvo quando o teste pede ruído."""
    lata = Lata(inicial_c=25.0, ambiente_c=-5.0, tau_s=tau_s, ruido_c=ruido_c, semente=7)
    return NoSimulado(lata, id_no="lata01", semente=7, **extra)


def encher_janela(no, inicio_s=0.0):
    """Roda a mediana até ela começar a produzir, como o firmware faz no boot."""
    for i in range(no.janela_mediana):
        no.medir(inicio_s + i)


class TestFisica:
    def test_comeca_na_temperatura_inicial(self):
        lata = Lata(inicial_c=25.0, ambiente_c=-5.0, tau_s=300.0, ruido_c=0.0)
        assert lata.temperatura_em(0.0) == pytest.approx(25.0)

    def test_uma_constante_de_tempo_percorre_63_por_cento(self):
        """Definição de tau: em t=tau falta 1/e da diferença inicial."""
        lata = Lata(inicial_c=25.0, ambiente_c=-5.0, tau_s=300.0, ruido_c=0.0)
        esperado = -5.0 + 30.0 * math.exp(-1.0)
        assert lata.temperatura_em(300.0) == pytest.approx(esperado)

    def test_converge_para_o_ambiente(self):
        lata = Lata(inicial_c=25.0, ambiente_c=-5.0, tau_s=300.0, ruido_c=0.0)
        assert lata.temperatura_em(10_000.0) == pytest.approx(-5.0, abs=0.01)

    def test_tau_nao_pode_ser_zero(self):
        with pytest.raises(ValueError):
            Lata(tau_s=0.0)

    def test_semente_repete_a_curva(self):
        """Sem reprodutibilidade não dá para comparar duas execuções."""
        a = Lata(tau_s=300.0, ruido_c=0.3, semente=42)
        b = Lata(tau_s=300.0, ruido_c=0.3, semente=42)
        assert [a.temperatura_em(t) for t in range(20)] == [
            b.temperatura_em(t) for t in range(20)
        ]


class TestAmostragem:
    def test_nao_transmite_antes_de_encher_a_janela(self):
        """O firmware também espera a mediana ter centro antes de falar."""
        no = montar()
        assert [no.medir(float(i)) for i in range(4)] == [None] * 4
        assert no.medir(4.0) is not None

    def test_seq_e_monotonico(self):
        no = montar()
        encher_janela(no)
        for i in range(5, 15):
            no.medir(float(i))
        assert [a.seq for a in no.buffer] == list(range(len(no.buffer)))

    def test_uptime_acompanha_o_instante_medido(self):
        no = montar()
        encher_janela(no)
        amostra = no.medir(37.0)
        assert amostra.uptime_ms == 37_000

    def test_sentinela_nao_contamina_a_mediana(self):
        """-127 C é ausência de leitura, não uma leitura fria.

        Deixá-la entrar na janela puxaria as cinco amostras seguintes para baixo
        e a central veria um degrau que a lata nunca deu.
        """
        no = montar()
        encher_janela(no)
        assert no.medir(5.0, sentinela=True).temperatura_c == TEMPERATURA_SENTINELA_C
        seguinte = no.medir(6.0)
        assert seguinte.temperatura_c > 20.0

    def test_buffer_e_circular(self):
        no = montar(capacidade=10)
        encher_janela(no)
        for i in range(5, 40):
            no.medir(float(i))
        assert len(no.buffer) == 10
        assert no.descartadas_por_estouro > 0


class TestTransmissao:
    def test_lote_respeita_o_teto_do_firmware(self):
        no = montar()
        for i in range(200):
            no.medir(float(i))
        assert len(no.proximo_lote()) == MAX_LEITURAS_POR_POST

    def test_lote_sai_do_mais_antigo_para_o_mais_novo(self):
        no = montar()
        for i in range(120):
            no.medir(float(i))
        lote = no.proximo_lote()
        assert lote[0].seq == 0
        assert [a.seq for a in lote] == sorted(a.seq for a in lote)

    def test_lote_so_some_do_buffer_depois_de_confirmado(self):
        """POST que falhou não pode levar o dado junto."""
        no = montar()
        for i in range(70):
            no.medir(float(i))
        antes = len(no.buffer)
        no.proximo_lote()
        assert len(no.buffer) == antes

        no.confirmar(MAX_LEITURAS_POR_POST)
        assert len(no.buffer) == antes - MAX_LEITURAS_POR_POST

    def test_payload_respeita_o_contrato_c1(self):
        no = montar()
        encher_janela(no)
        payload = no.montar_payload(no.proximo_lote(), uptime_ms=4_000)

        assert set(payload) == {"id", "rssi", "uptime_ms", "leituras"}
        assert payload["id"] == "lata01"
        assert set(payload["leituras"][0]) == {"seq", "t", "uptime_ms"}

    def test_a_central_entende_o_que_o_no_manda(self):
        """O teste que dá sentido a todos os outros deste arquivo."""
        no = montar()
        for i in range(10):
            no.medir(float(i))
        payload = no.montar_payload(no.proximo_lote(), uptime_ms=9_000)

        pacote = interpretar(payload, instante_chegada_s=1_000.0, ancora=AncoraTempo())

        assert pacote.id_no == "lata01"
        assert pacote.descartadas == 0
        assert len(pacote.leituras) == 6
        assert [l.instante_s for l in pacote.leituras] == sorted(
            l.instante_s for l in pacote.leituras
        )


class TestDreno:
    def test_queda_de_rede_preserva_a_curva(self):
        """O cenário inteiro: 300 s sem rede, dreno em lotes, curva intacta.

        É o motivo de o buffer existir. Se a linha do tempo não sobrevivesse ao
        dreno, o experimento do congelador — que é a evidência experimental da
        entrega 3 — não teria como ser feito.
        """
        no = montar(tau_s=300.0)
        for segundo in range(305):
            no.medir(float(segundo))

        ancora = AncoraTempo()
        chegada = 10_000.0
        recebidas = []
        while no.buffer:
            lote = no.proximo_lote()
            uptime_envio = 305_000 + int((chegada - 10_000.0) * 1000)
            payload = no.montar_payload(lote, uptime_ms=uptime_envio)
            pacote = interpretar(payload, chegada, ancora)
            recebidas.extend(pacote.leituras)
            no.confirmar(len(lote))
            chegada += 1.0

        assert len(recebidas) == 301
        instantes = [l.instante_s for l in recebidas]
        assert instantes == sorted(instantes), "o dreno embaralhou a linha do tempo"
        # 300 s de curva têm de continuar ocupando 300 s depois de recebidos.
        assert instantes[-1] - instantes[0] == pytest.approx(300.0, abs=1.0)

    def test_o_estimador_recupera_tau_da_curva_simulada(self):
        """Fecha o laço: a física que o nó gera é a que a central lê de volta."""
        no = montar(tau_s=300.0, ruido_c=0.02)
        for segundo in range(600):
            no.medir(float(segundo))

        estimador = Estimador()
        for amostra in no.buffer:
            estimador.adicionar(amostra.uptime_ms / 1000.0, amostra.temperatura_c)

        estimativa = estimador.estimar(
            no.buffer[-1].temperatura_c, FaixaAlvo(2.0, 5.0, "cerveja")
        )

        assert estimativa.tau_s == pytest.approx(300.0, rel=0.10)
        assert estimativa.temperatura_ambiente_c == pytest.approx(-5.0, abs=1.0)
