"""Contraste da barra lateral do sistema nos 12 temas (modo x cor de destaque)
(change sidebar-lateral-do-sistema, task 4.2; spec portal-theming: WCAG AA).

Item inativo: --ap-muted sobre --ap-surface (e sobre o hover, 8% do destaque).
Item ativo: o nome em --ap-text (>= 4.5:1) e o ícone em --ap-accent (>= 3:1, componente gráfico)
sobre o fundo do item ativo (14% do destaque sobre a superfície). O nome no destaque puro
reprovava em 6 dos 12 temas, por isso o CSS usa --ap-text no nome."""

import pytest

from appaiforge.ui import theme


def _rgb(hex_color: str) -> tuple[float, float, float]:
    h = hex_color.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _blend(fg: str, bg: str, alpha: float) -> str:
    f, b = _rgb(fg), _rgb(bg)
    return "#" + "".join(f"{round(fc * alpha + bc * (1 - alpha)):02x}" for fc, bc in zip(f, b))


def _luminance(hex_color: str) -> float:
    lin = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c / 255) for c in _rgb(hex_color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a: str, b: str) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


COMBINACOES = [(m, a) for m in theme.MODES for a in theme.ACCENTS]


def test_sao_12_combinacoes():
    assert len(COMBINACOES) == 12


@pytest.mark.parametrize("mode,accent", COMBINACOES)
def test_item_inativo_e_hover_passam_em_aa(mode, accent):
    t = theme.tokens(mode, accent)
    surface, muted, destaque = t["--ap-surface"], t["--ap-muted"], t["--ap-accent"]
    assert _contrast(muted, surface) >= 4.5, f"{mode}-{accent}: inativo {_contrast(muted, surface):.2f}"
    hover = _blend(destaque, surface, 0.08)
    assert _contrast(muted, hover) >= 4.5, f"{mode}-{accent}: hover {_contrast(muted, hover):.2f}"


@pytest.mark.parametrize("mode,accent", COMBINACOES)
def test_item_ativo_passa_em_aa(mode, accent):
    t = theme.tokens(mode, accent)
    surface, destaque, texto = t["--ap-surface"], t["--ap-accent"], t["--ap-text"]
    ativo = _blend(destaque, surface, 0.14)
    assert _contrast(texto, ativo) >= 4.5, f"{mode}-{accent}: nome ativo {_contrast(texto, ativo):.2f}"
    assert _contrast(destaque, ativo) >= 3.0, f"{mode}-{accent}: ícone ativo {_contrast(destaque, ativo):.2f}"


@pytest.mark.parametrize("mode,accent", COMBINACOES)
def test_cabecalho_de_pagina_passa_em_aa(mode, accent):
    """Subtítulo (--ap-muted) e título (--ap-text) sobre o fundo e a superfície; ícone (--ap-accent) >= 3:1
    (change menu-de-administracao-no-topo, task 2.3)."""
    t = theme.tokens(mode, accent)
    for fundo in (t["--ap-bg"], t["--ap-surface"]):
        assert _contrast(t["--ap-muted"], fundo) >= 4.5, f"{mode}-{accent}: subtítulo"
        assert _contrast(t["--ap-text"], fundo) >= 4.5, f"{mode}-{accent}: título"
        assert _contrast(t["--ap-accent"], fundo) >= 3.0, f"{mode}-{accent}: ícone"
