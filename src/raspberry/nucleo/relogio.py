"""Relógio monotônico expresso em época Unix.

O Raspberry Pi 3 não tem relógio de tempo real: ele acorda com a data errada e a
corrige quando (e se) alcança um servidor NTP. Como a central é o ponto de acesso
da rede e fica sem internet, essa correção pode chegar no meio de uma medição — e
um salto de vários minutos no `time.time()` destruiria a curva de resfriamento,
que é toda construída sobre diferenças de tempo.

A solução é amostrar as duas fontes uma única vez, na importação, e daí em diante
contar sempre pelo `monotonic`. O resultado tem a robustez do relógio monotônico
e a legibilidade de um carimbo Unix — o que importa para gravar no banco e para
comparar séries entre reinícios da central.
"""

from __future__ import annotations

import time

_T0_UNIX = time.time()
_T0_MONOTONICO = time.monotonic()


def agora() -> float:
    """Instante atual em segundos desde a época Unix.

    Returns:
        Carimbo de tempo imune a ajustes de relógio, porque avança pelo
        `time.monotonic()` a partir de uma âncora tomada na importação.
    """
    return _T0_UNIX + (time.monotonic() - _T0_MONOTONICO)
