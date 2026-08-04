"""Ponto de entrada da central do PontoCerto.

Monta as camadas e liga as três threads do sistema:

* o **servidor HTTP**, que recebe a telemetria do nó e serve a PWA ao celular;
* o **painel local**, que atualiza LCD, buzzer e LED a 1 Hz;
* a **thread principal**, que só espera o encerramento.

Uso típico no Raspberry, depois de subir o ponto de acesso::

    sudo nmcli device wifi hotspot ssid PontoCerto password pontocerto2026
    python3 main.py

Para desenvolver sem hardware nenhum, em qualquer máquina::

    python3 main.py --simulado
"""

from __future__ import annotations

import argparse
import logging
import socket
import threading
from typing import Callable, List, Optional

import config
from drivers.buzzer import Buzzer
from drivers.display import Display
from drivers.led import LedStatus
from hmi.painel import Painel
from infra.repositorio import Repositorio
from nucleo.modelo import FaixaAlvo
from nucleo.monitor import Alerta, MonitorLata
from nucleo.relogio import agora
from web.servidor import Aplicacao, criar_servidor

_log = logging.getLogger("pontocerto")

MAX_ALERTAS_GUARDADOS = 100


def descobrir_ip(padrao: str = "127.0.0.1") -> str:
    """Descobre o endereço IP da central na rede que ela mesma criou.

    Abre um socket UDP e pergunta ao sistema qual interface seria usada para
    alcançar o endereço do ponto de acesso. Nenhum pacote é enviado — UDP não
    faz handshake —, então funciona mesmo com a rede sem internet e sem nenhum
    cliente conectado.

    Args:
        padrao: Valor devolvido quando não há rota nenhuma.

    Returns:
        O endereço IPv4 da central. É o número que o usuário digita no celular,
        por isso ele vai para o LCD no arranque.
    """
    for alvo in ("10.42.0.1", "192.168.4.1", "8.8.8.8"):
        sonda = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sonda.connect((alvo, 1))
            return sonda.getsockname()[0]
        except OSError:
            continue
        finally:
            sonda.close()
    return padrao


class Central:
    """A central inteira montada: persistência, núcleo, painel e servidor."""

    def __init__(
        self,
        id_no: str = config.ID_NO_PADRAO,
        porta: int = config.PORTA_HTTP,
        caminho_banco: str = config.CAMINHO_BANCO,
        simulado: bool = False,
        faixa: Optional[FaixaAlvo] = None,
        relogio: Callable[[], float] = agora,
    ) -> None:
        """Monta a central sem ainda atender ninguém.

        Args:
            id_no: Identificador do nó acompanhado.
            porta: Porta TCP. Use `0` para o sistema escolher uma livre.
            caminho_banco: Arquivo SQLite.
            simulado: Sobe sem hardware, para desenvolver fora do Raspberry.
            faixa: Faixa alvo inicial. Sem ela, usa a persistida da sessão
                anterior e, na falta, o perfil padrão — é o que faz o sistema
                voltar do reboot já sabendo o que a pessoa quer.
            relogio: Fonte de tempo, injetável para teste.
        """
        self.id_no = id_no
        self.repositorio = Repositorio(caminho_banco)

        faixa_inicial = (
            faixa
            or self.repositorio.carregar_alvo(id_no)
            or config.FAIXA_PADRAO
        )
        self.monitor = MonitorLata(
            id_no,
            faixa_inicial,
            janela_mediana=config.JANELA_MEDIANA,
            histerese_c=config.HISTERESE_C,
            timeout_offline_s=config.TIMEOUT_OFFLINE_S,
        )

        self.painel = Painel(
            Display(simulado=simulado),
            Buzzer(config.PIN_BUZZER, simulado=simulado),
            LedStatus(config.PIN_LED, simulado=simulado),
        )

        self.alertas: List[Alerta] = []
        self.aplicacao = Aplicacao(
            self.monitor,
            self.repositorio,
            ao_alertar=self._alertar,
            relogio=relogio,
        )

        self.servidor = criar_servidor(self.aplicacao, porta)
        self.porta = self.servidor.server_address[1]
        self.endereco = f"{descobrir_ip()}:{self.porta}"

        self._parar = threading.Event()
        self._thread_servidor: Optional[threading.Thread] = None
        self._thread_painel: Optional[threading.Thread] = None

    def iniciar(self) -> None:
        """Sobe o servidor e o painel em segundo plano e retorna."""
        self.painel.mensagem("PONTOCERTO", self.endereco)
        _log.info("central no ar em http://%s", self.endereco)

        self._parar.clear()
        self._thread_servidor = threading.Thread(
            target=self.servidor.serve_forever, name="servidor", daemon=True
        )
        self._thread_servidor.start()

        self._thread_painel = threading.Thread(
            target=self._laco_painel, name="painel", daemon=True
        )
        self._thread_painel.start()

    def servir(self) -> None:
        """Sobe tudo e bloqueia até `Ctrl+C`."""
        self.iniciar()
        try:
            while not self._parar.wait(0.5):
                pass
        except KeyboardInterrupt:
            _log.info("encerrando a pedido do usuario")
        finally:
            self.parar()

    def parar(self) -> None:
        """Encerra as threads e libera banco, socket e periféricos.

        Seguro de chamar mesmo numa central que nunca chegou a servir — o que
        acontece quando o arranque falha no meio. `shutdown()` do `socketserver`
        espera o `serve_forever()` confirmar a parada, e travaria para sempre se
        esse laço nunca tivesse começado.
        """
        self._parar.set()

        servindo = (
            self._thread_servidor is not None and self._thread_servidor.is_alive()
        )
        if servindo:
            self.servidor.shutdown()
        self.servidor.server_close()
        for thread in (self._thread_servidor, self._thread_painel):
            if thread is not None and thread.is_alive():
                thread.join(timeout=5)

        self.painel.mensagem("PONTOCERTO", "encerrado")
        self.painel.fechar()
        self.repositorio.fechar()
        _log.info("central encerrada")

    def _alertar(self, alertas) -> None:
        """Registra e repassa os alertas ao painel.

        Args:
            alertas: Alertas devolvidos pelo monitor.
        """
        self.alertas.extend(alertas)
        del self.alertas[:-MAX_ALERTAS_GUARDADOS]
        self.painel.alertar(alertas)

    def _laco_painel(self) -> None:
        """Atualiza o painel a 1 Hz até o encerramento.

        O painel vive numa thread própria porque a detecção de offline é dirigida
        pelo relógio: um nó que sumiu não gera evento nenhum, e sem alguém
        olhando o tempo o LCD ficaria exibindo a última temperatura para sempre.
        """
        while not self._parar.is_set():
            try:
                self.painel.atualizar(self.aplicacao.estado_bruto())
            except Exception:  # pragma: no cover - rede de segurança
                _log.exception("falha ao atualizar o painel")
            self._parar.wait(config.PERIODO_PAINEL_S)


def analisar_argumentos(argumentos=None) -> argparse.Namespace:
    """Lê a linha de comando.

    Args:
        argumentos: Lista de argumentos, ou `None` para usar `sys.argv`.

    Returns:
        Os argumentos analisados.
    """
    analisador = argparse.ArgumentParser(
        prog="pontocerto",
        description="Central do PontoCerto (Raspberry Pi 3).",
    )
    analisador.add_argument(
        "--porta", type=int, default=config.PORTA_HTTP, help="porta HTTP"
    )
    analisador.add_argument(
        "--banco", default=config.CAMINHO_BANCO, help="arquivo SQLite"
    )
    analisador.add_argument(
        "--id", default=config.ID_NO_PADRAO, help="identificador do no sensor"
    )
    analisador.add_argument(
        "--simulado",
        action="store_true",
        help="roda sem LCD, buzzer e LED (para desenvolver fora do Raspberry)",
    )
    analisador.add_argument(
        "--verboso", action="store_true", help="log em nivel DEBUG"
    )
    return analisador.parse_args(argumentos)


def main(argumentos=None) -> None:
    """Sobe a central a partir da linha de comando.

    Args:
        argumentos: Lista de argumentos, ou `None` para usar `sys.argv`.
    """
    args = analisar_argumentos(argumentos)
    logging.basicConfig(
        level=logging.DEBUG if args.verboso else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s | %(message)s",
        datefmt="%H:%M:%S",
    )

    central = Central(
        id_no=args.id,
        porta=args.porta,
        caminho_banco=args.banco,
        simulado=args.simulado,
    )
    print(f"PontoCerto no ar: http://{central.endereco}")
    print("conecte o celular a rede da central e abra esse endereco. Ctrl+C encerra.")
    central.servir()


if __name__ == "__main__":
    main()
