"""Buzzer passivo da central.

Convenção do grupo desde a aula9: buzzer passivo no GPIO 4, acionado por
`TonalBuzzer` — passivo aceita nota, o que permite distinguir os avisos pelo som
e não só pelo número de bipes.

**Este é o periférico que justifica a central existir.** A lata pode estar dentro
de um congelador fechado, num cooler, do outro lado da sala. O alerta precisa
tocar onde a *pessoa* está, e é exatamente onde a lata não está.
"""

from __future__ import annotations

import logging
import threading
from typing import Optional

_log = logging.getLogger(__name__)

# Agudo curto para "chegou no ponto" — corta o ruído ambiente de uma festa.
TOM_AGUDO = "A5"
# Grave longo para "gelou demais" — som de problema, distinguível sem olhar.
TOM_GRAVE = "C4"


class Buzzer:
    """Buzzer passivo, sempre não bloqueante.

    Attributes:
        pino: GPIO usado.
        simulado: True quando não há hardware por trás.
        tocando: True enquanto uma sequência está em andamento.
    """

    def __init__(self, pino: int = 4, simulado: bool = False) -> None:
        """Prepara o buzzer.

        Args:
            pino: Número do GPIO (numeração BCM).
            simulado: Força o modo sem hardware.
        """
        self.pino = pino
        self.simulado = simulado
        self.tocando = False
        self._buzzer = None
        self._parar = threading.Event()
        self._thread: Optional[threading.Thread] = None

        if not simulado:
            try:
                from gpiozero import TonalBuzzer  # só existe no Raspberry

                self._buzzer = TonalBuzzer(pino)
            except Exception as erro:  # pragma: no cover - depende de hardware
                _log.warning(
                    "buzzer %d indisponível (%s); modo simulado", pino, erro
                )
                self.simulado = True

    def bipes(
        self,
        vezes: int = 3,
        tom: str = TOM_AGUDO,
        duracao_s: float = 0.12,
        intervalo_s: float = 0.08,
    ) -> None:
        """Toca uma sequência de bipes curtos, em segundo plano.

        Args:
            vezes: Número de bipes.
            tom: Nota no formato aceito pelo `TonalBuzzer` (ex.: `"A5"`).
            duracao_s: Duração de cada bipe.
            intervalo_s: Silêncio entre bipes.
        """
        self._disparar(
            [(tom, duracao_s, intervalo_s) for _ in range(vezes)]
        )

    def tom_grave(self, duracao_s: float = 1.5, tom: str = TOM_GRAVE) -> None:
        """Toca um único tom grave e longo.

        Args:
            duracao_s: Duração do tom.
            tom: Nota a tocar.
        """
        self._disparar([(tom, duracao_s, 0.0)])

    def silenciar(self) -> None:
        """Interrompe imediatamente o que estiver tocando."""
        self._parar.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        self._thread = None
        self.tocando = False
        self._calar()

    def fechar(self) -> None:
        """Silencia e libera o GPIO."""
        self.silenciar()
        if self._buzzer is not None:  # pragma: no cover - depende de hardware
            self._buzzer.close()
            self._buzzer = None

    def _disparar(self, sequencia) -> None:
        """Inicia uma sequência em segundo plano.

        Tocar de forma bloqueante seguraria o laço do painel — e, com o buzzer
        acionado a partir da ingestão, seguraria a resposta do POST do nó. O
        firmware interpretaria isso como falha e reenviaria o lote.

        Args:
            sequencia: Lista de `(tom, duração, intervalo)`.
        """
        self.silenciar()
        self._parar.clear()
        self.tocando = True
        self._thread = threading.Thread(
            target=self._tocar, args=(sequencia,), daemon=True
        )
        self._thread.start()

    def _tocar(self, sequencia) -> None:
        """Laço da sequência, executado na thread de segundo plano."""
        try:
            for tom, duracao_s, intervalo_s in sequencia:
                if self._parar.is_set():
                    return
                if self._buzzer is not None:  # pragma: no cover - hardware
                    self._buzzer.play(tom)
                else:
                    _log.debug("buzzer simulado: %s por %.2fs", tom, duracao_s)
                if self._parar.wait(duracao_s):
                    return
                self._calar()
                if intervalo_s and self._parar.wait(intervalo_s):
                    return
        finally:
            self._calar()
            self.tocando = False

    def _calar(self) -> None:
        """Interrompe a nota corrente."""
        if self._buzzer is not None:  # pragma: no cover - depende de hardware
            try:
                self._buzzer.stop()
            except Exception:
                pass
