"""Tradução do payload do nó (contrato C1) para o vocabulário do núcleo.

Duas responsabilidades, e ambas existem por um motivo concreto:

**Reconstruir a linha do tempo.** O ESP32-C3 não tem relógio — só sabe há quantos
milissegundos ligou. Cada leitura carrega esse `uptime_ms`. Ancorando a amostra
mais recente do lote no instante da chegada, as demais se posicionam para trás
pela diferença de uptime. Sem isso, um lote de meia hora represado por queda de
rede colapsaria todo no mesmo instante, e o estimador leria um degrau vertical
onde havia uma curva de resfriamento.

**Desconfiar do payload.** O firmware já valida antes de transmitir, mas a
central não tem como saber se o que chegou na rota veio de um firmware correto e
atualizado. Item malformado é descartado individualmente: perder uma amostra é
aceitável, perder o buffer inteiro de meia hora não é.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, List, Optional

from nucleo.filtro import e_valida
from nucleo.modelo import Leitura


class ErroPayload(ValueError):
    """Payload que não respeita o contrato C1 a ponto de não ser aproveitável."""


class AncoraTempo:
    """Converte o `uptime_ms` do nó em instante do relógio da central.

    Ancorar cada lote isoladamente — supondo que a leitura mais nova dele acabou
    de ser medida — só funciona quando o lote é a ponta do buffer. Quando o nó
    drena meia hora represada, ele manda vários POSTs em sequência: só o último
    satisfaz essa suposição. Os anteriores seriam empurrados para o presente, e a
    curva do período sem rede — justamente o dado que o buffer existe para
    salvar — viraria um amontoado de leituras no mesmo instante.

    A correção é tratar o `uptime_ms` como a linha do tempo verdadeira e estimar
    **um** deslocamento entre os dois relógios. Como toda leitura chega depois de
    ter sido medida, `chegada − uptime` é sempre maior ou igual ao deslocamento
    real; o **menor** valor observado é a melhor estimativa dele. Amostras
    atrasadas produzem candidatos altos, que são descartados, e por isso caem no
    passado — onde de fato aconteceram.
    """

    def __init__(self) -> None:
        self._deslocamento: dict = {}
        self._ultimo_uptime_ms: dict = {}

    def registrar(self, id_no: str, uptime_ms: int, chegada_s: float) -> None:
        """Atualiza a estimativa de deslocamento com a amostra mais fresca.

        Args:
            id_no: Nó que enviou.
            uptime_ms: Maior `uptime_ms` do lote — o menos atrasado, e portanto o
                melhor candidato.
            chegada_s: Instante em que o POST chegou.
        """
        anterior = self._ultimo_uptime_ms.get(id_no)
        if anterior is not None and uptime_ms < anterior:
            # O uptime andou para trás: o ESP32 reiniciou e o contador dele
            # voltou a zero. O deslocamento antigo passou a descrever outra
            # sessão e jogaria as leituras novas horas para trás.
            self._deslocamento.pop(id_no, None)
        self._ultimo_uptime_ms[id_no] = uptime_ms

        candidato = chegada_s - uptime_ms / 1000.0
        atual = self._deslocamento.get(id_no)
        if atual is None or candidato < atual:
            self._deslocamento[id_no] = candidato

    def situar(self, id_no: str, uptime_ms: int) -> float:
        """Posiciona uma leitura no relógio da central.

        Args:
            id_no: Nó que enviou.
            uptime_ms: `uptime_ms` da leitura.

        Returns:
            Instante correspondente, sempre menor ou igual ao da chegada.
        """
        return self._deslocamento[id_no] + uptime_ms / 1000.0


@dataclass
class PacoteTelemetria:
    """Um POST do nó já traduzido.

    Attributes:
        id_no: Identificador do nó que enviou.
        rssi_dbm: Potência do sinal reportada pelo nó, se veio.
        leituras: Amostras válidas, em ordem cronológica.
        descartadas: Quantas amostras do lote foram recusadas.
    """

    id_no: str
    rssi_dbm: Optional[int] = None
    leituras: List[Leitura] = field(default_factory=list)
    descartadas: int = 0


def interpretar(
    payload: Any,
    instante_chegada_s: float,
    ancora: Optional[AncoraTempo] = None,
) -> PacoteTelemetria:
    """Converte o corpo de `POST /api/telemetria` em leituras situadas no tempo.

    Args:
        payload: Objeto já desserializado do JSON enviado pelo nó.
        instante_chegada_s: Instante em que o POST chegou, no relógio da central
            (`nucleo.relogio.agora()`).
        ancora: Âncora compartilhada entre POSTs sucessivos. Sem ela, cada lote é
            situado isoladamente — correto para um lote solto, errado para um
            buffer drenado em vários POSTs.

    Returns:
        O pacote traduzido. Leituras recusadas não aparecem em `leituras`, mas
        são contadas em `descartadas`.

    Raises:
        ErroPayload: Se faltar `id` ou se `leituras` não for uma lista — os dois
            campos sem os quais não há nada a aproveitar.
    """
    if not isinstance(payload, dict):
        raise ErroPayload("payload precisa ser um objeto JSON")

    id_no = payload.get("id")
    if not isinstance(id_no, str) or not id_no.strip():
        raise ErroPayload("campo 'id' ausente ou vazio")

    brutas = payload.get("leituras")
    if not isinstance(brutas, list):
        raise ErroPayload("campo 'leituras' ausente ou não é uma lista")

    rssi_dbm = _inteiro_ou_none(payload.get("rssi"))

    aceitas: List[tuple] = []
    descartadas = 0
    for item in brutas:
        extraida = _extrair(item)
        if extraida is None:
            descartadas += 1
            continue
        aceitas.append(extraida)

    if not aceitas:
        return PacoteTelemetria(
            id_no=id_no, rssi_dbm=rssi_dbm, descartadas=descartadas
        )

    # O nó envia em ordem, mas ordenar aqui é barato e protege a reconstrução
    # contra um buffer circular que tenha dado a volta.
    aceitas.sort(key=lambda par: par[0])

    if ancora is None:
        ancora = AncoraTempo()

    # O `uptime_ms` do topo é o relógio do nó no instante do envio. Ele ancora
    # exatamente, porque não tem atraso de buffer embutido. Sem ele — firmware
    # antigo, ou POST montado à mão — resta supor que a leitura mais nova do lote
    # acabou de ser medida, o que só vale quando o lote é a ponta do buffer.
    uptime_do_envio = _inteiro_ou_none(payload.get("uptime_ms"))
    referencia = max(uptime_do_envio or 0, aceitas[-1][0])
    ancora.registrar(id_no, referencia, instante_chegada_s)

    leituras = [
        Leitura(
            id_no=id_no,
            seq=seq,
            temperatura_c=temperatura_c,
            instante_s=ancora.situar(id_no, uptime_ms),
        )
        for uptime_ms, seq, temperatura_c in aceitas
    ]

    return PacoteTelemetria(
        id_no=id_no,
        rssi_dbm=rssi_dbm,
        leituras=leituras,
        descartadas=descartadas,
    )


def _extrair(item: Any) -> Optional[tuple]:
    """Valida um item do array `leituras`.

    Args:
        item: Elemento cru do array.

    Returns:
        Tupla `(uptime_ms, seq, temperatura_c)`, ou `None` se o item for
        inaproveitável — campo faltando, tipo errado ou sentinela de falha do
        DS18B20.
    """
    if not isinstance(item, dict):
        return None

    seq = _inteiro_ou_none(item.get("seq"))
    uptime_ms = _inteiro_ou_none(item.get("uptime_ms"))
    if seq is None or uptime_ms is None or seq < 0 or uptime_ms < 0:
        return None

    temperatura = item.get("t")
    # `bool` é subclasse de `int` em Python: sem esta guarda, `true` viraria 1 °C.
    if isinstance(temperatura, bool) or not isinstance(temperatura, (int, float)):
        return None

    temperatura_c = float(temperatura)
    if not e_valida(temperatura_c):
        return None

    return uptime_ms, seq, temperatura_c


def _inteiro_ou_none(valor: Any) -> Optional[int]:
    """Converte para `int` aceitando apenas números de verdade."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    return int(valor)
