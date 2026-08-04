"""Verificação da regra estrutural da spec §7.

`nucleo/` é código puro: recebe dados, devolve dados. Não conhece GPIO, rede nem
banco. Essa é a propriedade que faz toda a suíte rodar sem Raspberry ligado — e,
sem um teste, ela é só uma boa intenção que o primeiro `import` apressado
apaga. Aqui ela vira falha vermelha.
"""

import ast
from pathlib import Path

import pytest

RAIZ_CENTRAL = Path(__file__).resolve().parents[1] / "src" / "raspberry"
DIRETORIO_NUCLEO = RAIZ_CENTRAL / "nucleo"

PROIBIDOS_NO_NUCLEO = {
    "gpiozero",
    "smbus",
    "smbus2",
    "RPi",
    "sqlite3",
    "socket",
    "socketserver",
    "http",
    "urllib",
    "requests",
    "flask",
    "numpy",
    "scipy",
    "pandas",
}

# Dependências externas: a central roda com a biblioteca padrão. Estas só podem
# aparecer nos drivers, e mesmo lá dentro de `try`, para o sistema subir sem elas.
EXTERNOS = {"gpiozero", "smbus", "smbus2", "RPi", "flask", "numpy", "scipy", "pandas"}

ARQUIVOS_NUCLEO = sorted(DIRETORIO_NUCLEO.glob("*.py"))
ARQUIVOS_CENTRAL = sorted(
    caminho
    for caminho in RAIZ_CENTRAL.rglob("*.py")
    if "libs_freenove" not in caminho.parts
)


def modulos_importados(caminho: Path):
    """Nomes de topo de todos os módulos importados por um arquivo."""
    arvore = ast.parse(caminho.read_text(encoding="utf-8"), filename=str(caminho))
    nomes = set()
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            for alias in no.names:
                nomes.add(alias.name.split(".")[0])
        elif isinstance(no, ast.ImportFrom) and no.level == 0 and no.module:
            nomes.add(no.module.split(".")[0])
    return nomes


def test_ha_arquivos_para_verificar():
    """Uma varredura que não acha nada passaria sem verificar coisa alguma."""
    assert len(ARQUIVOS_NUCLEO) >= 6
    assert len(ARQUIVOS_CENTRAL) >= 12


@pytest.mark.parametrize("caminho", ARQUIVOS_NUCLEO, ids=lambda p: p.name)
def test_nucleo_e_puro(caminho):
    proibidos = modulos_importados(caminho) & PROIBIDOS_NO_NUCLEO
    assert not proibidos, (
        f"nucleo/{caminho.name} importa {sorted(proibidos)} — o núcleo tem de "
        "rodar sem hardware, rede e banco"
    )


@pytest.mark.parametrize("caminho", ARQUIVOS_CENTRAL, ids=lambda p: p.name)
def test_dependencia_externa_so_nos_drivers(caminho):
    externos = modulos_importados(caminho) & EXTERNOS
    if not externos:
        return
    assert caminho.parent.name == "drivers", (
        f"{caminho.name} importa {sorted(externos)}; dependência de hardware só "
        "em drivers/, e dentro de try, para a central subir sem ela"
    )


@pytest.mark.parametrize(
    "caminho",
    [c for c in ARQUIVOS_CENTRAL if c.parent.name == "drivers"],
    ids=lambda p: p.name,
)
def test_import_de_hardware_e_protegido(caminho):
    """O import tem de estar dentro de função e de `try`.

    No topo do arquivo, um Raspberry sem `smbus` derrubaria a central inteira no
    arranque — inclusive a interface web, que não precisa de hardware nenhum.
    """
    arvore = ast.parse(caminho.read_text(encoding="utf-8"), filename=str(caminho))

    protegidos = set()
    for no in ast.walk(arvore):
        if not isinstance(no, ast.Try):
            continue
        for interno in ast.walk(no):
            if isinstance(interno, (ast.Import, ast.ImportFrom)):
                protegidos.add(interno)

    for no in ast.walk(arvore):
        if not isinstance(no, (ast.Import, ast.ImportFrom)):
            continue
        nomes = set()
        if isinstance(no, ast.Import):
            nomes = {a.name.split(".")[0] for a in no.names}
        elif no.module:
            nomes = {no.module.split(".")[0]}
        if nomes & EXTERNOS or nomes & {"libs_freenove"}:
            assert no in protegidos, (
                f"{caminho.name}: import de {sorted(nomes)} fora de try"
            )
