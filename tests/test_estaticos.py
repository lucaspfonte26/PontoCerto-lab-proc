"""Testes dos arquivos da PWA.

A central e o ponto de acesso da rede e não tem internet: nenhum CDN é
alcançável. Uma referência externa deixaria a tela em branco exatamente na hora
da demonstração — e é um erro que passa despercebido em qualquer teste feito numa
máquina conectada. Por isso ele vira verificação automática.
"""

import json
import re

import pytest

from web.servidor import DIRETORIO_ESTATICO

ARQUIVOS = ["index.html", "app.js", "style.css", "manifest.json", "sw.js"]


def conteudo(nome: str) -> str:
    return (DIRETORIO_ESTATICO / nome).read_text(encoding="utf-8")


class TestPresenca:
    @pytest.mark.parametrize("nome", ARQUIVOS)
    def test_arquivo_existe(self, nome):
        arquivo = DIRETORIO_ESTATICO / nome
        assert arquivo.is_file(), f"{nome} não existe"
        assert arquivo.stat().st_size > 0


class TestSemRecursoExterno:
    @pytest.mark.parametrize("nome", ARQUIVOS)
    def test_sem_url_absoluta(self, nome):
        """Nenhum `http(s)://` em lugar nenhum — spec D13."""
        texto = conteudo(nome)
        achados = re.findall(r"https?://[^\s\"'<>)]+", texto)
        assert achados == [], f"{nome} referencia recurso externo: {achados}"

    @pytest.mark.parametrize("nome", ["index.html", "style.css"])
    def test_sem_import_de_fonte(self, nome):
        texto = conteudo(nome)
        assert "@import" not in texto
        assert "fonts.googleapis" not in texto


class TestIndex:
    def test_referencia_os_proprios_arquivos(self):
        html = conteudo("index.html")
        for esperado in ("app.js", "style.css", "manifest.json"):
            assert esperado in html

    def test_tem_viewport_para_celular(self):
        assert 'name="viewport"' in conteudo("index.html")

    def test_tem_o_canvas_do_grafico(self):
        """Gráfico desenhado à mão, sem biblioteca — spec D13."""
        assert "<canvas" in conteudo("index.html")
        assert 'id="grafico"' in conteudo("index.html")


class TestManifesto:
    def test_e_json_valido(self):
        dados = json.loads(conteudo("manifest.json"))
        for campo in ("name", "start_url", "display"):
            assert campo in dados

    def test_start_url_e_relativa(self):
        """Caminho absoluto quebraria se a central mudasse de porta ou de IP."""
        assert not json.loads(conteudo("manifest.json"))["start_url"].startswith("/")


class TestServiceWorker:
    def test_nao_guarda_telemetria_em_cache(self):
        """Servir estado de cache mostraria temperatura velha como se fosse atual."""
        assert "/api/" in conteudo("sw.js")

    def test_guarda_a_casca(self):
        texto = conteudo("sw.js")
        for esperado in ("index.html", "style.css", "app.js"):
            assert esperado in texto


class TestApp:
    def test_consome_as_rotas_do_contrato(self):
        texto = conteudo("app.js")
        for rota in ("api/estado", "api/historico/", "api/alvo", "api/perfis"):
            assert rota in texto

    def test_usa_caminho_relativo_nas_rotas(self):
        """`fetch('/api/...')` com barra inicial some se a PWA for servida em subcaminho."""
        assert "fetch('/api" not in conteudo("app.js")
