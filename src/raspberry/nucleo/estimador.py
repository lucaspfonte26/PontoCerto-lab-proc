"""Previsão do tempo restante até a bebida atingir a faixa alvo.

A lei de resfriamento de Newton diz que `dT/dt = -(T - T_amb)/tau`. Ajustar essa
exponencial diretamente exigiria um solver não-linear de três parâmetros, e o
problema é mal-condicionado no começo da curva, quando `tau` e `T_amb` se
compensam mutuamente.

O truque é olhar a mesma equação no plano `(T, dT/dt)`, onde ela é **uma reta**:

    dT/dt = (-1/tau)·T + (T_amb/tau)

Uma regressão linear simples sobre os pares (temperatura, derivada) devolve os
dois parâmetros de uma vez: `tau = -1/a` e `T_amb = -c/a`. Sem solver, sem
iteração, sem dependência numérica externa.

O ganho colateral é o que dispensa hardware: a temperatura ambiente sai do
intercepto da reta. O sistema descobre quão frio está o congelador **sem ter um
sensor lá dentro**.

Com `tau` e `T_amb` conhecidos, inverter a exponencial dá o tempo restante:

    t = tau · ln( (T_atual - T_amb) / (T_alvo - T_amb) )

Se o alvo estiver do outro lado do ambiente, a razão é negativa e não existe
solução — porque a bebida realmente nunca vai chegar lá. Nesse caso o sistema
responde "não vai atingir" em vez de inventar um número.
"""

from __future__ import annotations

import bisect
import math
from typing import List, Optional, Tuple

from nucleo.filtro import inclinacao, regressao
from nucleo.modelo import Confianca, Estimativa, FaixaAlvo

# Limites de sanidade do ajuste. Uma constante de tempo de 30 s ou de 3 dias não
# descreve uma lata esfriando: é ruído se disfarçando de física.
TAU_MINIMO_S = 60.0
TAU_MAXIMO_S = 86_400.0
AMBIENTE_MINIMO_C = -40.0
AMBIENTE_MAXIMO_C = 60.0

# Amostras mínimas dentro de uma janela para que a derivada dela signifique algo.
PONTOS_MINIMOS_POR_JANELA = 5


class Estimador:
    """Acumula a série de temperatura e estima `tau`, `T_amb` e o tempo restante.

    Attributes:
        janela_derivada_s: Largura da janela usada para calcular cada derivada.
        janela_ajuste_s: Quanto de histórico entra no ajuste.
        passo_janela_s: Deslocamento entre janelas consecutivas de derivada.
        minimo_janelas: Quantidade mínima de pares (T, dT/dt) para tentar o ajuste.
        r2_minimo: Qualidade abaixo da qual o ajuste é rejeitado.
    """

    def __init__(
        self,
        janela_derivada_s: float = 30.0,
        janela_ajuste_s: float = 900.0,
        passo_janela_s: float = 15.0,
        minimo_janelas: int = 6,
        r2_minimo: float = 0.80,
    ) -> None:
        """Configura as janelas do ajuste.

        Args:
            janela_derivada_s: Largura da janela de derivada. Trinta segundos são
                trinta amostras a 1 Hz — suficiente para o ruído se cancelar sem
                que a curvatura da exponencial atrapalhe.
            janela_ajuste_s: Histórico considerado. Janela longa demais mistura
                condições diferentes (a lata saiu do congelador para a mesa).
            passo_janela_s: Deslocamento entre janelas. Menor que a largura, as
                janelas se sobrepõem e rendem mais pares para a regressão.
            minimo_janelas: Mínimo de pares para tentar o ajuste.
            r2_minimo: Qualidade mínima aceita.
        """
        self.janela_derivada_s = janela_derivada_s
        self.janela_ajuste_s = janela_ajuste_s
        self.passo_janela_s = passo_janela_s
        self.minimo_janelas = minimo_janelas
        self.r2_minimo = r2_minimo
        # Listas paralelas em vez de lista de tuplas: `bisect` opera direto sobre
        # os instantes, e recortar janelas fica O(log n) em vez de varrer tudo.
        self._instantes: List[float] = []
        self._temperaturas: List[float] = []

    @property
    def quantidade_pontos(self) -> int:
        """Número de amostras atualmente na janela de ajuste."""
        return len(self._instantes)

    def limpar(self) -> None:
        """Descarta a série inteira. Usar quando o nó reinicia."""
        self._instantes.clear()
        self._temperaturas.clear()

    def adicionar(self, instante_s: float, temperatura_c: float) -> None:
        """Acrescenta uma amostra ao histórico.

        Amostras com instante repetido ou anterior ao último são ignoradas: uma
        série fora de ordem produziria derivadas com sinal invertido.

        Args:
            instante_s: Instante da amostragem, em segundos.
            temperatura_c: Temperatura filtrada, em graus Celsius.
        """
        if self._instantes and instante_s <= self._instantes[-1]:
            return

        self._instantes.append(instante_s)
        self._temperaturas.append(temperatura_c)

        corte = instante_s - self.janela_ajuste_s
        if self._instantes[0] < corte:
            quantos = bisect.bisect_left(self._instantes, corte)
            del self._instantes[:quantos]
            del self._temperaturas[:quantos]

    def inclinacao_recente(self) -> Optional[float]:
        """Derivada da temperatura na janela mais recente.

        Returns:
            Variação em °C por segundo, ou `None` se não houver amostras
            suficientes. É a base da tendência exibida e do plano B do estimador.
        """
        total = len(self._instantes)
        if total < PONTOS_MINIMOS_POR_JANELA:
            return None

        corte = self._instantes[-1] - self.janela_derivada_s
        inicio = min(
            bisect.bisect_left(self._instantes, corte),
            total - PONTOS_MINIMOS_POR_JANELA,
        )
        return inclinacao(
            list(zip(self._instantes[inicio:], self._temperaturas[inicio:]))
        )

    def estimar(
        self, temperatura_atual_c: float, faixa: FaixaAlvo
    ) -> Estimativa:
        """Calcula o tempo restante até a faixa alvo.

        Args:
            temperatura_atual_c: Temperatura filtrada mais recente.
            faixa: Faixa alvo em vigor.

        Returns:
            A estimativa, sempre com o nível de confiança preenchido. Exibir a
            confiança é deliberado: numa medição por contato, através da parede
            da lata, esconder a incerteza seria desonesto.
        """
        ajuste = self._ajustar()
        tau_s = ajuste[0] if ajuste else None
        ambiente_c = ajuste[1] if ajuste else None
        recente = self.inclinacao_recente()

        if ajuste is not None:
            confianca = Confianca.BOA
        elif recente is not None:
            confianca = Confianca.APROXIMADA
        else:
            confianca = Confianca.SEM_ESTIMATIVA

        if faixa.minimo_c <= temperatura_atual_c <= faixa.maximo_c:
            return Estimativa(
                segundos_restantes=0.0,
                alcancavel=True,
                confianca=confianca,
                tau_s=tau_s,
                temperatura_ambiente_c=ambiente_c,
            )

        if confianca is Confianca.SEM_ESTIMATIVA:
            # `alcancavel` continua True: nada foi provado contra o alvo, só não
            # há dados para calcular quando.
            return Estimativa(confianca=Confianca.SEM_ESTIMATIVA)

        # Esfriando de cima, o objetivo é encostar no teto da faixa; esquentando
        # de baixo, no piso. Mirar o centro faria o alerta atrasar sem motivo.
        alvo_c = (
            faixa.maximo_c
            if temperatura_atual_c > faixa.maximo_c
            else faixa.minimo_c
        )

        if ajuste is not None:
            restante = self._tempo_newton(
                temperatura_atual_c, alvo_c, tau_s, ambiente_c
            )
        else:
            restante = self._tempo_linear(temperatura_atual_c, alvo_c, recente)

        return Estimativa(
            segundos_restantes=restante,
            alcancavel=restante is not None,
            confianca=confianca,
            tau_s=tau_s,
            temperatura_ambiente_c=ambiente_c,
        )

    def _ajustar(self) -> Optional[Tuple[float, float, float]]:
        """Regressão no plano (T, dT/dt).

        Returns:
            Tupla `(tau_s, ambiente_c, r2)`, ou `None` se o ajuste não passou nos
            critérios de sanidade.
        """
        pares = self._pares_derivada()
        if len(pares) < self.minimo_janelas:
            return None

        reta = regressao(pares)
        if reta is None:
            return None

        # Inclinação não negativa significaria que a bebida se afasta do próprio
        # equilíbrio — não é resfriamento newtoniano, é outro fenômeno (a lata
        # foi movida, alguém a segurou na mão) e o modelo não se aplica.
        if reta.inclinacao >= -1e-9:
            return None

        tau_s = -1.0 / reta.inclinacao
        if not TAU_MINIMO_S <= tau_s <= TAU_MAXIMO_S:
            return None

        ambiente_c = -reta.intercepto / reta.inclinacao
        if not AMBIENTE_MINIMO_C <= ambiente_c <= AMBIENTE_MAXIMO_C:
            return None

        if reta.r2 < self.r2_minimo:
            return None

        return tau_s, ambiente_c, reta.r2

    def _pares_derivada(self) -> List[Tuple[float, float]]:
        """Converte a série temporal em pares `(temperatura média, dT/dt)`.

        Returns:
            Um par por janela deslizante que tenha amostras suficientes.
        """
        if len(self._instantes) < PONTOS_MINIMOS_POR_JANELA:
            return []

        inicio = self._instantes[0]
        fim = self._instantes[-1]
        if fim - inicio < self.janela_derivada_s:
            return []

        pares: List[Tuple[float, float]] = []
        marco = inicio
        while marco + self.janela_derivada_s <= fim + 1e-9:
            primeiro = bisect.bisect_left(self._instantes, marco)
            ultimo = bisect.bisect_right(
                self._instantes, marco + self.janela_derivada_s
            )
            if ultimo - primeiro >= PONTOS_MINIMOS_POR_JANELA:
                fatia_t = self._instantes[primeiro:ultimo]
                fatia_temp = self._temperaturas[primeiro:ultimo]
                derivada = inclinacao(list(zip(fatia_t, fatia_temp)))
                if derivada is not None:
                    media = sum(fatia_temp) / len(fatia_temp)
                    pares.append((media, derivada))
            marco += self.passo_janela_s

        return pares

    @staticmethod
    def _tempo_newton(
        atual_c: float,
        alvo_c: float,
        tau_s: Optional[float],
        ambiente_c: Optional[float],
    ) -> Optional[float]:
        """Inverte a exponencial de Newton.

        Args:
            atual_c: Temperatura atual.
            alvo_c: Temperatura que se quer atingir.
            tau_s: Constante de tempo ajustada.
            ambiente_c: Ambiente inferido.

        Returns:
            Segundos até o alvo, ou `None` se o alvo for inalcançável — o que
            acontece quando ele está do outro lado da temperatura ambiente.
        """
        if tau_s is None or ambiente_c is None:
            return None

        distancia_atual = atual_c - ambiente_c
        distancia_alvo = alvo_c - ambiente_c

        # Alvo coincidindo com o ambiente: a aproximação é assintótica, o tempo
        # diverge. Prometer um número aqui seria mentira.
        if abs(distancia_alvo) < 1e-6:
            return None

        razao = distancia_atual / distancia_alvo
        if razao <= 1.0:
            return None

        return tau_s * math.log(razao)

    @staticmethod
    def _tempo_linear(
        atual_c: float, alvo_c: float, inclinacao_c_por_s: Optional[float]
    ) -> Optional[float]:
        """Plano B: extrapola a inclinação recente como se fosse constante.

        Superestima o tempo perto do alvo e subestima longe dele, porque ignora a
        curvatura. Serve para os primeiros minutos, quando ainda não há série
        suficiente para o ajuste — e por isso vem marcada como `APROXIMADA`.

        Args:
            atual_c: Temperatura atual.
            alvo_c: Temperatura que se quer atingir.
            inclinacao_c_por_s: Derivada recente.

        Returns:
            Segundos até o alvo, ou `None` se a bebida estiver indo para o lado
            oposto ou parada.
        """
        if inclinacao_c_por_s is None or abs(inclinacao_c_por_s) < 1e-6:
            return None

        restante = (alvo_c - atual_c) / inclinacao_c_por_s
        return restante if restante > 0 else None
