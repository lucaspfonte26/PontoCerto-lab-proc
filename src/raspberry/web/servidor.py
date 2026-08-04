"""Servidor HTTP: contrato C3 e entrega da PWA.

Construído sobre `http.server` da biblioteca padrão, sem Flask. O Raspberry fica
sem internet enquanto é ponto de acesso da rede — cada dependência a instalar é
uma chance a mais de o sistema não subir no dia da demonstração. Para um nó
publicando a 1 Hz e um celular consultando a 1 Hz, `ThreadingHTTPServer` sobra.

A lógica das rotas vive em `Aplicacao`, separada do manipulador HTTP. Assim ela é
testável sem abrir socket, e o teste de socket vira só verificação de transporte.
"""

from __future__ import annotations

import json
import logging
import posixpath
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Dict, List, Optional
from urllib.parse import parse_qs, unquote, urlparse

import config
from infra.receptor import AncoraTempo, ErroPayload, interpretar
from nucleo.modelo import FaixaAlvo
from nucleo.relogio import agora

_log = logging.getLogger(__name__)

DIRETORIO_ESTATICO = Path(__file__).resolve().parent / "static"

# Um lote é no máximo o buffer do nó: 1800 leituras de ~50 bytes. Um megabyte dá
# folga de dez vezes e ainda impede que um cliente qualquer esgote a memória.
TAMANHO_MAXIMO_CORPO = 1_048_576

# O canvas da PWA tem algumas centenas de pixels de largura. Mandar uma amostra
# por pixel já é mais resolução do que a tela mostra; uma hora a 1 Hz seriam 3600
# pontos e ~80 KB por atualização, a 1 Hz, por Wi-Fi.
MAX_PONTOS_HISTORICO = 300

JANELA_HISTORICO_PADRAO_S = 900.0

TIPOS_MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".webmanifest": "application/manifest+json",
}


class Aplicacao:
    """Lógica das rotas do contrato C3, sem nenhuma dependência de socket."""

    def __init__(
        self,
        monitor,
        repositorio,
        ao_alertar: Optional[Callable[[List], None]] = None,
        relogio: Callable[[], float] = agora,
    ) -> None:
        """Monta a aplicação.

        Args:
            monitor: `nucleo.monitor.MonitorLata` da lata acompanhada.
            repositorio: `infra.repositorio.Repositorio` já aberto.
            ao_alertar: Chamado com a lista de alertas quando houver transição.
                É por aqui que o painel local recebe o aviso.
            relogio: Fonte de tempo. Injetável para os testes não dependerem do
                relógio de parede.
        """
        self.monitor = monitor
        self.repositorio = repositorio
        self._ao_alertar = ao_alertar
        self._relogio = relogio
        # Vive entre POSTs: é o que mantém coerente a linha do tempo quando o nó
        # drena um buffer represado em vários lotes seguidos.
        self._ancora = AncoraTempo()
        # O monitor guarda estado mutável e é tocado por duas threads: a que
        # atende o POST do nó e a que atende o GET do celular.
        self._trava = threading.Lock()

    def telemetria(self, payload) -> Dict:
        """Ingere um POST do nó.

        Args:
            payload: Corpo já desserializado, no contrato C1.

        Returns:
            Confirmação com o que foi aceito e o que foi descartado.

        Raises:
            ErroPayload: Se o corpo não respeitar o contrato C1.
        """
        chegada_s = self._relogio()
        pacote = interpretar(payload, chegada_s, self._ancora)
        self.repositorio.gravar(pacote.leituras)

        with self._trava:
            alertas = self.monitor.registrar(
                pacote.leituras, pacote.rssi_dbm, instante_contato_s=chegada_s
            )

        # Fora da trava de propósito: o painel toca buzzer e mexe em LED, e
        # segurar a trava durante isso atrasaria a resposta ao nó — que
        # interpretaria a demora como falha e reenviaria o lote inteiro.
        if alertas and self._ao_alertar is not None:
            self._ao_alertar(alertas)

        return {
            "ok": True,
            "recebidas": len(pacote.leituras),
            "descartadas": pacote.descartadas,
        }

    def estado_bruto(self):
        """Estado como objeto, sob a trava do monitor.

        Existe para o painel local, que precisa do `EstadoLata` e não do
        dicionário — e que roda numa terceira thread, além das duas do servidor.

        Returns:
            O `nucleo.modelo.EstadoLata` atual.
        """
        with self._trava:
            return self.monitor.estado(self._relogio())

    def estado(self) -> List[Dict]:
        """Fotografia atual do sistema.

        Returns:
            Lista de estados serializados. É lista mesmo havendo uma lata só:
            passar a acompanhar várias não deve quebrar a PWA.
        """
        return [self.estado_bruto().para_dicionario()]

    def historico(
        self, id_no: str, janela_s: float = JANELA_HISTORICO_PADRAO_S
    ) -> Dict:
        """Série de temperatura para o gráfico.

        Args:
            id_no: Nó desejado.
            janela_s: Quantos segundos para trás.

        Returns:
            Dicionário com `id`, `agora` e `pontos` (pares `[instante, °C]`). O
            campo `agora` existe porque o relógio do celular não é o da central:
            sem essa âncora, o eixo do tempo do gráfico sairia deslocado.
        """
        instante = self._relogio()
        leituras = self.repositorio.consultar(id_no, desde_s=instante - janela_s)
        return {
            "id": id_no,
            "agora": instante,
            "pontos": [
                [round(l.instante_s, 2), round(l.temperatura_c, 2)]
                for l in _decimar(leituras, MAX_PONTOS_HISTORICO)
            ],
        }

    def definir_alvo(self, payload) -> Dict:
        """Troca a faixa alvo.

        Aceita um perfil nomeado (`{"perfil": "chopp"}`) ou uma faixa explícita
        (`{"minimo_c": 2, "maximo_c": 5}`).

        Args:
            payload: Corpo já desserializado.

        Returns:
            A faixa que passou a valer.

        Raises:
            ValueError: Se o perfil não existir ou a faixa for inválida.
        """
        if not isinstance(payload, dict):
            raise ValueError("corpo precisa ser um objeto JSON")

        perfil = payload.get("perfil")
        if perfil is not None:
            if perfil not in config.PERFIS:
                raise ValueError(f"perfil desconhecido: {perfil}")
            faixa = config.PERFIS[perfil]
        else:
            minimo = payload.get("minimo_c")
            maximo = payload.get("maximo_c")
            if not isinstance(minimo, (int, float)) or not isinstance(
                maximo, (int, float)
            ):
                raise ValueError("informe 'perfil' ou 'minimo_c' e 'maximo_c'")
            rotulo = payload.get("rotulo") or "personalizado"
            faixa = FaixaAlvo(float(minimo), float(maximo), str(rotulo))

        with self._trava:
            self.monitor.definir_faixa(faixa)
            id_no = self.monitor.id_no
        self.repositorio.salvar_alvo(id_no, faixa)

        return {
            "ok": True,
            "faixa": {
                "minimo_c": faixa.minimo_c,
                "maximo_c": faixa.maximo_c,
                "rotulo": faixa.rotulo,
            },
        }

    @staticmethod
    def perfis() -> Dict[str, Dict[str, float]]:
        """Perfis de bebida disponíveis, para a PWA montar o seletor."""
        return {
            rotulo: {"minimo_c": faixa.minimo_c, "maximo_c": faixa.maximo_c}
            for rotulo, faixa in config.PERFIS.items()
        }


def _decimar(itens, maximo: int):
    """Reduz uma lista a no máximo `maximo` elementos, preservando o último.

    Args:
        itens: Sequência a reduzir.
        maximo: Tamanho máximo do resultado.

    Returns:
        Subamostragem uniforme incluindo as duas pontas — a mais antiga define a
        escala do gráfico, a mais recente é o que o usuário está olhando.
    """
    total = len(itens)
    if maximo <= 0 or total <= maximo:
        return list(itens)
    if maximo == 1:
        return [itens[-1]]

    # Distribuir sobre `total - 1` faz o último índice cair exatamente no fim,
    # sem precisar acrescentá-lo depois (o que estouraria o teto em um).
    passo = (total - 1) / (maximo - 1)
    indices = sorted({round(i * passo) for i in range(maximo)})
    return [itens[i] for i in indices]


class _Manipulador(BaseHTTPRequestHandler):
    """Traduz HTTP em chamadas de `Aplicacao`.

    A instância é injetada como atributo de classe por `criar_servidor`.
    """

    aplicacao: Optional[Aplicacao] = None
    protocol_version = "HTTP/1.1"
    server_version = "PontoCerto/1.0"

    def do_GET(self) -> None:  # noqa: N802 - nome exigido por BaseHTTPRequestHandler
        """Atende as rotas de leitura e serve os arquivos estáticos."""
        alvo = urlparse(self.path)
        caminho = unquote(alvo.path)

        try:
            if caminho == "/api/estado":
                self._responder_json(200, self.aplicacao.estado())
                return

            if caminho == "/api/perfis":
                self._responder_json(200, self.aplicacao.perfis())
                return

            if caminho.startswith("/api/historico/"):
                id_no = caminho[len("/api/historico/") :]
                if not id_no:
                    self._responder_erro(400, "informe o id do no")
                    return
                janela = _primeiro_float(
                    parse_qs(alvo.query).get("janela"), JANELA_HISTORICO_PADRAO_S
                )
                self._responder_json(200, self.aplicacao.historico(id_no, janela))
                return

            if caminho.startswith("/api/"):
                self._responder_erro(404, "rota desconhecida")
                return

            self._servir_estatico(caminho)

        except Exception:  # pragma: no cover - rede de segurança
            _log.exception("falha ao atender GET %s", self.path)
            self._responder_erro(500, "erro interno")

    def do_POST(self) -> None:  # noqa: N802 - nome exigido por BaseHTTPRequestHandler
        """Atende as rotas de escrita."""
        caminho = urlparse(self.path).path

        rotas = {
            "/api/telemetria": self.aplicacao.telemetria,
            "/api/alvo": self.aplicacao.definir_alvo,
        }
        tratador = rotas.get(caminho)
        if tratador is None:
            self._responder_erro(404, "rota desconhecida")
            return

        try:
            corpo = self._ler_corpo()
        except ValueError as erro:
            self._responder_erro(400, str(erro))
            return

        try:
            self._responder_json(200, tratador(corpo))
        except (ErroPayload, ValueError) as erro:
            # Payload fora do contrato é erro do cliente, não da central: a
            # distinção importa para o firmware, que reenvia o lote em 5xx e o
            # descarta em 4xx.
            self._responder_erro(400, str(erro))
        except Exception:  # pragma: no cover - rede de segurança
            _log.exception("falha ao atender POST %s", caminho)
            self._responder_erro(500, "erro interno")

    def log_message(self, formato: str, *args) -> None:  # noqa: A003
        """Redireciona o log do `http.server` para o `logging` do projeto.

        O padrão escreve direto no `stderr` e a 1 Hz isso enterra qualquer outra
        mensagem útil no terminal da central.
        """
        _log.debug("%s - %s", self.address_string(), formato % args)

    def _ler_corpo(self):
        """Lê e desserializa o corpo da requisição.

        Returns:
            O objeto desserializado.

        Raises:
            ValueError: Se o tamanho for inválido ou o JSON estiver malformado.
        """
        try:
            tamanho = int(self.headers.get("Content-Length", "0"))
        except (TypeError, ValueError):
            raise ValueError("Content-Length ausente ou invalido")

        if tamanho <= 0:
            raise ValueError("corpo vazio")
        if tamanho > TAMANHO_MAXIMO_CORPO:
            raise ValueError("corpo grande demais")

        bruto = self.rfile.read(tamanho)
        try:
            return json.loads(bruto.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as erro:
            raise ValueError(f"JSON invalido: {erro}")

    def _servir_estatico(self, caminho: str) -> None:
        """Entrega um arquivo de `web/static/`.

        Args:
            caminho: Caminho pedido na URL.
        """
        relativo = "index.html" if caminho in ("/", "") else caminho.lstrip("/")

        # `normpath` resolve os `..` antes da checagem; sem isso, `/../config.py`
        # sairia do diretório de estáticos.
        normalizado = posixpath.normpath(relativo)
        if normalizado.startswith("..") or posixpath.isabs(normalizado):
            self._responder_erro(404, "nao encontrado")
            return

        arquivo = (DIRETORIO_ESTATICO / normalizado).resolve()
        try:
            arquivo.relative_to(DIRETORIO_ESTATICO.resolve())
        except ValueError:
            self._responder_erro(404, "nao encontrado")
            return

        if not arquivo.is_file():
            self._responder_erro(404, "nao encontrado")
            return

        conteudo = arquivo.read_bytes()
        tipo = TIPOS_MIME.get(arquivo.suffix, "application/octet-stream")
        self._responder(200, conteudo, tipo, cacheavel=True)

    def _responder_json(self, status: int, corpo) -> None:
        """Serializa e envia uma resposta JSON."""
        self._responder(
            status,
            json.dumps(corpo, ensure_ascii=False).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    def _responder_erro(self, status: int, mensagem: str) -> None:
        """Envia uma resposta de erro no mesmo formato JSON das demais."""
        self._responder_json(status, {"erro": mensagem})

    def _responder(
        self,
        status: int,
        corpo: bytes,
        tipo: str,
        cacheavel: bool = False,
    ) -> None:
        """Escreve a resposta completa.

        Args:
            status: Código HTTP.
            corpo: Bytes já codificados.
            tipo: Valor do cabeçalho `Content-Type`.
            cacheavel: True para arquivos estáticos.
        """
        self.send_response(status)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header(
            "Cache-Control", "max-age=3600" if cacheavel else "no-store"
        )
        self.end_headers()
        self.wfile.write(corpo)


def _primeiro_float(valores, padrao: float) -> float:
    """Extrai o primeiro valor numérico de uma lista de query string.

    Args:
        valores: Lista devolvida por `parse_qs`, ou `None`.
        padrao: Valor a usar quando o parâmetro não veio ou não é número.

    Returns:
        O número, ou o padrão.
    """
    if not valores:
        return padrao
    try:
        convertido = float(valores[0])
    except (TypeError, ValueError):
        return padrao
    return convertido if convertido > 0 else padrao


def criar_servidor(
    aplicacao: Aplicacao, porta: int = 8000, endereco: str = ""
) -> ThreadingHTTPServer:
    """Cria o servidor HTTP já ligado à porta.

    Args:
        aplicacao: Aplicação que atenderá as rotas.
        porta: Porta TCP. Use `0` para o sistema escolher uma livre.
        endereco: Interface de escuta. Vazio significa todas — necessário para o
            celular alcançar a central pela rede que o Raspberry criou.

    Returns:
        O servidor, pronto para `serve_forever()`.
    """

    class Manipulador(_Manipulador):
        pass

    Manipulador.aplicacao = aplicacao
    return ThreadingHTTPServer((endereco, porta), Manipulador)
