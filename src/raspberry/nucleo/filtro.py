"""Validação e filtragem de leituras de temperatura.

O nó já valida e filtra antes de transmitir. Repetir aqui é defesa em
profundidade: a central não pode confiar que todo payload que chega na rota
`/api/telemetria` veio de um firmware correto e atualizado.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import List, Optional, Sequence, Tuple


class FalhaLeitura(Enum):
    """Motivo pelo qual uma leitura foi recusada."""

    NENHUMA = "NENHUMA"
    DESCONECTADO = "DESCONECTADO"
    RESET = "RESET"
    IMPLAUSIVEL = "IMPLAUSIVEL"


# Sentinelas do DS18B20. São valores que o sensor devolve como SINTOMA de falha,
# não como medida — e é justamente por parecerem números legítimos que enganam.
TEMP_DESCONECTADO_C = -127.0
TEMP_RESET_C = 85.0

TEMP_MIN_PLAUSIVEL_C = -30.0
TEMP_MAX_PLAUSIVEL_C = 60.0


def validar(temperatura_c: float) -> FalhaLeitura:
    """Classifica uma leitura crua do DS18B20.

    Args:
        temperatura_c: Valor cru vindo do sensor.

    Returns:
        `FalhaLeitura.NENHUMA` se a leitura é utilizável, ou o motivo da recusa.

    Examples:
        >>> validar(7.4)
        <FalhaLeitura.NENHUMA: 'NENHUMA'>
        >>> validar(-127.0)
        <FalhaLeitura.DESCONECTADO: 'DESCONECTADO'>
        >>> validar(85.0)
        <FalhaLeitura.RESET: 'RESET'>
    """
    if temperatura_c <= TEMP_DESCONECTADO_C + 0.5:
        # O sensor não respondeu no barramento: cabo solto, pull-up ausente ou
        # curto entre dados e terra.
        return FalhaLeitura.DESCONECTADO

    if abs(temperatura_c - TEMP_RESET_C) < 0.01:
        # Valor de power-on reset do registrador. Aparece quando se lê antes de
        # a conversão terminar, ou com alimentação instável.
        return FalhaLeitura.RESET

    if not (TEMP_MIN_PLAUSIVEL_C <= temperatura_c <= TEMP_MAX_PLAUSIVEL_C):
        return FalhaLeitura.IMPLAUSIVEL

    return FalhaLeitura.NENHUMA


def e_valida(temperatura_c: float) -> bool:
    """Atalho booleano para `validar`."""
    return validar(temperatura_c) is FalhaLeitura.NENHUMA


class MedianaMovel:
    """Mediana móvel sobre uma janela deslizante.

    Mediana e não média: um pico isolado de ruído é descartado inteiro, em vez
    de ser diluído e arrastar o valor filtrado como faria a média.

    Attributes:
        tamanho: Número de amostras da janela. Ímpar, para haver centro.
    """

    def __init__(self, tamanho: int = 5) -> None:
        """Inicializa a janela.

        Args:
            tamanho: Quantidade de amostras. Deve ser ímpar e positivo.

        Raises:
            ValueError: Se o tamanho for par ou não positivo.
        """
        if tamanho <= 0 or tamanho % 2 == 0:
            raise ValueError(f"tamanho deve ser ímpar e positivo, recebido {tamanho}")
        self.tamanho = tamanho
        self._amostras: List[float] = []

    def aplicar(self, amostra: float) -> float:
        """Insere uma amostra e devolve a mediana da janela corrente.

        Enquanto a janela não encheu, a mediana é calculada sobre o que já
        existe — o filtro é útil desde a segunda amostra.

        Args:
            amostra: Novo valor.

        Returns:
            Mediana das amostras na janela.
        """
        self._amostras.append(amostra)
        if len(self._amostras) > self.tamanho:
            self._amostras.pop(0)
        ordenadas = sorted(self._amostras)
        return ordenadas[len(ordenadas) // 2]

    def limpar(self) -> None:
        """Descarta a janela. Usar quando o nó reinicia."""
        self._amostras.clear()


@dataclass(frozen=True)
class Regressao:
    """Reta ajustada por mínimos quadrados.

    Attributes:
        inclinacao: Coeficiente angular `a` de `y = a·x + c`.
        intercepto: Coeficiente linear `c`.
        r2: Coeficiente de determinação, entre 0 e 1. Mede quanto da variação de
            `y` a reta explica — é o que separa um ajuste confiável de um ajuste
            que apenas passou pelos pontos por acaso.
    """

    inclinacao: float
    intercepto: float
    r2: float


def regressao(pontos: Sequence[Tuple[float, float]]) -> Optional[Regressao]:
    """Ajusta `y = a·x + c` por mínimos quadrados.

    Implementado à mão porque a central não tem `numpy`: o Raspberry fica sem
    internet enquanto é ponto de acesso, e cada dependência é uma chance a mais
    de o sistema não subir no dia da demonstração.

    Args:
        pontos: Sequência de pares `(x, y)`. Precisa de pelo menos dois pontos
            com `x` distintos.

    Returns:
        A reta ajustada, ou `None` se houver menos de dois pontos ou se todos os
        `x` forem iguais — caso em que não existe reta da forma `y = a·x + c`.

    Examples:
        >>> ajuste = regressao([(0.0, 5.0), (1.0, 3.0), (2.0, 1.0)])
        >>> round(ajuste.inclinacao, 6), round(ajuste.intercepto, 6)
        (-2.0, 5.0)
    """
    n = len(pontos)
    if n < 2:
        return None

    media_x = sum(p[0] for p in pontos) / n
    media_y = sum(p[1] for p in pontos) / n

    covariancia = sum((x - media_x) * (y - media_y) for x, y in pontos)
    variancia_x = sum((x - media_x) ** 2 for x, _ in pontos)

    if abs(variancia_x) < 1e-12:
        return None

    a = covariancia / variancia_x
    c = media_y - a * media_x

    variancia_y = sum((y - media_y) ** 2 for _, y in pontos)
    residuo = sum((y - (a * x + c)) ** 2 for x, y in pontos)

    if variancia_y < 1e-12:
        # `y` constante: a reta horizontal acerta em cheio. Sem esse caso, o r²
        # sairia 0/0.
        r2 = 1.0 if residuo < 1e-12 else 0.0
    else:
        r2 = max(0.0, 1.0 - residuo / variancia_y)

    return Regressao(inclinacao=a, intercepto=c, r2=r2)


def inclinacao(pontos: Sequence[Tuple[float, float]]) -> Optional[float]:
    """Coeficiente angular do ajuste linear de mínimos quadrados.

    Args:
        pontos: Sequência de pares `(x, y)`.

    Returns:
        A inclinação `dy/dx`, ou `None` se o ajuste não existir.
    """
    ajuste = regressao(pontos)
    return None if ajuste is None else ajuste.inclinacao
