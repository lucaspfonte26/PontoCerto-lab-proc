"""LED de status da central.

Convenção do grupo desde a aula9: LED no GPIO 17.
"""

from __future__ import annotations

import logging
import threading
from typing import Optional

_log = logging.getLogger(__name__)


class LedStatus:
    """LED de sinalização, com piscada em segundo plano.

    Attributes:
        pino: GPIO usado.
        simulado: True quando não há hardware por trás.
        aceso: Estado lógico atual.
    """

    def __init__(self, pino: int = 17, simulado: bool = False) -> None:
        """Prepara o LED.

        Args:
            pino: Número do GPIO (numeração BCM).
            simulado: Força o modo sem hardware.
        """
        self.pino = pino
        self.simulado = simulado
        self.aceso = False
        self._led = None
        self._parar = threading.Event()
        self._thread: Optional[threading.Thread] = None

        if not simulado:
            try:
                from gpiozero import LED  # import local: só existe no Raspberry

                self._led = LED(pino)
            except Exception as erro:  # pragma: no cover - depende de hardware
                _log.warning("LED %d indisponível (%s); modo simulado", pino, erro)
                self.simulado = True

    def ligar(self) -> None:
        """Acende o LED e cancela qualquer piscada em curso."""
        self._interromper()
        self.aceso = True
        if self._led is not None:  # pragma: no cover - depende de hardware
            self._led.on()

    def desligar(self) -> None:
        """Apaga o LED e cancela qualquer piscada em curso."""
        self._interromper()
        self.aceso = False
        if self._led is not None:  # pragma: no cover - depende de hardware
            self._led.off()

    def piscar(self, vezes: int = 3, intervalo_s: float = 0.2) -> None:
        """Pisca em segundo plano e retorna imediatamente.

        Piscar bloqueando pararia a ingestão de telemetria enquanto o LED
        acende — leituras seriam perdidas por causa de um efeito visual.

        Args:
            vezes: Número de piscadas.
            intervalo_s: Duração de cada meio-ciclo.
        """
        self._interromper()
        self._parar.clear()
        self._thread = threading.Thread(
            target=self._ciclo_piscar,
            args=(vezes, intervalo_s),
            daemon=True,
        )
        self._thread.start()

    def fechar(self) -> None:
        """Apaga e libera o GPIO."""
        self.desligar()
        if self._led is not None:  # pragma: no cover - depende de hardware
            self._led.close()
            self._led = None

    def _ciclo_piscar(self, vezes: int, intervalo_s: float) -> None:
        """Laço da piscada, executado na thread de segundo plano."""
        for _ in range(vezes):
            if self._parar.is_set():
                return
            self.aceso = True
            if self._led is not None:  # pragma: no cover - depende de hardware
                self._led.on()
            if self._parar.wait(intervalo_s):
                return
            self.aceso = False
            if self._led is not None:  # pragma: no cover - depende de hardware
                self._led.off()
            if self._parar.wait(intervalo_s):
                return

    def _interromper(self) -> None:
        """Encerra a thread de piscada, se houver."""
        self._parar.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.0)
        self._thread = None
