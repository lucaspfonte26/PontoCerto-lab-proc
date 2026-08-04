"""LCD1602 no barramento I2C.

Envolve o `CharLCD1602` da Freenove (`libs_freenove/LCD1602.py`, copiado da
aula10 sem alteração) atrás de uma interface de duas linhas.

Duas responsabilidades próprias:

**Truncar em 16 colunas.** O LCD1602 não avisa quando o texto não cabe: ele
simplesmente escreve por cima da memória e a linha sai embaralhada. Cortar aqui
transforma uma falha silenciosa numa linha incompleta, que é visível.

**Não repintar o que não mudou.** Cada escrita são dezenas de transações I2C com
`sleep` embutido. Reescrever o mesmo texto a 1 Hz ocuparia o barramento à toa.
"""

from __future__ import annotations

import logging
from typing import Optional, Tuple

_log = logging.getLogger(__name__)

COLUNAS = 16
LINHAS = 2


class Display:
    """LCD1602 de duas linhas por dezesseis colunas.

    Attributes:
        simulado: True quando não há hardware por trás.
        linhas: Último conteúdo enviado, já truncado.
    """

    def __init__(self, simulado: bool = False) -> None:
        """Inicializa o LCD.

        Args:
            simulado: Força o modo sem hardware.
        """
        self.simulado = simulado
        self.linhas: Tuple[str, str] = ("", "")
        self._lcd: Optional[object] = None

        if not simulado:
            try:
                from libs_freenove.LCD1602 import CharLCD1602

                lcd = CharLCD1602()
                lcd.init_lcd()
                lcd.clear()
                self._lcd = lcd
            except Exception as erro:  # pragma: no cover - depende de hardware
                _log.warning("LCD1602 indisponível (%s); modo simulado", erro)
                self.simulado = True

    def mostrar(self, linha1: str, linha2: str = "") -> None:
        """Escreve as duas linhas do display.

        Args:
            linha1: Texto da linha superior.
            linha2: Texto da linha inferior.
        """
        novas = (self._ajustar(linha1), self._ajustar(linha2))
        if novas == self.linhas:
            return

        self.linhas = novas
        if self._lcd is None:
            _log.debug("LCD simulado | %s | %s", novas[0].strip(), novas[1].strip())
            return

        for indice, texto in enumerate(novas):  # pragma: no cover - hardware
            self._lcd.write(0, indice, texto)

    def limpar(self) -> None:
        """Apaga o display."""
        self.linhas = ("", "")
        if self._lcd is not None:  # pragma: no cover - depende de hardware
            self._lcd.clear()

    def fechar(self) -> None:
        """Apaga e solta o dispositivo."""
        self.limpar()
        self._lcd = None

    @staticmethod
    def _ajustar(texto: str) -> str:
        """Corta em 16 colunas e completa com espaços.

        O preenchimento à direita apaga o resto da linha anterior; sem ele,
        sobras de um texto mais longo continuariam visíveis.

        Args:
            texto: Conteúdo desejado.

        Returns:
            Exatamente `COLUNAS` caracteres.
        """
        return texto[:COLUNAS].ljust(COLUNAS)
