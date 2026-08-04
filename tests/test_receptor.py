"""Testes do receptor — spec §12, item 3.

O nó não tem relógio. Se o receptor não reconstruir a linha do tempo a partir do
`uptime_ms`, um lote represado por queda de rede colapsa todo no instante da
chegada e a curva de resfriamento vira um degrau — que é exatamente o dado que o
estimador precisa para funcionar.
"""

import pytest

from infra.receptor import AncoraTempo, ErroPayload, interpretar


def payload(leituras, id_no="lata01", rssi=-58, uptime_envio_ms=None):
    corpo = {"id": id_no, "rssi": rssi, "leituras": leituras}
    if uptime_envio_ms is not None:
        corpo["uptime_ms"] = uptime_envio_ms
    return corpo


class TestFormatoDoContrato:
    def test_payload_da_spec(self):
        """O exemplo literal da spec §8 tem de passar."""
        bruto = {
            "id": "lata01",
            "rssi": -58,
            "leituras": [{"seq": 1234, "t": 7.42, "uptime_ms": 998877}],
        }
        pacote = interpretar(bruto, instante_chegada_s=1000.0)
        assert pacote.id_no == "lata01"
        assert pacote.rssi_dbm == -58
        assert len(pacote.leituras) == 1
        leitura = pacote.leituras[0]
        assert leitura.seq == 1234
        assert leitura.temperatura_c == pytest.approx(7.42)
        assert leitura.instante_s == pytest.approx(1000.0)
        assert leitura.id_no == "lata01"

    def test_rssi_ausente_vira_none(self):
        pacote = interpretar(
            {"id": "lata01", "leituras": [{"seq": 1, "t": 5.0, "uptime_ms": 1000}]},
            instante_chegada_s=10.0,
        )
        assert pacote.rssi_dbm is None


class TestReconstrucaoDaLinhaDoTempo:
    def test_lote_atrasado_preserva_o_espacamento(self):
        """Três leituras espaçadas de 1 s chegam juntas e continuam espaçadas."""
        pacote = interpretar(
            payload(
                [
                    {"seq": 1, "t": 10.0, "uptime_ms": 1000},
                    {"seq": 2, "t": 9.5, "uptime_ms": 2000},
                    {"seq": 3, "t": 9.0, "uptime_ms": 3000},
                ]
            ),
            instante_chegada_s=100.0,
        )
        instantes = [leitura.instante_s for leitura in pacote.leituras]
        assert instantes == pytest.approx([98.0, 99.0, 100.0])

    def test_lote_longo_de_meia_hora(self):
        """O caso real: lata no congelador, rede caída, buffer despejado depois."""
        leituras = [
            {"seq": i, "t": 10.0 - i * 0.001, "uptime_ms": 60_000 + i * 1000}
            for i in range(1800)
        ]
        pacote = interpretar(payload(leituras), instante_chegada_s=5000.0)
        assert len(pacote.leituras) == 1800
        assert pacote.leituras[-1].instante_s == pytest.approx(5000.0)
        assert pacote.leituras[0].instante_s == pytest.approx(5000.0 - 1799.0)

    def test_leitura_unica_fica_no_instante_da_chegada(self):
        pacote = interpretar(
            payload([{"seq": 7, "t": 4.0, "uptime_ms": 42_000}]),
            instante_chegada_s=250.0,
        )
        assert pacote.leituras[0].instante_s == pytest.approx(250.0)

    def test_ordena_por_uptime(self):
        pacote = interpretar(
            payload(
                [
                    {"seq": 2, "t": 9.0, "uptime_ms": 2000},
                    {"seq": 1, "t": 10.0, "uptime_ms": 1000},
                ]
            ),
            instante_chegada_s=50.0,
        )
        assert [leitura.seq for leitura in pacote.leituras] == [1, 2]


class TestAncoraCompartilhada:
    """O caso que quebra ancorar cada lote sozinho: buffer drenado em N POSTs.

    O nó guarda meia hora enquanto a lata está no congelador fechado e, quando o
    Wi-Fi volta, despeja tudo em lotes de 60. Só o último lote tem sua leitura
    mais nova "medida agora"; os anteriores são história. Sem âncora
    compartilhada, todos eles seriam empurrados para o presente e a curva do
    período sem rede — o dado que o buffer existe para salvar — se perderia.
    """

    def test_lotes_sucessivos_ficam_em_ordem(self):
        ancora = AncoraTempo()
        instantes = []
        # O nó acumulou 300 s enquanto a lata estava no congelador e agora
        # despeja tudo em cinco lotes de 60, do mais antigo para o mais novo,
        # praticamente ao mesmo tempo. O `uptime_ms` do topo cresce a cada POST
        # porque o relógio do nó não para.
        for lote in range(5):
            pacote = interpretar(
                payload(
                    [
                        {
                            "seq": lote * 60 + i,
                            "t": 10.0,
                            "uptime_ms": (lote * 60 + i) * 1000,
                        }
                        for i in range(60)
                    ],
                    uptime_envio_ms=300_000 + lote * 50,
                ),
                instante_chegada_s=1000.0 + lote * 0.05,
                ancora=ancora,
            )
            instantes.extend(l.instante_s for l in pacote.leituras)

        assert instantes == sorted(instantes)
        assert len(set(instantes)) == len(instantes)
        # Cinco minutos de medição continuam ocupando cinco minutos de linha do
        # tempo, mesmo tendo chegado em 0,2 segundo.
        assert instantes[-1] - instantes[0] == pytest.approx(299.0, abs=0.5)
        # E o começo do buffer fica onde aconteceu: 300 s no passado, não agora.
        assert instantes[0] == pytest.approx(700.0, abs=0.5)

    def test_sem_uptime_no_topo_ainda_funciona(self):
        """Firmware antigo continua sendo aceito, com precisão menor."""
        ancora = AncoraTempo()
        pacote = interpretar(
            payload([{"seq": 1, "t": 7.0, "uptime_ms": 30_000}]),
            instante_chegada_s=500.0,
            ancora=ancora,
        )
        assert pacote.leituras[0].instante_s == pytest.approx(500.0)

    def test_uptime_do_topo_manda_no_posicionamento(self):
        """Meia hora de buffer vai para o passado, e não para o instante atual."""
        ancora = AncoraTempo()
        pacote = interpretar(
            payload(
                [{"seq": 1, "t": 7.0, "uptime_ms": 60_000}],
                uptime_envio_ms=1_860_000,  # o nó já rodou 31 minutos
            ),
            instante_chegada_s=5000.0,
            ancora=ancora,
        )
        assert pacote.leituras[0].instante_s == pytest.approx(5000.0 - 1800.0)

    def test_leitura_nunca_e_situada_no_futuro(self):
        ancora = AncoraTempo()
        for lote in range(3):
            pacote = interpretar(
                payload(
                    [
                        {"seq": lote * 10 + i, "t": 8.0, "uptime_ms": (lote * 10 + i) * 1000}
                        for i in range(10)
                    ]
                ),
                instante_chegada_s=2000.0 + lote,
                ancora=ancora,
            )
            for leitura in pacote.leituras:
                assert leitura.instante_s <= 2000.0 + lote + 1e-9

    def test_reinicio_do_no_reancora(self):
        """`uptime_ms` voltando a zero é o ESP32 reiniciando — spec §11."""
        ancora = AncoraTempo()
        interpretar(
            payload([{"seq": 500, "t": 7.0, "uptime_ms": 500_000}]),
            instante_chegada_s=1000.0,
            ancora=ancora,
        )
        depois = interpretar(
            payload([{"seq": 0, "t": 7.0, "uptime_ms": 1000}]),
            instante_chegada_s=1200.0,
            ancora=ancora,
        )
        # Sem reancorar, o deslocamento antigo (500) colocaria esta leitura em
        # t = 501, quase 12 minutos no passado.
        assert depois.leituras[0].instante_s == pytest.approx(1200.0)

    def test_ancora_separa_os_nos(self):
        """Costura para várias latas: um nó não pode deslocar o outro."""
        ancora = AncoraTempo()
        interpretar(
            payload([{"seq": 1, "t": 7.0, "uptime_ms": 900_000}], id_no="lata01"),
            instante_chegada_s=1000.0,
            ancora=ancora,
        )
        outro = interpretar(
            payload([{"seq": 1, "t": 7.0, "uptime_ms": 2000}], id_no="lata02"),
            instante_chegada_s=1001.0,
            ancora=ancora,
        )
        assert outro.leituras[0].instante_s == pytest.approx(1001.0)

    def test_sem_ancora_cada_lote_e_independente(self):
        """Comportamento preservado para quem chama a função solta."""
        pacote = interpretar(
            payload([{"seq": 1, "t": 7.0, "uptime_ms": 999_000}]),
            instante_chegada_s=42.0,
        )
        assert pacote.leituras[0].instante_s == pytest.approx(42.0)


class TestDefesaEmProfundidade:
    def test_sentinela_de_desconexao_e_descartada(self):
        pacote = interpretar(
            payload(
                [
                    {"seq": 1, "t": 7.0, "uptime_ms": 1000},
                    {"seq": 2, "t": -127.0, "uptime_ms": 2000},
                ]
            ),
            instante_chegada_s=100.0,
        )
        assert len(pacote.leituras) == 1
        assert pacote.descartadas == 1

    def test_sentinela_de_reset_e_descartada(self):
        pacote = interpretar(
            payload([{"seq": 1, "t": 85.0, "uptime_ms": 1000}]),
            instante_chegada_s=100.0,
        )
        assert pacote.leituras == []
        assert pacote.descartadas == 1

    def test_item_malformado_nao_derruba_o_lote(self):
        """Perder uma amostra é aceitável; perder meia hora de buffer não é."""
        pacote = interpretar(
            payload(
                [
                    {"seq": 1, "t": 7.0, "uptime_ms": 1000},
                    {"t": 7.1, "uptime_ms": 2000},
                    {"seq": 3, "t": "quente", "uptime_ms": 3000},
                    {"seq": 4, "t": 7.2, "uptime_ms": 4000},
                ]
            ),
            instante_chegada_s=100.0,
        )
        assert [leitura.seq for leitura in pacote.leituras] == [1, 4]
        assert pacote.descartadas == 2


class TestPayloadInvalido:
    def test_sem_id(self):
        with pytest.raises(ErroPayload):
            interpretar({"leituras": []}, instante_chegada_s=0.0)

    def test_id_vazio(self):
        with pytest.raises(ErroPayload):
            interpretar({"id": "", "leituras": []}, instante_chegada_s=0.0)

    def test_sem_campo_leituras(self):
        with pytest.raises(ErroPayload):
            interpretar({"id": "lata01"}, instante_chegada_s=0.0)

    def test_leituras_nao_e_lista(self):
        with pytest.raises(ErroPayload):
            interpretar({"id": "lata01", "leituras": {}}, instante_chegada_s=0.0)

    def test_payload_nao_e_objeto(self):
        with pytest.raises(ErroPayload):
            interpretar([1, 2, 3], instante_chegada_s=0.0)

    def test_lote_vazio_e_valido(self):
        """Um POST sem leituras é sinal de vida do nó, não erro."""
        pacote = interpretar(payload([]), instante_chegada_s=10.0)
        assert pacote.leituras == []
        assert pacote.descartadas == 0
