"""Nó sensor virtual: faz o papel do ESP32-C3 falando com a central de verdade.

Existe por uma razão prática: a central só mostra alguma coisa quando alguém
manda telemetria. Sem um nó, a interface fica em "sem dados" para sempre, e não
há como exercitar estimador, alertas ou a PWA fora da bancada.

Este programa fala o **contrato C1** pela rede, igual ao firmware — mesma rota,
mesmos campos, mesmo lote de no máximo 60 leituras por POST. A central não tem
como distinguir os dois, o que é justamente o ponto: o que funciona aqui
funciona com o ESP32.

A temperatura vem da lei de resfriamento de Newton::

    T(t) = T_ambiente + (T_inicial - T_ambiente) * exp(-t / tau)

que é exatamente o modelo que o estimador da central tenta recuperar. Como os
parâmetros são conhecidos, dá para conferir o acerto dele: peça `--tau 120` e
veja se a central converge para 120 s.

Uso típico, com a central rodando noutro terminal::

    python3 -m ferramentas.no_simulado                    # lata na geladeira
    python3 -m ferramentas.no_simulado --queda-em 60 --queda-por 45

O `tau` padrão é curto de propósito. Uma lata de verdade num congelador tem tau
entre 900 e 1800 s, e ninguém acompanha meia hora de terminal para ver se a
interface funciona.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import time
import urllib.error
import urllib.request
from collections import deque
from dataclasses import dataclass
from typing import Dict, List, Optional

# Espelham `src/esp32/pontocerto_node/config.h`. Divergir daqui descaracteriza o
# simulador: ele deixaria de reproduzir o comportamento que a central enfrenta.
BUFFER_CAPACIDADE = 1800
MAX_LEITURAS_POR_POST = 60
INTERVALO_AMOSTRA_S = 1.0
JANELA_MEDIANA = 5
TIMEOUT_HTTP_S = 3.0

TEMPERATURA_SENTINELA_C = -127.0
"""Valor que o DS18B20 devolve quando o barramento 1-Wire está aberto."""


@dataclass(frozen=True)
class Amostra:
    """Uma leitura no vocabulário do nó, antes de virar JSON.

    Attributes:
        seq: Contador monotônico desde o boot. É por ele que a central conta
            perda de pacotes.
        uptime_ms: Milissegundos desde o boot do nó, no instante da medição.
        temperatura_c: Temperatura já filtrada pela mediana.
    """

    seq: int
    uptime_ms: int
    temperatura_c: float


class Lata:
    """A física: uma lata trocando calor com o ambiente.

    Attributes:
        inicial_c: Temperatura no instante zero.
        ambiente_c: Temperatura para a qual a curva converge.
        tau_s: Constante de tempo. Quanto maior, mais devagar a lata gela.
        ruido_c: Desvio-padrão do ruído somado a cada amostra, para a curva não
            sair limpa demais e o filtro da central ter o que fazer.
    """

    def __init__(
        self,
        inicial_c: float = 25.0,
        ambiente_c: float = -5.0,
        tau_s: float = 120.0,
        ruido_c: float = 0.05,
        semente: Optional[int] = None,
    ) -> None:
        if tau_s <= 0:
            raise ValueError("tau precisa ser positivo")
        self.inicial_c = inicial_c
        self.ambiente_c = ambiente_c
        self.tau_s = tau_s
        self.ruido_c = ruido_c
        self._sorteio = random.Random(semente)

    def temperatura_em(self, segundos: float) -> float:
        """Temperatura da lata `segundos` após o início do experimento.

        Args:
            segundos: Tempo decorrido desde o instante zero.

        Returns:
            A temperatura com ruído, em graus Celsius.
        """
        curva = self.ambiente_c + (self.inicial_c - self.ambiente_c) * math.exp(
            -segundos / self.tau_s
        )
        if self.ruido_c <= 0:
            return curva
        return curva + self._sorteio.gauss(0.0, self.ruido_c)


class NoSimulado:
    """O firmware do nó, reduzido ao que a central enxerga.

    Reproduz as três decisões do firmware que afetam a central: filtro de
    mediana antes de transmitir, buffer circular quando a rede cai, e dreno do
    mais antigo para o mais novo em lotes limitados. As duas últimas são o que
    exercita a reconstrução da linha do tempo — o pedaço mais delicado da
    ingestão.
    """

    def __init__(
        self,
        lata: Lata,
        id_no: str = "lata01",
        janela_mediana: int = JANELA_MEDIANA,
        capacidade: int = BUFFER_CAPACIDADE,
        semente: Optional[int] = None,
    ) -> None:
        self.lata = lata
        self.id_no = id_no
        self.janela_mediana = janela_mediana
        self.buffer: deque = deque(maxlen=capacidade)
        self.seq = 0
        self.descartadas_por_estouro = 0
        self._recentes: deque = deque(maxlen=janela_mediana)
        self._sorteio = random.Random(semente)

    def medir(self, segundos: float, sentinela: bool = False) -> Optional[Amostra]:
        """Faz uma medição e a coloca no buffer.

        Args:
            segundos: Tempo decorrido desde o boot do nó.
            sentinela: Força a sentinela de sensor desconectado, para exercitar
                o descarte na central.

        Returns:
            A amostra enfileirada, ou `None` enquanto a janela da mediana ainda
            não encheu — o firmware também não transmite nesse período.
        """
        bruta = (
            TEMPERATURA_SENTINELA_C if sentinela else self.lata.temperatura_em(segundos)
        )

        # A sentinela não entra na mediana: ela não é uma temperatura ruim, é a
        # ausência de temperatura. Misturá-la puxaria a janela inteira para
        # baixo por cinco amostras.
        if sentinela:
            filtrada = bruta
        else:
            self._recentes.append(bruta)
            if len(self._recentes) < self.janela_mediana:
                return None
            filtrada = statistics.median(self._recentes)

        if len(self.buffer) == self.buffer.maxlen:
            self.descartadas_por_estouro += 1

        amostra = Amostra(
            seq=self.seq,
            uptime_ms=int(segundos * 1000),
            temperatura_c=round(filtrada, 2),
        )
        self.seq += 1
        self.buffer.append(amostra)
        return amostra

    def proximo_lote(self, maximo: int = MAX_LEITURAS_POR_POST) -> List[Amostra]:
        """Separa o próximo lote a transmitir, do mais antigo para o mais novo.

        Args:
            maximo: Teto de leituras por POST.

        Returns:
            As amostras do lote, sem removê-las do buffer — só o POST bem
            sucedido as remove, senão uma falha de rede perderia o dado.
        """
        return [self.buffer[i] for i in range(min(maximo, len(self.buffer)))]

    def confirmar(self, quantidade: int) -> None:
        """Descarta do buffer as leituras que a central confirmou ter recebido.

        Args:
            quantidade: Quantas remover da ponta antiga.
        """
        for _ in range(min(quantidade, len(self.buffer))):
            self.buffer.popleft()

    def montar_payload(self, lote: List[Amostra], uptime_ms: int) -> Dict:
        """Monta o corpo do POST no contrato C1.

        Args:
            lote: Amostras a transmitir.
            uptime_ms: Relógio do nó no instante do envio. É o campo que permite
                à central ancorar corretamente um buffer drenado em vários POSTs.

        Returns:
            O dicionário que vira JSON, com os mesmos campos que o firmware.
        """
        return {
            "id": self.id_no,
            "rssi": -55 + self._sorteio.randint(-8, 8),
            "uptime_ms": uptime_ms,
            "leituras": [
                {
                    "seq": a.seq,
                    "t": a.temperatura_c,
                    "uptime_ms": a.uptime_ms,
                }
                for a in lote
            ],
        }


def consultar_estado(base: str, timeout: float = TIMEOUT_HTTP_S) -> Optional[Dict]:
    """Lê `/api/estado` só para enriquecer o log do terminal.

    O firmware de verdade nunca faz isso — o nó não consome a classificação, ele
    só produz temperatura. Aqui serve para acompanhar a decisão da central sem
    precisar do navegador aberto ao lado.

    Args:
        base: `host:porta` da central.
        timeout: Tempo máximo de espera.

    Returns:
        O estado da primeira lata, ou `None` se a consulta falhar — o log é
        acessório e nunca deve derrubar a simulação.
    """
    try:
        with urllib.request.urlopen(f"http://{base}/api/estado", timeout=timeout) as r:
            estados = json.loads(r.read().decode("utf-8"))
        return estados[0] if estados else None
    except (urllib.error.URLError, OSError, ValueError, IndexError):
        return None


def enviar(url: str, payload: Dict, timeout: float = TIMEOUT_HTTP_S) -> Dict:
    """Faz o POST de telemetria.

    Args:
        url: Endereço completo da rota de telemetria.
        payload: Corpo já no contrato C1.
        timeout: Tempo máximo de espera, igual ao do firmware.

    Returns:
        A resposta da central, desserializada.

    Raises:
        urllib.error.URLError: Rede indisponível ou central fora do ar.
        urllib.error.HTTPError: Central respondeu erro.
    """
    corpo = json.dumps(payload).encode("utf-8")
    requisicao = urllib.request.Request(
        url, data=corpo, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(requisicao, timeout=timeout) as resposta:
        return json.loads(resposta.read().decode("utf-8"))


def analisar_argumentos(argumentos=None) -> argparse.Namespace:
    """Lê a linha de comando."""
    analisador = argparse.ArgumentParser(
        prog="no_simulado",
        description="No sensor virtual do PontoCerto (faz o papel do ESP32-C3).",
    )
    analisador.add_argument(
        "--central", default="127.0.0.1:8000", help="host:porta da central"
    )
    analisador.add_argument("--id", default="lata01", help="identificador do no")
    analisador.add_argument(
        "--inicio", type=float, default=25.0, help="temperatura inicial da lata (C)"
    )
    analisador.add_argument(
        "--ambiente", type=float, default=-5.0, help="temperatura do ambiente (C)"
    )
    analisador.add_argument(
        "--tau",
        type=float,
        default=120.0,
        help="constante de tempo em segundos (lata real no congelador: 900 a 1800)",
    )
    analisador.add_argument(
        "--ruido", type=float, default=0.05, help="desvio-padrao do ruido (C)"
    )
    analisador.add_argument(
        "--periodo", type=float, default=INTERVALO_AMOSTRA_S, help="intervalo entre amostras (s)"
    )
    analisador.add_argument(
        "--duracao", type=float, default=0.0, help="encerra apos N segundos (0 = sem fim)"
    )
    analisador.add_argument(
        "--queda-em", type=float, default=None, help="segundo em que a rede cai"
    )
    analisador.add_argument(
        "--queda-por", type=float, default=60.0, help="duracao da queda de rede (s)"
    )
    analisador.add_argument(
        "--sentinela-em",
        type=float,
        default=None,
        help="segundo em que o sensor 'desconecta' (envia -127 C)",
    )
    analisador.add_argument(
        "--semente", type=int, default=None, help="semente do ruido, para repetir a curva"
    )
    return analisador.parse_args(argumentos)


def main(argumentos=None) -> None:
    """Roda o nó virtual até a duração pedida ou até `Ctrl+C`."""
    args = analisar_argumentos(argumentos)
    url = f"http://{args.central}/api/telemetria"

    lata = Lata(
        inicial_c=args.inicio,
        ambiente_c=args.ambiente,
        tau_s=args.tau,
        ruido_c=args.ruido,
        semente=args.semente,
    )
    no = NoSimulado(lata, id_no=args.id, semente=args.semente)

    fim_da_queda = None
    if args.queda_em is not None:
        fim_da_queda = args.queda_em + args.queda_por

    print(f"no virtual '{args.id}' -> {url}")
    print(
        f"lata: {args.inicio:.1f} C -> {args.ambiente:.1f} C, tau = {args.tau:.0f} s"
        f" | Ctrl+C encerra"
    )
    if args.queda_em is not None:
        print(
            f"rede cai em t={args.queda_em:.0f}s e volta em t={fim_da_queda:.0f}s"
        )

    inicio = time.monotonic()
    try:
        while True:
            decorrido = time.monotonic() - inicio
            if args.duracao and decorrido >= args.duracao:
                break

            sentinela = (
                args.sentinela_em is not None
                and args.sentinela_em <= decorrido < args.sentinela_em + args.periodo
            )
            amostra = no.medir(decorrido, sentinela=sentinela)

            sem_rede = (
                args.queda_em is not None and args.queda_em <= decorrido < fim_da_queda
            )

            if sem_rede:
                print(
                    f"t={decorrido:6.0f}s  sem rede  buffer={len(no.buffer):4d}"
                    + (f"  T={amostra.temperatura_c:6.2f}C" if amostra else "")
                )
            elif amostra is not None or no.buffer:
                lote = no.proximo_lote()
                if lote:
                    uptime_ms = int((time.monotonic() - inicio) * 1000)
                    try:
                        enviar(url, no.montar_payload(lote, uptime_ms))
                        no.confirmar(len(lote))
                        _relatar(decorrido, lote, no, consultar_estado(args.central))
                    except (urllib.error.URLError, OSError) as erro:
                        print(
                            f"t={decorrido:6.0f}s  POST falhou ({erro}) — "
                            f"buffer retido com {len(no.buffer)} leituras"
                        )

            # Dorme até o próximo múltiplo do período, em vez de dormir o período
            # inteiro: assim o envio não empurra a grade de amostragem para a
            # frente e o eixo do tempo não escorrega ao longo de uma hora.
            proximo = math.floor(decorrido / args.periodo + 1) * args.periodo
            atraso = proximo - (time.monotonic() - inicio)
            if atraso > 0:
                time.sleep(atraso)
    except KeyboardInterrupt:
        print("\nno virtual encerrado")


def _relatar(decorrido: float, lote, no: NoSimulado, estado: Optional[Dict]) -> None:
    """Imprime uma linha por POST, com a classificação que a central produziu."""
    partes = [f"t={decorrido:6.0f}s", f"T={lote[-1].temperatura_c:6.2f}C"]

    if len(lote) > 1:
        partes.append(f"lote de {len(lote):3d} (restam {len(no.buffer):4d})")

    if estado is not None:
        partes.append(f"{estado.get('posicao', '?'):<13}")
        estimativa = estado.get("estimativa") or {}
        restantes = estimativa.get("segundos_restantes")
        confianca = estimativa.get("confianca")
        if restantes is not None:
            partes.append(f"faltam {restantes / 60:5.1f} min ({confianca})")
        elif estimativa.get("alcancavel") is False:
            partes.append("alvo inalcancavel")
        tau = estimativa.get("tau_s")
        if tau is not None:
            ambiente = estimativa.get("temperatura_ambiente_c")
            partes.append(f"tau~{tau:.0f}s amb~{ambiente:.1f}C")

    print("  ".join(partes))


if __name__ == "__main__":
    main()
