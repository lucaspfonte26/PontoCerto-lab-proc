"""Classificação da bebida em relação à faixa alvo.

Duas ideias sustentam este módulo:

**Posição é o estado; tendência é um atributo.** Fundir as duas dimensões
obrigaria a criar um estado por combinação (`QUENTE_E_ESFRIANDO`,
`QUENTE_E_ESQUENTANDO`, ...). Separadas, o alerta observa a posição, que muda
pouco, e a tendência fica livre para oscilar sem consequência.

**Histerese na saída, não na entrada.** Uma bebida parada na fronteira da faixa
cruza o limiar dezenas de vezes por minuto por causa do ruído de medição. Sem
histerese, cada cruzada dispara o buzzer. Com histerese na entrada, o aviso de
"está pronta" chegaria atrasado — que é justamente o aviso que o usuário quer no
instante certo. Por isso a assimetria: entra fácil, sai difícil.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from nucleo.modelo import FaixaAlvo, Posicao, Tendencia

# 0,002 °C/s ≈ 0,12 °C/min. Abaixo disso, o que se vê é ruído do sensor, não
# movimento térmico da bebida.
LIMIAR_TENDENCIA_C_POR_S = 0.002


@dataclass(frozen=True)
class Transicao:
    """Mudança de posição, emitida uma única vez na borda.

    Attributes:
        de: Posição anterior.
        para: Posição nova.
    """

    de: Posicao
    para: Posicao


def classificar_tendencia(
    inclinacao_c_por_s: Optional[float],
    limiar: float = LIMIAR_TENDENCIA_C_POR_S,
) -> Tendencia:
    """Traduz a derivada da temperatura em tendência.

    Args:
        inclinacao_c_por_s: Variação da temperatura em °C por segundo, ou `None`
            quando ainda não há pontos suficientes.
        limiar: Módulo abaixo do qual a variação é considerada ruído.

    Returns:
        A tendência correspondente; `ESTAVEL` na ausência de inclinação.
    """
    if inclinacao_c_por_s is None or abs(inclinacao_c_por_s) < limiar:
        return Tendencia.ESTAVEL
    return (
        Tendencia.ESFRIANDO if inclinacao_c_por_s < 0 else Tendencia.ESQUENTANDO
    )


class MaquinaEstados:
    """Mantém a posição da bebida em relação à faixa alvo.

    Attributes:
        posicao: Posição corrente.
        faixa: Faixa alvo em vigor.
        histerese_c: Folga, em °C, que a temperatura precisa ultrapassar para
            **sair** de `NO_PONTO`.
        timeout_offline_s: Silêncio do nó, em segundos, que caracteriza offline.
    """

    def __init__(
        self,
        faixa: FaixaAlvo,
        histerese_c: float = 0.3,
        timeout_offline_s: float = 10.0,
    ) -> None:
        """Inicializa a máquina em `SEM_DADOS`.

        Args:
            faixa: Faixa alvo inicial.
            histerese_c: Folga de saída, em °C. Deve ser não negativa.
            timeout_offline_s: Tempo de silêncio que caracteriza offline.

        Raises:
            ValueError: Se a histerese for negativa.
        """
        if histerese_c < 0:
            raise ValueError(f"histerese não pode ser negativa: {histerese_c}")
        self.faixa = faixa
        self.histerese_c = histerese_c
        self.timeout_offline_s = timeout_offline_s
        self.posicao = Posicao.SEM_DADOS

    def definir_faixa(self, faixa: FaixaAlvo) -> None:
        """Troca a faixa alvo.

        A reclassificação acontece na próxima chamada de `atualizar`, e não aqui:
        emitir uma transição no momento em que o usuário mexe no controle faria o
        buzzer tocar por causa de um toque na tela, não por causa da bebida.

        Args:
            faixa: Nova faixa alvo.
        """
        self.faixa = faixa

    def atualizar(
        self,
        temperatura_c: Optional[float],
        segundos_desde_ultima: Optional[float],
    ) -> Optional[Transicao]:
        """Reavalia a posição com a informação mais recente.

        Args:
            temperatura_c: Última temperatura filtrada, ou `None` se não houver.
            segundos_desde_ultima: Idade da última leitura recebida, ou `None` se
                nenhuma leitura chegou desde que a central subiu.

        Returns:
            A `Transicao` ocorrida, ou `None` se a posição não mudou. É este
            valor que dispara alerta — e por vir só na borda, o alerta toca uma
            vez por transição, nunca em repetição enquanto o estado dura.
        """
        nova = self._avaliar(temperatura_c, segundos_desde_ultima)
        if nova is self.posicao:
            return None
        transicao = Transicao(de=self.posicao, para=nova)
        self.posicao = nova
        return transicao

    def _avaliar(
        self,
        temperatura_c: Optional[float],
        segundos_desde_ultima: Optional[float],
    ) -> Posicao:
        """Calcula a posição que corresponde à entrada, sem efeito colateral."""
        if segundos_desde_ultima is None:
            return Posicao.SEM_DADOS

        if segundos_desde_ultima > self.timeout_offline_s:
            # Offline tem prioridade sobre a temperatura: mostrar o último valor
            # como se fosse atual esconde do usuário justamente a informação de
            # que o sistema parou de medir.
            return Posicao.OFFLINE

        if temperatura_c is None:
            return Posicao.SEM_DADOS

        if self.posicao is Posicao.NO_PONTO:
            folga_baixa = self.faixa.minimo_c - self.histerese_c
            folga_alta = self.faixa.maximo_c + self.histerese_c
            if temperatura_c < folga_baixa:
                return Posicao.GELADA_DEMAIS
            if temperatura_c > folga_alta:
                return Posicao.QUENTE_DEMAIS
            return Posicao.NO_PONTO

        if temperatura_c < self.faixa.minimo_c:
            return Posicao.GELADA_DEMAIS
        if temperatura_c > self.faixa.maximo_c:
            return Posicao.QUENTE_DEMAIS
        return Posicao.NO_PONTO
