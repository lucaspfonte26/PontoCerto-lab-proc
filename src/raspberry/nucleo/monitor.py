"""Orquestrador do núcleo: leituras entram, `EstadoLata` sai.

É aqui que filtro, máquina de estados e estimador se encontram — e continua sendo
código puro. Nenhuma linha deste módulo sabe que existe rede, banco ou GPIO. Essa
disciplina é o que permite testar toda a lógica de decisão do sistema numa
máquina de desenvolvimento, sem Raspberry ligado.
"""

from __future__ import annotations

from enum import Enum
from typing import List, Optional, Sequence

from nucleo.estimador import Estimador
from nucleo.filtro import MedianaMovel
from nucleo.maquina_estados import (
    MaquinaEstados,
    Transicao,
    classificar_tendencia,
)
from nucleo.modelo import (
    EstadoLata,
    Estimativa,
    FaixaAlvo,
    Leitura,
    Posicao,
    SaudeEnlace,
    Tendencia,
)


class Alerta(Enum):
    """Aviso a ser emitido pelas camadas de apresentação."""

    CHEGOU_NO_PONTO = "CHEGOU_NO_PONTO"
    GELOU_DEMAIS = "GELOU_DEMAIS"
    ESQUENTOU_DEMAIS = "ESQUENTOU_DEMAIS"


# Posições que descrevem o estado do *enlace*, não o da bebida. Sair delas é o
# sistema descobrindo onde as coisas estão, não a bebida mudando — e por isso não
# gera alerta. Sem esta regra, cada piscada do Wi-Fi produziria
# OFFLINE -> NO_PONTO e o buzzer tocaria (violando o RNF04).
_POSICOES_SEM_INFORMACAO = frozenset({Posicao.SEM_DADOS, Posicao.OFFLINE})

_ALERTA_POR_POSICAO = {
    Posicao.NO_PONTO: Alerta.CHEGOU_NO_PONTO,
    Posicao.GELADA_DEMAIS: Alerta.GELOU_DEMAIS,
    Posicao.QUENTE_DEMAIS: Alerta.ESQUENTOU_DEMAIS,
}


class MonitorLata:
    """Acompanha uma lata: filtra, classifica, estima e diagnostica o enlace.

    Attributes:
        id_no: Identificador do nó acompanhado.
    """

    def __init__(
        self,
        id_no: str,
        faixa: FaixaAlvo,
        janela_mediana: int = 5,
        histerese_c: float = 0.3,
        timeout_offline_s: float = 10.0,
    ) -> None:
        """Monta o pipeline de decisão.

        Args:
            id_no: Identificador do nó. Existe desde já, com uma lata só, porque
                é a costura barata para generalizar depois.
            faixa: Faixa alvo inicial.
            janela_mediana: Tamanho da janela do filtro de mediana.
            histerese_c: Folga de saída de `NO_PONTO`, em °C.
            timeout_offline_s: Silêncio do nó que caracteriza offline.
        """
        self.id_no = id_no
        self._mediana = MedianaMovel(janela_mediana)
        self._maquina = MaquinaEstados(faixa, histerese_c, timeout_offline_s)
        self._estimador = Estimador()
        self._enlace = SaudeEnlace()
        self._ultimo_seq: Optional[int] = None
        self._temperatura_filtrada_c: Optional[float] = None
        self._instante_ultima_s: Optional[float] = None
        self._instante_contato_s: Optional[float] = None

    @property
    def faixa(self) -> FaixaAlvo:
        """Faixa alvo em vigor."""
        return self._maquina.faixa

    def definir_faixa(self, faixa: FaixaAlvo) -> None:
        """Troca a faixa alvo.

        Args:
            faixa: Nova faixa. A reclassificação acontece na próxima leitura.
        """
        self._maquina.definir_faixa(faixa)

    def registrar(
        self,
        leituras: Sequence[Leitura],
        rssi_dbm: Optional[int] = None,
        instante_contato_s: Optional[float] = None,
    ) -> List[Alerta]:
        """Processa um lote de leituras já validadas.

        Cada leitura atravessa o pipeline individualmente. Avaliar a máquina de
        estados só no fim do lote seria mais barato, mas engoliria a transição
        quando um buffer de meia hora chega de uma vez — justamente o caso do
        experimento com a lata no congelador.

        Args:
            leituras: Amostras em ordem cronológica.
            rssi_dbm: Potência do sinal reportada pelo nó neste POST.
            instante_contato_s: Quando o POST chegou. Sem ele, assume-se que o nó
                falou no instante da leitura mais recente do lote — verdade em
                operação normal, falso quando ele está drenando o buffer.

        Returns:
            Alertas disparados, na ordem em que ocorreram. Lista vazia quando
            nada mudou de posição.
        """
        if rssi_dbm is not None:
            self._enlace.rssi_dbm = rssi_dbm

        alertas: List[Alerta] = []
        for leitura in leituras:
            self._contabilizar(leitura.seq)

            filtrada = self._mediana.aplicar(leitura.temperatura_c)
            self._temperatura_filtrada_c = filtrada
            self._instante_ultima_s = leitura.instante_s
            self._estimador.adicionar(leitura.instante_s, filtrada)

            # Idade zero: o lote acabou de chegar, o nó está online. O instante
            # de cada leitura descreve quando ela foi *medida*, não a saúde do
            # enlace agora.
            transicao = self._maquina.atualizar(filtrada, 0.0)
            alerta = self._traduzir(transicao)
            if alerta is not None:
                alertas.append(alerta)

        if instante_contato_s is not None:
            self._instante_contato_s = instante_contato_s
        elif self._instante_ultima_s is not None:
            self._instante_contato_s = self._instante_ultima_s

        return alertas

    def estado(self, agora_s: float) -> EstadoLata:
        """Fotografia atual do sistema — o contrato C2.

        Reavalia a máquina de estados porque a detecção de offline é dirigida
        pelo relógio, não pela chegada de dados: um nó que sumiu não gera evento
        nenhum. As transições produzidas aqui são sempre para `OFFLINE`, que por
        projeto não alerta, e por isso são descartadas.

        O que decide `OFFLINE` é a idade do último **contato**, não a do último
        **dado**. Um nó despejando meia hora de buffer entrega leituras velhas
        enquanto conversa normalmente: declará-lo offline no exato momento em que
        o sinal voltou seria dizer o oposto do que está acontecendo.

        Args:
            agora_s: Instante atual (`nucleo.relogio.agora()`).

        Returns:
            O estado completo, pronto para serializar ou exibir.
        """
        idade_dado_s = (
            None
            if self._instante_ultima_s is None
            else agora_s - self._instante_ultima_s
        )
        idade_contato_s = (
            None
            if self._instante_contato_s is None
            else agora_s - self._instante_contato_s
        )
        self._maquina.atualizar(self._temperatura_filtrada_c, idade_contato_s)
        self._enlace.segundos_desde_ultima = idade_dado_s
        self._enlace.segundos_desde_contato = idade_contato_s

        posicao = self._maquina.posicao
        tem_informacao = posicao not in _POSICOES_SEM_INFORMACAO

        temperatura_c = self._temperatura_filtrada_c if tem_informacao else None
        if tem_informacao and temperatura_c is not None:
            tendencia = classificar_tendencia(self._estimador.inclinacao_recente())
            estimativa = self._estimador.estimar(temperatura_c, self.faixa)
        else:
            tendencia = Tendencia.ESTAVEL
            estimativa = Estimativa()

        return EstadoLata(
            id_no=self.id_no,
            temperatura_c=temperatura_c,
            posicao=posicao,
            tendencia=tendencia,
            faixa=self.faixa,
            estimativa=estimativa,
            enlace=self._enlace,
        )

    def _contabilizar(self, seq: int) -> None:
        """Atualiza a contagem de pacotes a partir do `seq` da leitura.

        Args:
            seq: Contador monotônico gerado pelo nó.
        """
        if self._ultimo_seq is not None:
            if seq <= self._ultimo_seq:
                # `seq` andando para trás só pode significar reinício do ESP32.
                # A série anterior é de outra sessão: manter o filtro e a curva
                # produziria uma descontinuidade tratada como física real.
                self._reiniciar_sessao()
            else:
                self._enlace.pacotes_perdidos += seq - self._ultimo_seq - 1

        self._ultimo_seq = seq
        self._enlace.pacotes_recebidos += 1

    def _reiniciar_sessao(self) -> None:
        """Zera o que pertencia à sessão anterior do nó."""
        self._mediana.limpar()
        self._estimador.limpar()
        self._enlace.pacotes_recebidos = 0
        self._enlace.pacotes_perdidos = 0
        self._ultimo_seq = None
        self._instante_ultima_s = None

    @staticmethod
    def _traduzir(transicao: Optional[Transicao]) -> Optional[Alerta]:
        """Converte uma transição de posição em alerta, se ela merecer um.

        Args:
            transicao: Transição ocorrida, ou `None`.

        Returns:
            O alerta correspondente, ou `None` quando a transição não descreve
            uma mudança na bebida.
        """
        if transicao is None:
            return None
        if transicao.de in _POSICOES_SEM_INFORMACAO:
            return None
        return _ALERTA_POR_POSICAO.get(transicao.para)
