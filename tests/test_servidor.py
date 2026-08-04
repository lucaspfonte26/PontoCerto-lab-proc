"""Testes do servidor — contrato C3.

Divididos em dois níveis de propósito: `TestAplicacao*` exercita a lógica das
rotas sem socket nenhum; `TestTransporte` sobe um servidor de verdade e fala HTTP
com ele. Assim, uma falha de rota não se disfarça de falha de rede e vice-versa.
"""

import json
import threading
import urllib.error
import urllib.request

import pytest

from infra.receptor import ErroPayload
from infra.repositorio import Repositorio
from nucleo.modelo import FaixaAlvo, Posicao
from nucleo.monitor import Alerta, MonitorLata
from web.servidor import Aplicacao, criar_servidor

FAIXA = FaixaAlvo(2.0, 5.0, "cerveja")


class RelogioFalso:
    """Relógio controlado pelo teste, para não depender do tempo de parede."""

    def __init__(self, inicio=1000.0):
        self.agora = inicio

    def __call__(self):
        return self.agora

    def avancar(self, segundos):
        self.agora += segundos


@pytest.fixture
def contexto():
    repositorio = Repositorio(":memory:")
    monitor = MonitorLata("lata01", FAIXA, janela_mediana=5)
    relogio = RelogioFalso()
    recebidos = []
    aplicacao = Aplicacao(
        monitor,
        repositorio,
        ao_alertar=recebidos.append,
        relogio=relogio,
    )
    yield aplicacao, relogio, recebidos
    repositorio.fechar()


def telemetria(temperaturas, seq_inicial=1, uptime_inicial=1000):
    """Monta um payload no contrato C1, como o firmware do nó faria."""
    leituras = [
        {
            "seq": seq_inicial + i,
            "t": temperatura,
            "uptime_ms": uptime_inicial + i * 1000,
        }
        for i, temperatura in enumerate(temperaturas)
    ]
    ultimo = leituras[-1]["uptime_ms"] if leituras else uptime_inicial
    return {
        "id": "lata01",
        "rssi": -58,
        "uptime_ms": ultimo,
        "leituras": leituras,
    }


class TestTelemetria:
    def test_payload_da_spec(self, contexto):
        aplicacao, _, _ = contexto
        resposta = aplicacao.telemetria(
            {
                "id": "lata01",
                "rssi": -58,
                "leituras": [{"seq": 1234, "t": 7.42, "uptime_ms": 998877}],
            }
        )
        assert resposta == {"ok": True, "recebidas": 1, "descartadas": 0}

    def test_grava_no_repositorio(self, contexto):
        aplicacao, relogio, _ = contexto
        aplicacao.telemetria(telemetria([7.0] * 5))
        historico = aplicacao.historico("lata01", janela_s=3600.0)
        assert len(historico["pontos"]) == 5

    def test_descarta_sentinela(self, contexto):
        aplicacao, _, _ = contexto
        resposta = aplicacao.telemetria(telemetria([7.0, -127.0, 7.1]))
        assert resposta["recebidas"] == 2
        assert resposta["descartadas"] == 1

    def test_payload_invalido(self, contexto):
        aplicacao, _, _ = contexto
        with pytest.raises(ErroPayload):
            aplicacao.telemetria({"leituras": []})

    def test_alerta_e_repassado(self, contexto):
        aplicacao, relogio, recebidos = contexto
        aplicacao.telemetria(telemetria([9.0] * 6))
        assert recebidos == []
        aplicacao.telemetria(telemetria([4.0] * 6, seq_inicial=7, uptime_inicial=7000))
        assert recebidos == [[Alerta.CHEGOU_NO_PONTO]]


class TestEstado:
    def test_e_sempre_uma_lista(self, contexto):
        """Contrato C3: lista de um elemento hoje, N amanhã, sem quebrar a PWA."""
        aplicacao, _, _ = contexto
        assert isinstance(aplicacao.estado(), list)
        assert len(aplicacao.estado()) == 1

    def test_reflete_a_telemetria(self, contexto):
        aplicacao, _, _ = contexto
        aplicacao.telemetria(telemetria([9.0] * 5))
        estado = aplicacao.estado()[0]
        assert estado["id"] == "lata01"
        assert estado["posicao"] == Posicao.QUENTE_DEMAIS.value
        assert estado["temperatura_c"] == pytest.approx(9.0)
        assert estado["enlace"]["rssi_dbm"] == -58

    def test_offline_por_timeout(self, contexto):
        aplicacao, relogio, _ = contexto
        aplicacao.telemetria(telemetria([9.0] * 5))
        relogio.avancar(60.0)
        assert aplicacao.estado()[0]["posicao"] == Posicao.OFFLINE.value

    def test_serializa_em_json(self, contexto):
        aplicacao, _, _ = contexto
        aplicacao.telemetria(telemetria([7.0] * 5))
        json.dumps(aplicacao.estado())


class TestHistorico:
    def test_janela_recorta(self, contexto):
        aplicacao, relogio, _ = contexto
        # Os dois relógios andam juntos: 100 s de central são 100 s de nó. Um
        # cenário em que só um deles avança não existe no sistema real, e testar
        # contra ele mediria a coerência da fixture, não a do código.
        aplicacao.telemetria(telemetria([10.0] * 10))
        relogio.avancar(100.0)
        aplicacao.telemetria(
            telemetria([9.0] * 10, seq_inicial=11, uptime_inicial=101_000)
        )
        recorte = aplicacao.historico("lata01", janela_s=30.0)
        assert len(recorte["pontos"]) == 10
        assert all(p[1] == pytest.approx(9.0) for p in recorte["pontos"])

    def test_traz_o_relogio_da_central(self, contexto):
        """O celular tem outro relógio; sem esta âncora o eixo x fica errado."""
        aplicacao, relogio, _ = contexto
        aplicacao.telemetria(telemetria([7.0] * 3))
        assert aplicacao.historico("lata01", 60.0)["agora"] == pytest.approx(
            relogio.agora
        )

    def test_decima_series_longas(self, contexto):
        """Uma hora a 1 Hz são 3600 pontos; o celular não precisa de todos."""
        aplicacao, _, _ = contexto
        for bloco in range(10):
            aplicacao.telemetria(
                telemetria(
                    [10.0] * 100,
                    seq_inicial=1 + bloco * 100,
                    uptime_inicial=1000 + bloco * 100_000,
                )
            )
        pontos = aplicacao.historico("lata01", janela_s=100_000.0)["pontos"]
        assert 0 < len(pontos) <= 300

    def test_no_sem_dados(self, contexto):
        aplicacao, _, _ = contexto
        assert aplicacao.historico("lata99", 60.0)["pontos"] == []


class TestAlvo:
    def test_faixa_explicita(self, contexto):
        aplicacao, _, _ = contexto
        resposta = aplicacao.definir_alvo(
            {"minimo_c": 8.0, "maximo_c": 12.0, "rotulo": "vinho_branco"}
        )
        assert resposta["faixa"]["minimo_c"] == pytest.approx(8.0)
        assert aplicacao.estado()[0]["faixa"]["rotulo"] == "vinho_branco"

    def test_perfil_nomeado(self, contexto):
        aplicacao, _, _ = contexto
        aplicacao.definir_alvo({"perfil": "chopp"})
        faixa = aplicacao.estado()[0]["faixa"]
        assert faixa["minimo_c"] == pytest.approx(0.0)
        assert faixa["maximo_c"] == pytest.approx(3.0)

    def test_persiste(self, contexto):
        aplicacao, _, _ = contexto
        aplicacao.definir_alvo({"perfil": "chopp"})
        assert aplicacao.repositorio.carregar_alvo("lata01") == FaixaAlvo(
            0.0, 3.0, "chopp"
        )

    def test_faixa_invertida_e_recusada(self, contexto):
        aplicacao, _, _ = contexto
        with pytest.raises(ValueError):
            aplicacao.definir_alvo({"minimo_c": 12.0, "maximo_c": 8.0})

    def test_perfil_inexistente_e_recusado(self, contexto):
        aplicacao, _, _ = contexto
        with pytest.raises(ValueError):
            aplicacao.definir_alvo({"perfil": "cafe"})

    def test_campos_faltando(self, contexto):
        aplicacao, _, _ = contexto
        with pytest.raises(ValueError):
            aplicacao.definir_alvo({})

    def test_reclassifica_a_bebida(self, contexto):
        aplicacao, _, _ = contexto
        aplicacao.telemetria(telemetria([10.0] * 6))
        assert aplicacao.estado()[0]["posicao"] == Posicao.QUENTE_DEMAIS.value
        aplicacao.definir_alvo({"perfil": "vinho_branco"})
        aplicacao.telemetria(telemetria([10.0] * 6, seq_inicial=7, uptime_inicial=7000))
        assert aplicacao.estado()[0]["posicao"] == Posicao.NO_PONTO.value

    def test_lista_de_perfis(self, contexto):
        aplicacao, _, _ = contexto
        perfis = aplicacao.perfis()
        assert "cerveja" in perfis
        assert perfis["cerveja"]["maximo_c"] == pytest.approx(5.0)


class TestTransporte:
    """Sobe um servidor real e fala HTTP com ele."""

    @pytest.fixture
    def servidor(self):
        repositorio = Repositorio(":memory:")
        aplicacao = Aplicacao(MonitorLata("lata01", FAIXA), repositorio)
        # Porta 0: o sistema operacional escolhe uma livre e não há colisão com
        # outro teste rodando em paralelo.
        httpd = criar_servidor(aplicacao, porta=0)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        yield base
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)
        repositorio.fechar()

    @staticmethod
    def _get(url):
        with urllib.request.urlopen(url, timeout=5) as resposta:
            return resposta.status, resposta.read(), resposta.headers

    @staticmethod
    def _post(url, corpo, tipo="application/json"):
        requisicao = urllib.request.Request(
            url,
            data=corpo if isinstance(corpo, bytes) else json.dumps(corpo).encode(),
            headers={"Content-Type": tipo},
            method="POST",
        )
        with urllib.request.urlopen(requisicao, timeout=5) as resposta:
            return resposta.status, json.loads(resposta.read())

    def test_ciclo_completo(self, servidor):
        status, corpo = self._post(f"{servidor}/api/telemetria", telemetria([7.0] * 5))
        assert status == 200
        assert corpo["recebidas"] == 5

        status, bruto, _ = self._get(f"{servidor}/api/estado")
        assert status == 200
        estado = json.loads(bruto)
        assert isinstance(estado, list)
        assert estado[0]["temperatura_c"] == pytest.approx(7.0)

        status, bruto, _ = self._get(f"{servidor}/api/historico/lata01?janela=3600")
        assert status == 200
        assert len(json.loads(bruto)["pontos"]) == 5

    def test_define_alvo_por_http(self, servidor):
        status, corpo = self._post(f"{servidor}/api/alvo", {"perfil": "chopp"})
        assert status == 200
        assert corpo["faixa"]["rotulo"] == "chopp"

    def test_pagina_inicial(self, servidor):
        status, corpo, cabecalhos = self._get(f"{servidor}/")
        assert status == 200
        assert cabecalhos["Content-Type"].startswith("text/html")
        assert b"PontoCerto" in corpo

    def test_arquivo_estatico(self, servidor):
        status, _, cabecalhos = self._get(f"{servidor}/app.js")
        assert status == 200
        assert "javascript" in cabecalhos["Content-Type"]

    def test_rota_desconhecida(self, servidor):
        with pytest.raises(urllib.error.HTTPError) as erro:
            self._get(f"{servidor}/nao-existe")
        assert erro.value.code == 404

    def test_json_malformado(self, servidor):
        with pytest.raises(urllib.error.HTTPError) as erro:
            self._post(f"{servidor}/api/telemetria", b"{isso nao e json")
        assert erro.value.code == 400

    def test_payload_fora_do_contrato(self, servidor):
        with pytest.raises(urllib.error.HTTPError) as erro:
            self._post(f"{servidor}/api/telemetria", {"leituras": []})
        assert erro.value.code == 400

    def test_travessia_de_diretorio_e_bloqueada(self, servidor):
        with pytest.raises(urllib.error.HTTPError) as erro:
            self._get(f"{servidor}/../../config.py")
        assert erro.value.code in (400, 404)

    def test_concorrencia(self, servidor):
        """O POST do nó e o GET do celular caem em threads diferentes."""
        erros = []

        def publicar(inicio):
            try:
                self._post(
                    f"{servidor}/api/telemetria",
                    telemetria([7.0] * 5, seq_inicial=inicio, uptime_inicial=inicio * 1000),
                )
            except Exception as e:  # pragma: no cover - só falha se houver bug
                erros.append(e)

        def consultar():
            try:
                self._get(f"{servidor}/api/estado")
            except Exception as e:  # pragma: no cover
                erros.append(e)

        threads = []
        for i in range(10):
            threads.append(threading.Thread(target=publicar, args=(1 + i * 5,)))
            threads.append(threading.Thread(target=consultar))
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        assert erros == []
