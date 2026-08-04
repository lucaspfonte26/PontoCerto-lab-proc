"""Testes do repositório — spec §12, item 9."""

import pytest

from infra.repositorio import Repositorio
from nucleo.modelo import FaixaAlvo, Leitura


@pytest.fixture
def repo():
    r = Repositorio(":memory:")
    yield r
    r.fechar()


def leituras(quantidade, seq_inicial=1, instante_inicial=1000.0):
    return [
        Leitura("lata01", seq_inicial + i, 10.0 - i * 0.1, instante_inicial + i)
        for i in range(quantidade)
    ]


class TestLeituras:
    def test_grava_e_consulta(self, repo):
        assert repo.gravar(leituras(3)) == 3
        assert len(repo.consultar("lata01")) == 3

    def test_lote_vazio(self, repo):
        assert repo.gravar([]) == 0

    def test_ordem_cronologica_crescente(self, repo):
        repo.gravar(leituras(5))
        instantes = [l.instante_s for l in repo.consultar("lata01")]
        assert instantes == sorted(instantes)

    def test_preserva_os_valores(self, repo):
        repo.gravar([Leitura("lata01", 42, 7.42, 1234.5)])
        recuperada = repo.consultar("lata01")[0]
        assert recuperada.id_no == "lata01"
        assert recuperada.seq == 42
        assert recuperada.temperatura_c == pytest.approx(7.42)
        assert recuperada.instante_s == pytest.approx(1234.5)

    def test_janela_filtra(self, repo):
        repo.gravar(leituras(10))
        recentes = repo.consultar("lata01", desde_s=1005.0)
        assert len(recentes) == 5
        assert all(l.instante_s >= 1005.0 for l in recentes)

    def test_limite_devolve_as_mais_recentes(self, repo):
        """O gráfico quer o fim da curva, não o começo."""
        repo.gravar(leituras(100))
        recortadas = repo.consultar("lata01", limite=10)
        assert len(recortadas) == 10
        assert recortadas[-1].instante_s == pytest.approx(1099.0)
        assert recortadas[0].instante_s == pytest.approx(1090.0)

    def test_isola_por_no(self, repo):
        repo.gravar([Leitura("lata01", 1, 7.0, 1000.0)])
        repo.gravar([Leitura("lata02", 1, 9.0, 1000.0)])
        assert len(repo.consultar("lata01")) == 1
        assert repo.consultar("lata02")[0].temperatura_c == pytest.approx(9.0)

    def test_no_desconhecido_devolve_vazio(self, repo):
        assert repo.consultar("nao-existe") == []


class TestAlvo:
    def test_sem_gravacao_previa(self, repo):
        assert repo.carregar_alvo("lata01") is None

    def test_ida_e_volta(self, repo):
        repo.salvar_alvo("lata01", FaixaAlvo(2.0, 5.0, "cerveja"))
        recuperada = repo.carregar_alvo("lata01")
        assert recuperada == FaixaAlvo(2.0, 5.0, "cerveja")

    def test_sobrescreve(self, repo):
        repo.salvar_alvo("lata01", FaixaAlvo(2.0, 5.0, "cerveja"))
        repo.salvar_alvo("lata01", FaixaAlvo(8.0, 12.0, "vinho_branco"))
        assert repo.carregar_alvo("lata01").rotulo == "vinho_branco"


class TestPersistencia:
    def test_sobrevive_ao_reinicio_da_central(self, tmp_path):
        """Spec §11: central reinicia, histórico volta do SQLite."""
        caminho = str(tmp_path / "pontocerto.db")

        primeira = Repositorio(caminho)
        primeira.gravar(leituras(50))
        primeira.salvar_alvo("lata01", FaixaAlvo(0.0, 3.0, "chopp"))
        primeira.fechar()

        segunda = Repositorio(caminho)
        try:
            assert len(segunda.consultar("lata01")) == 50
            assert segunda.carregar_alvo("lata01").rotulo == "chopp"
        finally:
            segunda.fechar()

    def test_abrir_duas_vezes_nao_duplica_esquema(self, tmp_path):
        caminho = str(tmp_path / "pontocerto.db")
        for _ in range(3):
            r = Repositorio(caminho)
            r.gravar([Leitura("lata01", 1, 7.0, 1000.0)])
            r.fechar()
        r = Repositorio(caminho)
        try:
            assert len(r.consultar("lata01")) == 3
        finally:
            r.fechar()
