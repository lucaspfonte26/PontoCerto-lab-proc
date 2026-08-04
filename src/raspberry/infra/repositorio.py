"""Persistência em SQLite.

O SQLite é o que separa a central do nó em termos de memória: o ESP32-C3 tem
400 KB de SRAM volátil e guarda meia hora de curva; o Raspberry guarda a sessão
inteira e sobrevive a reboot. É por isso que o histórico e o gráfico moram aqui, e
não na borda.

Escolhido por vir na biblioteca padrão do Python: um banco a mais seria um serviço
a mais para subir na hora da demonstração, num Raspberry que está sem internet
porque virou ponto de acesso.
"""

from __future__ import annotations

import sqlite3
import threading
from typing import List, Optional, Sequence

from nucleo.modelo import FaixaAlvo, Leitura

_ESQUEMA = """
CREATE TABLE IF NOT EXISTS leitura (
    id_no         TEXT NOT NULL,
    seq           INTEGER NOT NULL,
    instante_s    REAL NOT NULL,
    temperatura_c REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_leitura_no_instante
    ON leitura (id_no, instante_s);

CREATE TABLE IF NOT EXISTS alvo (
    id_no    TEXT PRIMARY KEY,
    minimo_c REAL NOT NULL,
    maximo_c REAL NOT NULL,
    rotulo   TEXT NOT NULL
);
"""

LIMITE_PADRAO = 5000


class Repositorio:
    """Guarda leituras e faixas alvo.

    A coluna `id_no` existe desde já, com uma lata só. É a costura barata que
    torna a generalização para várias latas uma questão de interface, e não de
    migração de banco.
    """

    def __init__(self, caminho: str = ":memory:") -> None:
        """Abre (ou cria) o banco e garante o esquema.

        Args:
            caminho: Arquivo do banco, ou `":memory:"` para banco volátil.
        """
        self.caminho = caminho
        # O servidor é multi-thread: o POST do nó e o GET do celular podem cair
        # em threads diferentes. A conexão do sqlite3 recusaria isso por padrão,
        # então a exclusão mútua passa a ser responsabilidade nossa.
        self._conexao = sqlite3.connect(caminho, check_same_thread=False)
        self._conexao.row_factory = sqlite3.Row
        self._trava = threading.Lock()
        with self._trava:
            self._conexao.executescript(_ESQUEMA)
            self._conexao.commit()

    def fechar(self) -> None:
        """Fecha a conexão."""
        with self._trava:
            self._conexao.close()

    def gravar(self, leituras: Sequence[Leitura]) -> int:
        """Insere um lote de leituras.

        Args:
            leituras: Amostras já validadas.

        Returns:
            Quantas linhas foram inseridas.
        """
        if not leituras:
            return 0

        linhas = [
            (l.id_no, l.seq, l.instante_s, l.temperatura_c) for l in leituras
        ]
        with self._trava:
            self._conexao.executemany(
                "INSERT INTO leitura (id_no, seq, instante_s, temperatura_c) "
                "VALUES (?, ?, ?, ?)",
                linhas,
            )
            self._conexao.commit()
        return len(linhas)

    def consultar(
        self,
        id_no: str,
        desde_s: Optional[float] = None,
        limite: int = LIMITE_PADRAO,
    ) -> List[Leitura]:
        """Recupera a série de um nó.

        Args:
            id_no: Nó desejado.
            desde_s: Instante mínimo, ou `None` para não filtrar.
            limite: Número máximo de amostras.

        Returns:
            As leituras **mais recentes** dentro do filtro, em ordem cronológica
            crescente. O corte é pelo fim porque quem consulta quer desenhar o
            trecho atual da curva, não o começo dela.
        """
        condicao = "id_no = ?"
        parametros: List[object] = [id_no]
        if desde_s is not None:
            condicao += " AND instante_s >= ?"
            parametros.append(desde_s)
        parametros.append(limite)

        with self._trava:
            cursor = self._conexao.execute(
                f"SELECT id_no, seq, instante_s, temperatura_c FROM leitura "
                f"WHERE {condicao} ORDER BY instante_s DESC LIMIT ?",
                parametros,
            )
            linhas = cursor.fetchall()

        return [
            Leitura(
                id_no=linha["id_no"],
                seq=linha["seq"],
                temperatura_c=linha["temperatura_c"],
                instante_s=linha["instante_s"],
            )
            for linha in reversed(linhas)
        ]

    def salvar_alvo(self, id_no: str, faixa: FaixaAlvo) -> None:
        """Persiste a faixa alvo de um nó.

        Args:
            id_no: Nó ao qual a faixa se aplica.
            faixa: Faixa escolhida pelo usuário.
        """
        with self._trava:
            self._conexao.execute(
                "INSERT INTO alvo (id_no, minimo_c, maximo_c, rotulo) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(id_no) DO UPDATE SET "
                "minimo_c = excluded.minimo_c, "
                "maximo_c = excluded.maximo_c, "
                "rotulo = excluded.rotulo",
                (id_no, faixa.minimo_c, faixa.maximo_c, faixa.rotulo),
            )
            self._conexao.commit()

    def carregar_alvo(self, id_no: str) -> Optional[FaixaAlvo]:
        """Recupera a faixa alvo persistida.

        Args:
            id_no: Nó desejado.

        Returns:
            A faixa gravada, ou `None` se o usuário nunca configurou. Recuperar
            isso no arranque é o que faz o sistema voltar do reboot já sabendo o
            que a pessoa quer, sem reconfiguração.
        """
        with self._trava:
            cursor = self._conexao.execute(
                "SELECT minimo_c, maximo_c, rotulo FROM alvo WHERE id_no = ?",
                (id_no,),
            )
            linha = cursor.fetchone()

        if linha is None:
            return None
        return FaixaAlvo(
            minimo_c=linha["minimo_c"],
            maximo_c=linha["maximo_c"],
            rotulo=linha["rotulo"],
        )
