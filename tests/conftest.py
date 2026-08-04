"""Configuração comum da suíte.

Coloca `src/raspberry` no `sys.path` para que os testes importem `nucleo`,
`infra`, `drivers`, `hmi` e `web` com os mesmos nomes que o `main.py` usa dentro
do Raspberry. Assim o código não precisa de pacote instalável nem de manipulação
de path espalhada pelos módulos.
"""

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
CENTRAL = RAIZ / "src" / "raspberry"

if str(CENTRAL) not in sys.path:
    sys.path.insert(0, str(CENTRAL))
