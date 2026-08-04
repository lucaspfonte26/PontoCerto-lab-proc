"""Tipos de dados compartilhados entre as camadas.

Este módulo define o vocabulário do sistema. Ele não importa hardware, rede nem
banco de dados — e nenhum módulo de `nucleo/` deve importar. Essa é a regra que
permite testar toda a lógica de decisão sem um Raspberry ligado.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class Posicao(Enum):
    """Onde a bebida está em relação à faixa alvo.

    Posição e tendência são dimensões independentes e ficam separadas de
    propósito: fundir as duas obrigaria a criar um estado para cada combinação
    (`QUENTE_E_ESFRIANDO`, `QUENTE_E_ESQUENTANDO`, ...). O alerta observa a
    posição, que muda pouco; a tendência fica livre para oscilar sem fazer o
    buzzer tocar.
    """

    SEM_DADOS = "SEM_DADOS"
    OFFLINE = "OFFLINE"
    QUENTE_DEMAIS = "QUENTE_DEMAIS"
    NO_PONTO = "NO_PONTO"
    GELADA_DEMAIS = "GELADA_DEMAIS"


class Tendencia(Enum):
    """Para onde a temperatura está caminhando."""

    ESFRIANDO = "ESFRIANDO"
    ESQUENTANDO = "ESQUENTANDO"
    ESTAVEL = "ESTAVEL"


class Confianca(Enum):
    """Qualidade da previsão de tempo restante.

    Exibir isso na interface é decisão deliberada: esconder incerteza numa
    medição por contato, que tem desvio e atraso, seria desonesto.
    """

    SEM_ESTIMATIVA = "SEM_ESTIMATIVA"
    APROXIMADA = "APROXIMADA"
    BOA = "BOA"


@dataclass(frozen=True)
class Leitura:
    """Uma amostra de temperatura já validada e situada no tempo.

    Attributes:
        id_no: Identificador do nó sensor.
        seq: Contador monotônico gerado no nó; permite medir perda de pacotes.
        temperatura_c: Temperatura em graus Celsius.
        instante_s: Instante da amostragem no relógio da central, em segundos.
            Reconstruído a partir do `uptime_ms` do nó — ver `infra.receptor`.
    """

    id_no: str
    seq: int
    temperatura_c: float
    instante_s: float


@dataclass(frozen=True)
class FaixaAlvo:
    """Intervalo de temperatura considerado ideal.

    O alvo é uma faixa e não um ponto porque a medição é feita por contato,
    através da parede da lata, com desvio e atraso. Prometer um valor exato
    seria precisão falsa.

    Attributes:
        minimo_c: Limite inferior, em graus Celsius.
        maximo_c: Limite superior, em graus Celsius.
        rotulo: Nome do perfil de bebida, se veio de um preset.
    """

    minimo_c: float
    maximo_c: float
    rotulo: str = "personalizado"

    def __post_init__(self) -> None:
        if self.minimo_c >= self.maximo_c:
            raise ValueError(
                f"faixa inválida: mínimo ({self.minimo_c}) deve ser menor que "
                f"máximo ({self.maximo_c})"
            )

    @property
    def centro_c(self) -> float:
        """Ponto médio da faixa."""
        return (self.minimo_c + self.maximo_c) / 2.0


@dataclass(frozen=True)
class Estimativa:
    """Resultado do ajuste da curva de resfriamento.

    Attributes:
        segundos_restantes: Tempo até atingir a faixa alvo. `None` quando não há
            estimativa possível ou quando o alvo é inalcançável.
        alcancavel: False quando o alvo está além da temperatura ambiente — a
            bebida tende ao ambiente e nunca chega lá.
        confianca: Qualidade da estimativa.
        tau_s: Constante de tempo térmica ajustada, em segundos.
        temperatura_ambiente_c: Ambiente inferido a partir da própria curva.
    """

    segundos_restantes: Optional[float] = None
    alcancavel: bool = True
    confianca: Confianca = Confianca.SEM_ESTIMATIVA
    tau_s: Optional[float] = None
    temperatura_ambiente_c: Optional[float] = None


@dataclass
class SaudeEnlace:
    """Diagnóstico da comunicação com o nó.

    Distingue duas coisas que só coincidem em operação normal: há quanto tempo o
    nó **falou** com a central e há quanto tempo é a **medição** mais recente. Ao
    despejar um buffer represado, o nó está falando agora e entregando dados de
    meia hora atrás — está online, com dado velho.

    Attributes:
        rssi_dbm: Potência do sinal reportada pelo nó.
        pacotes_recebidos: Total de leituras aceitas desde o início.
        pacotes_perdidos: Total inferido pelas lacunas no campo `seq`.
        segundos_desde_ultima: Idade da leitura mais recente.
        segundos_desde_contato: Tempo desde o último POST. É o que caracteriza
            offline — o nó sumiu, e não apenas o dado envelheceu.
    """

    rssi_dbm: Optional[int] = None
    pacotes_recebidos: int = 0
    pacotes_perdidos: int = 0
    segundos_desde_ultima: Optional[float] = None
    segundos_desde_contato: Optional[float] = None

    @property
    def perda_percentual(self) -> float:
        """Percentual de pacotes perdidos desde o início da sessão."""
        total = self.pacotes_recebidos + self.pacotes_perdidos
        if total == 0:
            return 0.0
        return 100.0 * self.pacotes_perdidos / total


@dataclass
class EstadoLata:
    """Fotografia completa do sistema num instante — o contrato C2 da spec.

    É o que o núcleo entrega para as duas camadas de apresentação (painel local
    e servidor web). Nenhuma delas conhece as camadas de baixo.
    """

    id_no: str
    temperatura_c: Optional[float] = None
    posicao: Posicao = Posicao.SEM_DADOS
    tendencia: Tendencia = Tendencia.ESTAVEL
    faixa: Optional[FaixaAlvo] = None
    estimativa: Estimativa = field(default_factory=Estimativa)
    enlace: SaudeEnlace = field(default_factory=SaudeEnlace)

    def para_dicionario(self) -> dict:
        """Serializa para JSON, no formato consumido pela PWA."""
        return {
            "id": self.id_no,
            "temperatura_c": self.temperatura_c,
            "posicao": self.posicao.value,
            "tendencia": self.tendencia.value,
            "faixa": (
                None
                if self.faixa is None
                else {
                    "minimo_c": self.faixa.minimo_c,
                    "maximo_c": self.faixa.maximo_c,
                    "rotulo": self.faixa.rotulo,
                }
            ),
            "estimativa": {
                "segundos_restantes": self.estimativa.segundos_restantes,
                "alcancavel": self.estimativa.alcancavel,
                "confianca": self.estimativa.confianca.value,
                "tau_s": self.estimativa.tau_s,
                "temperatura_ambiente_c": self.estimativa.temperatura_ambiente_c,
            },
            "enlace": {
                "rssi_dbm": self.enlace.rssi_dbm,
                "pacotes_recebidos": self.enlace.pacotes_recebidos,
                "pacotes_perdidos": self.enlace.pacotes_perdidos,
                "perda_percentual": round(self.enlace.perda_percentual, 2),
                "segundos_desde_ultima": self.enlace.segundos_desde_ultima,
                "segundos_desde_contato": self.enlace.segundos_desde_contato,
            },
        }
