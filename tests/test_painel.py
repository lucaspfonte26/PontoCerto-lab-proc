"""Testes do painel local.

O LCD1602 não avisa quando o texto não cabe nem quando o caractere não existe na
ROM: ele simplesmente escreve lixo. Esses testes transformam as duas restrições
físicas do display em verificação automática.
"""

import pytest

from drivers.buzzer import Buzzer
from drivers.display import COLUNAS, Display
from drivers.led import LedStatus
from hmi.painel import Painel, formatar, formatar_duracao
from nucleo.modelo import (
    Confianca,
    EstadoLata,
    Estimativa,
    FaixaAlvo,
    Posicao,
    Tendencia,
)
from nucleo.monitor import Alerta

FAIXA = FaixaAlvo(2.0, 5.0, "cerveja")


def estado(posicao, temperatura=None, estimativa=None, tendencia=Tendencia.ESTAVEL):
    return EstadoLata(
        id_no="lata01",
        temperatura_c=temperatura,
        posicao=posicao,
        tendencia=tendencia,
        faixa=FAIXA,
        estimativa=estimativa or Estimativa(),
    )


TODOS_OS_ESTADOS = [
    estado(Posicao.SEM_DADOS),
    estado(Posicao.OFFLINE),
    estado(Posicao.NO_PONTO, 4.0, tendencia=Tendencia.ESTAVEL),
    estado(
        Posicao.QUENTE_DEMAIS,
        12.3,
        Estimativa(720.0, True, Confianca.BOA, 900.0, -5.0),
        Tendencia.ESFRIANDO,
    ),
    estado(
        Posicao.QUENTE_DEMAIS,
        12.3,
        Estimativa(None, False, Confianca.BOA, 900.0, 20.0),
        Tendencia.ESTAVEL,
    ),
    estado(
        Posicao.GELADA_DEMAIS,
        -1.5,
        Estimativa(90.0, True, Confianca.APROXIMADA),
        Tendencia.ESQUENTANDO,
    ),
    estado(Posicao.QUENTE_DEMAIS, -12.5, Estimativa(3999.0, True, Confianca.BOA)),
]


class TestRestricoesDoLCD:
    @pytest.mark.parametrize("est", TODOS_OS_ESTADOS)
    def test_nunca_estoura_16_colunas(self, est):
        for linha in formatar(est):
            assert len(linha) <= COLUNAS, f"{linha!r} tem {len(linha)} caracteres"

    @pytest.mark.parametrize("est", TODOS_OS_ESTADOS)
    def test_e_ascii_puro(self, est):
        """A ROM do LCD1602 não tem acentuação."""
        for linha in formatar(est):
            assert linha.isascii(), f"{linha!r} tem caractere fora do ASCII"


class TestConteudo:
    def test_sem_dados(self):
        assert formatar(estado(Posicao.SEM_DADOS)) == (
            "PONTOCERTO",
            "AGUARDANDO NO",
        )

    def test_offline_nao_mostra_temperatura(self):
        linha1, linha2 = formatar(estado(Posicao.OFFLINE))
        assert "SEM SINAL" in linha2
        assert "C" not in linha1.replace("PONTOCERTO", "")

    def test_no_ponto(self):
        linha1, linha2 = formatar(estado(Posicao.NO_PONTO, 4.0))
        assert "4.0C" in linha1
        assert "NO PONTO" in linha1
        assert "NO PONTO!" in linha2

    def test_eta_com_tendencia(self):
        linha1, linha2 = formatar(
            estado(
                Posicao.QUENTE_DEMAIS,
                12.3,
                Estimativa(720.0, True, Confianca.BOA),
                Tendencia.ESFRIANDO,
            )
        )
        assert "12.3C" in linha1
        assert "QUENTE" in linha1
        assert linha2.startswith("v ")
        assert "FALTAM 12min" in linha2

    def test_aproximada_ganha_til(self):
        _, linha2 = formatar(
            estado(
                Posicao.QUENTE_DEMAIS, 12.0, Estimativa(90.0, True, Confianca.APROXIMADA)
            )
        )
        assert "~FALTAM" in linha2

    def test_inalcancavel(self):
        _, linha2 = formatar(
            estado(
                Posicao.QUENTE_DEMAIS, 25.0, Estimativa(None, False, Confianca.BOA)
            )
        )
        assert "NAO VAI CHEGAR" in linha2

    def test_sem_estimativa(self):
        _, linha2 = formatar(estado(Posicao.QUENTE_DEMAIS, 25.0))
        assert "CALCULANDO" in linha2


class TestFormatarDuracao:
    @pytest.mark.parametrize(
        "segundos,esperado",
        [
            (0.0, "0s"),
            (45.0, "45s"),
            (59.9, "59s"),
            (60.0, "1min"),
            (720.0, "12min"),
            (3599.0, "59min"),
            (3600.0, "1h00"),
            (7830.0, "2h10"),
            (-5.0, "0s"),
        ],
    )
    def test_traduz(self, segundos, esperado):
        assert formatar_duracao(segundos) == esperado


class TestPainel:
    @pytest.fixture
    def painel(self):
        p = Painel(
            Display(simulado=True),
            Buzzer(simulado=True),
            LedStatus(simulado=True),
        )
        yield p
        p.fechar()

    def test_atualizar_escreve_no_display(self, painel):
        painel.atualizar(estado(Posicao.NO_PONTO, 4.0))
        assert "NO PONTO" in painel.display.linhas[0]

    def test_led_acende_no_ponto_e_apaga_fora(self, painel):
        painel.atualizar(estado(Posicao.NO_PONTO, 4.0))
        assert painel.led.aceso
        painel.atualizar(estado(Posicao.QUENTE_DEMAIS, 12.0))
        assert not painel.led.aceso

    def test_alerta_nao_bloqueia(self, painel):
        painel.alertar([Alerta.CHEGOU_NO_PONTO])
        assert painel.led.aceso

    def test_alertar_sem_alertas_e_inofensivo(self, painel):
        painel.alertar([])

    def test_mensagem_livre(self, painel):
        painel.mensagem("IP DA CENTRAL", "10.42.0.1:8000")
        assert "10.42.0.1" in painel.display.linhas[1]
