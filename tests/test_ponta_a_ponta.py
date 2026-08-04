"""Teste ponta a ponta: o sistema inteiro, por HTTP real, sem hardware.

Sobe a central de verdade — servidor `http.server`, banco SQLite em arquivo,
painel em modo simulado — e faz o papel do nó sensor: publica no contrato C1 uma
curva de resfriamento newtoniana, em lotes, como o firmware do ESP32-C3 faz.

O que este teste cobre e nenhum teste de unidade cobre:

* o payload que o firmware emite atravessa receptor, monitor, repositório e
  servidor sem tradução manual em nenhum ponto;
* transições atravessam a pilha e chegam ao painel como alerta, uma única vez;
* a perda de pacotes é contabilizada mesmo quando a causa é uma leitura
  descartada pela validação, e não uma lacuna de rede;
* offline por timeout dispara sem que ninguém envie evento nenhum;
* o histórico sobrevive ao encerramento da central.

O relógio é injetado para que 10 minutos de resfriamento caibam em milissegundos
e o resultado não dependa da velocidade da máquina.
"""

import json
import math
import random
import urllib.error
import urllib.request

import pytest

from infra.repositorio import Repositorio
from main import Central
from nucleo.modelo import Posicao
from nucleo.monitor import Alerta

# Curva sintética: 25 °C num ambiente a −5 °C, com constante de tempo de 5 min.
# Atravessa a faixa da cerveja (2 a 5 °C) por volta dos 330 s e sai por baixo
# perto dos 450 s — os dois alertas do sistema num único experimento.
TEMPERATURA_INICIAL_C = 25.0
AMBIENTE_C = -5.0
TAU_S = 300.0

DURACAO_S = 600
TAMANHO_LOTE = 60
INSTANTE_INICIAL = 1_700_000_000.0

SEGUNDO_OMITIDO = 150  # lacuna de `seq`: leituras que nunca chegaram
SEGUNDO_SENTINELA = 290  # DS18B20 devolvendo −127 °C no meio da série

FAIXA_MINIMA_C = 2.0
FAIXA_MAXIMA_C = 5.0


def curva(segundo: int) -> float:
    """Temperatura da bebida no instante `segundo`."""
    return AMBIENTE_C + (TEMPERATURA_INICIAL_C - AMBIENTE_C) * math.exp(
        -segundo / TAU_S
    )


class RelogioSimulado:
    """Relógio controlado pelo teste."""

    def __init__(self, inicio: float = INSTANTE_INICIAL) -> None:
        self.instante = inicio

    def __call__(self) -> float:
        return self.instante

    def avancar(self, segundos: float) -> None:
        self.instante += segundos


class NoSimulado:
    """Faz o papel do firmware: monta e publica o payload do contrato C1."""

    def __init__(self, base: str, id_no: str = "lata01") -> None:
        self.base = base
        self.id_no = id_no
        self.proximo_seq = 1
        self.enviadas = 0

    def publicar(self, segundos, uptime_envio_s=None) -> dict:
        """Publica um lote de leituras.

        Args:
            segundos: Instantes (em segundos desde o início) das amostras.
            uptime_envio_s: Uptime do nó no momento do envio. Sem ele, assume-se
                que o lote é a ponta do buffer.

        Returns:
            A resposta da central.
        """
        leituras = []
        for segundo in segundos:
            seq = self.proximo_seq
            self.proximo_seq += 1

            if segundo == SEGUNDO_OMITIDO:
                # Amostra que nunca chega: é assim que a lacuna de `seq` aparece.
                continue

            temperatura = (
                -127.0
                if segundo == SEGUNDO_SENTINELA
                else round(curva(segundo) + random.Random(segundo).uniform(-0.05, 0.05), 2)
            )
            leituras.append(
                {"seq": seq, "t": temperatura, "uptime_ms": segundo * 1000}
            )

        self.enviadas += len(leituras)
        if uptime_envio_s is None:
            uptime_envio_s = max(segundos)

        return requisitar(
            f"{self.base}/api/telemetria",
            {
                "id": self.id_no,
                "rssi": -61,
                "uptime_ms": int(uptime_envio_s * 1000),
                "leituras": leituras,
            },
        )


def requisitar(url: str, corpo=None):
    """GET ou POST em JSON, conforme haja corpo."""
    if corpo is None:
        with urllib.request.urlopen(url, timeout=10) as resposta:
            return json.loads(resposta.read())

    requisicao = urllib.request.Request(
        url,
        data=json.dumps(corpo).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(requisicao, timeout=10) as resposta:
        return json.loads(resposta.read())


class Experimento:
    """O que a simulação observou, para os testes examinarem depois."""

    def __init__(self):
        self.por_lote = {}
        self.alertas = []
        self.historico = None
        self.estado_offline = None
        self.resposta_alvo = None
        self.respostas_telemetria = []
        self.caminho_banco = ""
        self.enviadas = 0


@pytest.fixture(scope="module")
def experimento(tmp_path_factory):
    """Roda o experimento inteiro uma vez; os testes só verificam o resultado."""
    caminho_banco = str(tmp_path_factory.mktemp("central") / "pontocerto.db")
    relogio = RelogioSimulado()
    registro = Experimento()
    registro.caminho_banco = caminho_banco

    central = Central(
        id_no="lata01",
        porta=0,
        caminho_banco=caminho_banco,
        simulado=True,
        relogio=relogio,
    )
    central.iniciar()
    base = f"http://127.0.0.1:{central.porta}"

    try:
        registro.resposta_alvo = requisitar(
            f"{base}/api/alvo", {"perfil": "cerveja"}
        )

        no = NoSimulado(base)
        for lote in range(1, DURACAO_S // TAMANHO_LOTE + 1):
            primeiro = (lote - 1) * TAMANHO_LOTE + 1
            segundos = range(primeiro, primeiro + TAMANHO_LOTE)

            # O nó acumula durante o lote e publica ao fim dele: o tempo avança
            # antes do POST, e a reconstrução ancora a leitura mais recente aqui.
            relogio.avancar(TAMANHO_LOTE)
            registro.respostas_telemetria.append(no.publicar(segundos))

            registro.por_lote[lote] = requisitar(f"{base}/api/estado")[0]

        registro.historico = requisitar(
            f"{base}/api/historico/lata01?janela=3600"
        )

        # Nó some: ninguém emite evento, só o relógio anda.
        relogio.avancar(60.0)
        registro.estado_offline = requisitar(f"{base}/api/estado")[0]

        registro.alertas = list(central.alertas)
        registro.enviadas = no.enviadas
    finally:
        central.parar()

    return registro


class TestConfiguracao:
    def test_faixa_definida_pelo_celular(self, experimento):
        assert experimento.resposta_alvo["faixa"]["rotulo"] == "cerveja"
        assert experimento.resposta_alvo["faixa"]["minimo_c"] == pytest.approx(
            FAIXA_MINIMA_C
        )

    def test_faixa_vale_para_a_classificacao(self, experimento):
        faixa = experimento.por_lote[1]["faixa"]
        assert faixa["maximo_c"] == pytest.approx(FAIXA_MAXIMA_C)


class TestIngestao:
    def test_todos_os_lotes_aceitos(self, experimento):
        assert all(r["ok"] for r in experimento.respostas_telemetria)

    def test_sentinela_descartada_no_caminho(self, experimento):
        descartadas = sum(
            r["descartadas"] for r in experimento.respostas_telemetria
        )
        assert descartadas == 1

    def test_conta_o_que_entrou(self, experimento):
        recebidas = sum(r["recebidas"] for r in experimento.respostas_telemetria)
        # Uma leitura foi omitida pelo nó e outra foi recusada pela validação.
        assert recebidas == DURACAO_S - 2

    def test_perda_soma_lacuna_e_descarte(self, experimento):
        """A lacuna de rede e a leitura recusada contam igual: dado que faltou."""
        enlace = experimento.por_lote[10]["enlace"]
        assert enlace["pacotes_recebidos"] == DURACAO_S - 2
        assert enlace["pacotes_perdidos"] == 2

    def test_rssi_chega_ao_celular(self, experimento):
        assert experimento.por_lote[1]["enlace"]["rssi_dbm"] == -61


class TestClassificacao:
    def test_comeca_quente(self, experimento):
        assert experimento.por_lote[1]["posicao"] == Posicao.QUENTE_DEMAIS.value

    def test_esta_esfriando(self, experimento):
        assert experimento.por_lote[3]["tendencia"] == "ESFRIANDO"

    def test_temperatura_segue_a_curva(self, experimento):
        for lote in (1, 3, 5, 8, 10):
            esperado = curva(lote * TAMANHO_LOTE)
            assert experimento.por_lote[lote]["temperatura_c"] == pytest.approx(
                esperado, abs=0.5
            ), f"lote {lote}"

    def test_entra_na_faixa(self, experimento):
        assert experimento.por_lote[6]["posicao"] == Posicao.NO_PONTO.value
        assert experimento.por_lote[7]["posicao"] == Posicao.NO_PONTO.value

    def test_passa_do_ponto_e_gela(self, experimento):
        assert experimento.por_lote[8]["posicao"] == Posicao.GELADA_DEMAIS.value
        assert experimento.por_lote[10]["posicao"] == Posicao.GELADA_DEMAIS.value


class TestPrevisao:
    def test_recupera_a_constante_de_tempo(self, experimento):
        """Sem sensor de ambiente: τ e T_amb saem da própria curva."""
        estimativa = experimento.por_lote[5]["estimativa"]
        assert estimativa["tau_s"] == pytest.approx(TAU_S, rel=0.20)
        assert estimativa["temperatura_ambiente_c"] == pytest.approx(
            AMBIENTE_C, abs=2.0
        )

    def test_previsao_bate_com_o_analitico(self, experimento):
        estimativa = experimento.por_lote[3]["estimativa"]
        atual = curva(3 * TAMANHO_LOTE)
        esperado = TAU_S * math.log(
            (atual - AMBIENTE_C) / (FAIXA_MAXIMA_C - AMBIENTE_C)
        )
        assert estimativa["alcancavel"] is True
        assert estimativa["segundos_restantes"] == pytest.approx(
            esperado, rel=0.30
        )

    def test_previsao_diminui(self, experimento):
        restantes = [
            experimento.por_lote[lote]["estimativa"]["segundos_restantes"]
            for lote in (2, 3, 4, 5)
        ]
        assert all(r is not None for r in restantes)
        assert restantes == sorted(restantes, reverse=True)

    def test_no_ponto_zera_a_previsao(self, experimento):
        assert experimento.por_lote[6]["estimativa"]["segundos_restantes"] == 0.0

    def test_confianca_declarada(self, experimento):
        assert experimento.por_lote[5]["estimativa"]["confianca"] == "BOA"


class TestAlertas:
    def test_exatamente_dois_alertas(self, experimento):
        """Um por travessia de fronteira, na borda — nunca em repetição."""
        assert experimento.alertas == [
            Alerta.CHEGOU_NO_PONTO,
            Alerta.GELOU_DEMAIS,
        ]


class TestOffline:
    def test_silencio_do_no_vira_offline(self, experimento):
        assert experimento.estado_offline["posicao"] == Posicao.OFFLINE.value

    def test_nao_congela_o_ultimo_valor(self, experimento):
        assert experimento.estado_offline["temperatura_c"] is None

    def test_informa_ha_quanto_tempo(self, experimento):
        assert experimento.estado_offline["enlace"]["segundos_desde_ultima"] > 55


class TestHistorico:
    def test_devolve_a_curva(self, experimento):
        pontos = experimento.historico["pontos"]
        assert len(pontos) > 50
        assert pontos == sorted(pontos, key=lambda p: p[0])

    def test_curva_e_decrescente(self, experimento):
        pontos = experimento.historico["pontos"]
        assert pontos[0][1] > pontos[-1][1]
        assert pontos[0][1] == pytest.approx(curva(1), abs=1.0)

    def test_ancora_de_tempo(self, experimento):
        assert experimento.historico["agora"] >= experimento.historico["pontos"][-1][0]


@pytest.fixture(scope="module")
def dreno(tmp_path_factory):
    """Queda de rede e recuperação: o cenário que o buffer do nó existe para servir.

    A lata vai para o congelador fechado, o 2,4 GHz é atenuado pela chapa e o nó
    fica três minutos sem alcançar a central. Ele continua medindo e acumulando.
    Quando o sinal volta, despeja o buffer em lotes sucessivos — do mais antigo
    para o mais novo, que é como o firmware drena.
    """
    caminho = str(tmp_path_factory.mktemp("dreno") / "pontocerto.db")
    relogio = RelogioSimulado()
    central = Central(
        id_no="lata01",
        porta=0,
        caminho_banco=caminho,
        simulado=True,
        relogio=relogio,
    )
    central.iniciar()
    base = f"http://127.0.0.1:{central.porta}"
    resultado = {}

    try:
        no = NoSimulado(base)

        def lote(indice, uptime_envio_s):
            primeiro = (indice - 1) * TAMANHO_LOTE + 1
            return no.publicar(
                range(primeiro, primeiro + TAMANHO_LOTE), uptime_envio_s
            )

        # Operação normal: dois lotes publicados assim que ficam prontos.
        for indice in (1, 2):
            relogio.avancar(TAMANHO_LOTE)
            lote(indice, indice * TAMANHO_LOTE)

        # Rede cai. O relógio anda três minutos, o nó mede e guarda, nada chega.
        relogio.avancar(3 * TAMANHO_LOTE)
        resultado["estado_na_queda"] = requisitar(f"{base}/api/estado")[0]

        # Sinal volta: três lotes em sequência, sem tempo mensurável entre eles.
        # O uptime do envio é o mesmo nos três — o nó está em 300 s.
        for indice in (3, 4, 5):
            lote(indice, 5 * TAMANHO_LOTE)

        resultado["estado_apos"] = requisitar(f"{base}/api/estado")[0]
        resultado["historico"] = requisitar(
            f"{base}/api/historico/lata01?janela=3600"
        )
    finally:
        central.parar()

    return resultado


class TestQuedaDeRedeERecuperacao:
    def test_silencio_do_no_e_percebido(self, dreno):
        assert dreno["estado_na_queda"]["posicao"] == Posicao.OFFLINE.value

    def test_volta_a_operar_depois_do_dreno(self, dreno):
        assert dreno["estado_apos"]["posicao"] != Posicao.OFFLINE.value

    def test_so_falta_o_que_ja_faltava(self, dreno):
        """A queda de rede não custa leitura nenhuma: o buffer as segurou.

        As duas ausências são as injetadas de propósito — a amostra omitida no
        segundo 150 e a sentinela de −127 °C no segundo 290 —, e ambas caem
        dentro dos 300 s deste cenário.
        """
        enlace = dreno["estado_apos"]["enlace"]
        assert enlace["pacotes_recebidos"] == 5 * TAMANHO_LOTE - 2
        assert enlace["pacotes_perdidos"] == 2

    def test_curva_do_periodo_sem_rede_ocupa_o_tempo_certo(self, dreno):
        """O ponto do buffer: cinco minutos medidos ocupam cinco minutos de curva.

        Sem a âncora compartilhada, os três lotes do dreno seriam empurrados para
        o instante da chegada e a curva do congelador viraria uma coluna vertical.
        """
        pontos = dreno["historico"]["pontos"]
        assert pontos[-1][0] - pontos[0][0] == pytest.approx(
            5 * TAMANHO_LOTE - 1, abs=2.0
        )

    def test_instantes_estritamente_crescentes(self, dreno):
        instantes = [p[0] for p in dreno["historico"]["pontos"]]
        assert instantes == sorted(instantes)
        assert len(set(instantes)) == len(instantes)

    def test_curva_nao_tem_degrau(self, dreno):
        """Nenhum salto para trás: é assim que a quebra da linha do tempo apareceria.

        Não dá para exigir monotonicidade estrita — perto do fim, a queda por
        segundo é menor que o ruído de ±0,05 °C do sensor, e a série sobe e desce
        de centésimos. O que o resfriamento nunca faz é pular vários graus para
        cima, e é isso que uma emenda de lotes fora de ordem produziria.
        """
        temperaturas = [p[1] for p in dreno["historico"]["pontos"]]
        maior_subida = max(
            (b - a for a, b in zip(temperaturas, temperaturas[1:])), default=0.0
        )
        assert maior_subida < 0.2, f"salto de {maior_subida:.2f} C entre amostras"
        assert temperaturas[0] - temperaturas[-1] > 15.0

    def test_estimador_aproveita_o_buffer(self, dreno):
        """A curva recuperada é boa o bastante para o ajuste — não só para o gráfico."""
        estimativa = dreno["estado_apos"]["estimativa"]
        assert estimativa["confianca"] == "BOA"
        assert estimativa["tau_s"] == pytest.approx(TAU_S, rel=0.25)


class TestPersistencia:
    def test_dados_sobrevivem_ao_encerramento(self, experimento):
        """Spec §11: central reinicia, histórico volta do SQLite."""
        repositorio = Repositorio(experimento.caminho_banco)
        try:
            leituras = repositorio.consultar("lata01", limite=10_000)
            assert len(leituras) == DURACAO_S - 2
            assert repositorio.carregar_alvo("lata01").rotulo == "cerveja"
        finally:
            repositorio.fechar()

    def test_faixa_volta_no_proximo_arranque(self, experimento):
        """A central reaberta já sabe o que a pessoa quer, sem reconfiguração."""
        central = Central(
            id_no="lata01",
            porta=0,
            caminho_banco=experimento.caminho_banco,
            simulado=True,
        )
        try:
            assert central.monitor.faixa.rotulo == "cerveja"
        finally:
            central.parar()
