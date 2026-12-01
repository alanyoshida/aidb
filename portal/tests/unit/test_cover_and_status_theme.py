"""Capa padrão na cor do tema e indicador de estado do sistema
(change status-e-capa-na-cor-do-tema, tasks 1.1 e 2.1)."""

import re

import pytest

from appaiforge.ui import status, theme


def _rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _blend(fg: str, bg: str, alpha: float) -> str:
    f, b = _rgb(fg), _rgb(bg)
    return "#" + "".join(f"{round(fc * alpha + bc * (1 - alpha)):02x}" for fc, bc in zip(f, b))


def _lum(h: str) -> float:
    lin = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c / 255) for c in _rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a: str, b: str) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


COMBOS = [(m, a) for m in theme.MODES for a in theme.ACCENTS]


def _css() -> str:
    return open(theme.__file__, encoding="utf-8").read()


def test_a_capa_padrao_usa_so_tokens_do_tema_e_nao_o_gradiente_aurora():
    block = re.search(r"\.af-cover-default \{(.*?)\}", _css(), re.S).group(1)
    assert "var(--ap-accent)" in block and "var(--ap-surface)" in block and "var(--ap-text)" in block
    assert not re.search(r"#[0-9a-fA-F]{6}", block), "a capa padrão não pode fixar cores"
    assert "aurora" not in _css().lower()


def test_pontos_do_gradiente_sao_30_e_12_por_cento_do_destaque():
    block = re.search(r"\.af-cover-default \{(.*?)\}", _css(), re.S).group(1)
    assert re.findall(r"var\(--ap-accent\) (\d+)%", block) == ["30", "12"]


@pytest.mark.parametrize("mode,accent", COMBOS)
def test_nome_sobre_a_capa_padrao_passa_em_aa_nas_12_combinacoes(mode, accent):
    t = theme.tokens(mode, accent)
    for pct in (0.30, 0.12):
        fundo = _blend(t["--ap-accent"], t["--ap-surface"], pct)
        assert _contrast(t["--ap-text"], fundo) >= 4.5, f"{mode}-{accent} ({pct:.0%}): {_contrast(t['--ap-text'], fundo):.2f}"


@pytest.mark.parametrize("mode,accent", COMBOS)
def test_capa_nao_tem_contraste_forte_com_a_pagina(mode, accent):
    """Fundo da capa próximo da superfície do card (a ideia é não destoar do tema)."""
    t = theme.tokens(mode, accent)
    fundo = _blend(t["--ap-accent"], t["--ap-surface"], 0.30)
    assert _contrast(fundo, t["--ap-surface"]) <= 2.2, f"{mode}-{accent}: {_contrast(fundo, t['--ap-surface']):.2f}"


# --- indicador de estado (círculo colorido + palavra ao lado, padrão do portal) ---

def test_rotulos_e_tons_do_estado_do_sistema():
    assert status.status_label("active") == "ativo"
    assert status.status_label("archived") == "arquivado"
    assert status.status_label("provisioning") == "provisionando"
    assert status.status_label("error") == "erro"
    assert status.status_label("outro") == "outro"
    assert status.SYSTEM_STATUS_TONE == {"active": "ok", "provisioning": "warn", "error": "danger", "archived": "archived"}


def test_classes_por_tom_e_tom_desconhecido_fica_neutro():
    assert status.dot_classes("ok") == "af-status af-status--ok"
    assert status.dot_classes("danger") == "af-status af-status--danger"
    assert status.dot_classes("qualquer") == "af-status af-status--neutral"


def test_cores_quasar_das_etiquetas_antigas_viram_tons():
    assert status.tone_for_color("positive") == "ok"
    assert status.tone_for_color("warning") == "warn"
    assert status.tone_for_color("negative") == "danger"
    assert status.tone_for_color("grey") == "neutral"
    assert status.tone_for_color("neutral") == "neutral"


def test_cada_tom_tem_cor_no_css_e_arquivado_tem_icone():
    css = _css()
    for tone in status.TONES:
        assert f".af-status--{tone}::before" in css or tone == "neutral"  # neutro é o círculo padrão
    archived = re.search(r"\.af-status--archived::before \{(.*?)\n\}", css, re.S).group(1)
    assert "mask" in archived and "var(--ap-archived)" in archived


def test_estado_nao_usa_mais_etiquetas_coloridas_do_quasar():
    """Os estados do portal (sistema, conexão, implantação, repositório, chave) usam o indicador."""
    import pathlib

    ui_dir = pathlib.Path(theme.__file__).parent
    for name, forbidden in (
        ("databases.py", 'color={color}'),
        ("deploy_tab.py", 'color="positive"'),
        ("systems.py", "color=positive"),
    ):
        assert forbidden not in (ui_dir / name).read_text(encoding="utf-8"), f"{name}: {forbidden}"


@pytest.mark.parametrize("mode,accent", COMBOS)
def test_indicadores_tem_contraste_de_grafico_sobre_a_superficie_e_o_fundo(mode, accent):
    t = theme.tokens(mode, accent)
    assert "--ap-archived" in t
    for token in ("--ap-success", "--ap-warning", "--ap-danger", "--ap-archived"):
        for fundo in (t["--ap-surface"], t["--ap-bg"]):
            assert _contrast(t[token], fundo) >= 3.0, f"{mode}-{accent}: {token} sobre {fundo}"
