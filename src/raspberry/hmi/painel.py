"""Painel local: LCD, buzzer e LED reagindo ao estado da bebida.

O painel é a razão de a central existir. A lata pode estar num congelador
fechado, num cooler, do outro lado da sala — e é justamente ali que ninguém
ouviria um buzzer preso ao nó. O aviso precisa sair onde a *pessoa* está.

A formatação vive numa função pura (`formatar`), separada do acionamento do
hardware. É o que permite testar cada linha do LCD sem Raspberry ligado.
"""

from __future__ import annotations

import logging
from typing import Iterable, Optional, Tuple

from nucleo.modelo import Confianca, EstadoLata, Posicao, Tendencia
from nucleo.monitor import Alerta

_log = logging.getLogger(__name__)

# Sem acento: a ROM do LCD1602 não tem os caracteres acentuados e imprimiria
# lixo no lugar deles.
ROTULO_POSICAO = {
    Posicao.QUENTE_DEMAIS: "QUENTE",
    Posicao.NO_PONTO: "NO PONTO",
    Posicao.GELADA_DEMAIS: "GELADA",
}

SETA_TENDENCIA = {
    Tendencia.ESFRIANDO: "v",
    Tendencia.ESQUENTANDO: "^",
    Tendencia.ESTAVEL: "=",
}

LARGURA_MENSAGEM = 14


def formatar_duracao(segundos: float) -> str:
    """Traduz segundos para uma etiqueta curta que caiba no LCD.

    Args:
        segundos: Tempo restante.

    Returns:
        Texto como `"45s"`, `"12min"` ou `"2h10"`.
    """
    total = int(max(0.0, segundos))
    if total < 60:
        return f"{total}s"
    if total < 3600:
        return f"{total // 60}min"
    return f"{total // 3600}h{(total % 3600) // 60:02d}"


def formatar(estado: EstadoLata) -> Tuple[str, str]:
    """Monta as duas linhas do LCD para um estado.

    Função pura: é o que os testes verificam, sem tocar em hardware.

    Args:
        estado: Estado atual do sistema.

    Returns:
        Par `(linha1, linha2)`, cada uma com no máximo 16 caracteres ASCII.
    """
    if estado.posicao is Posicao.SEM_DADOS:
        return "PONTOCERTO", "AGUARDANDO NO"
    if estado.posicao is Posicao.OFFLINE:
        return "PONTOCERTO", "SEM SINAL DO NO"

    temperatura = estado.temperatura_c if estado.temperatura_c is not None else 0.0
    rotulo = ROTULO_POSICAO.get(estado.posicao, "")
    linha1 = f"{temperatura:5.1f}C{rotulo:>10}"

    seta = SETA_TENDENCIA.get(estado.tendencia, "=")
    return linha1, f"{seta} {_mensagem(estado):<{LARGURA_MENSAGEM}}"


def _mensagem(estado: EstadoLata) -> str:
    """Texto da segunda linha: o que o usuário quer saber agora.

    Args:
        estado: Estado atual.

    Returns:
        Frase de no máximo `LARGURA_MENSAGEM` caracteres.
    """
    if estado.posicao is Posicao.NO_PONTO:
        return "NO PONTO!"

    estimativa = estado.estimativa
    if not estimativa.alcancavel:
        return "NAO VAI CHEGAR"
    if estimativa.confianca is Confianca.SEM_ESTIMATIVA:
        return "CALCULANDO..."
    if estimativa.segundos_restantes is None:
        return "CALCULANDO..."

    # O til avisa que a conta veio da extrapolação linear, e não do ajuste da
    # curva. Esconder isso seria vender precisão que o dado ainda não tem.
    marca = "~" if estimativa.confianca is Confianca.APROXIMADA else ""
    return f"{marca}FALTAM {formatar_duracao(estimativa.segundos_restantes)}"


class Painel:
    """Aciona LCD, buzzer e LED a partir do estado e dos alertas."""

    def __init__(self, display, buzzer, led) -> None:
        """Monta o painel.

        Args:
            display: Instância de `drivers.display.Display`.
            buzzer: Instância de `drivers.buzzer.Buzzer`.
            led: Instância de `drivers.led.LedStatus`.
        """
        self.display = display
        self.buzzer = buzzer
        self.led = led
        self._ultima_posicao: Optional[Posicao] = None

    def mensagem(self, linha1: str, linha2: str = "") -> None:
        """Escreve texto livre no LCD — usado no arranque e no encerramento.

        Args:
            linha1: Linha superior.
            linha2: Linha inferior.
        """
        self.display.mostrar(linha1, linha2)

    def atualizar(self, estado: EstadoLata) -> None:
        """Reflete o estado no LCD e no LED.

        Args:
            estado: Estado atual do sistema.
        """
        self.display.mostrar(*formatar(estado))

        # O LED só é mexido quando a posição muda. Reacionar a 1 Hz derrubaria e
        # recriaria a thread de piscada sessenta vezes por minuto.
        if estado.posicao is not self._ultima_posicao:
            self._ultima_posicao = estado.posicao
            if estado.posicao is Posicao.NO_PONTO:
                self.led.ligar()
            else:
                self.led.desligar()

    def alertar(self, alertas: Iterable[Alerta]) -> None:
        """Emite som e luz para os alertas recebidos.

        Args:
            alertas: Alertas devolvidos por `MonitorLata.registrar`. Como eles só
                aparecem na borda da transição, cada aviso toca uma única vez.
        """
        for alerta in alertas:
            _log.info("alerta: %s", alerta.value)
            if alerta is Alerta.CHEGOU_NO_PONTO:
                self.buzzer.bipes(3)
                self.led.ligar()
            elif alerta is Alerta.GELOU_DEMAIS:
                self.buzzer.tom_grave()
                self.led.piscar(5)
            elif alerta is Alerta.ESQUENTOU_DEMAIS:
                self.buzzer.bipes(1)
                self.led.desligar()

    def fechar(self) -> None:
        """Desliga tudo e libera os periféricos."""
        self.buzzer.fechar()
        self.led.fechar()
        self.display.fechar()
