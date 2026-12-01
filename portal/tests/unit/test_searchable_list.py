"""Lista de modelos com busca e rolagem (change lista-de-modelos-do-provedor, tasks 1.1 e 1.2)."""

import re

import pytest

from appaiforge.ui import searchable_list as sl
from appaiforge.ui import theme

MODELOS = ["openai/gpt-6.1-terra-pro", "anthropic/claude-opus-5.5", "google/gemini-4-argon", "openai/gpt-6.1-sol:batch"]


def test_busca_exige_todos_os_termos_sem_diferenciar_maiusculas():
    assert sl.filter_items(MODELOS, "") == MODELOS
    assert sl.filter_items(MODELOS, "OPENAI") == [MODELOS[0], MODELOS[3]]
    assert sl.filter_items(MODELOS, "openai sol") == [MODELOS[3]]
    assert sl.filter_items(MODELOS, "openai claude") == []
    assert sl.filter_items(MODELOS, "   ") == MODELOS


def test_html_escapa_os_ids_dos_modelos():
    out = sl.items_html(['<script>alert(1)</script>', 'a"b&c'])
    assert "<script>" not in out and "&lt;script&gt;" in out and "&amp;" in out and "&quot;" in out
    assert out.count('class="af-list-row"') == 2


def test_cada_modelo_vira_uma_linha():
    assert sl.items_html(MODELOS).count("af-list-row") == len(MODELOS)
    assert sl.items_html([]) == ""


def test_altura_fixa_com_rolagem_no_css():
    block = re.search(r"\.af-list \{(.*?)\}", open(theme.__file__, encoding="utf-8").read(), re.S).group(1)
    assert "max-height: 14rem" in block and "overflow-y: auto" in block


def _rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _lum(h):
    lin = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c / 255) for c in _rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


@pytest.mark.parametrize("mode,accent", [(m, a) for m in theme.MODES for a in theme.ACCENTS])
def test_texto_da_lista_passa_em_aa_nas_12_combinacoes(mode, accent):
    t = theme.tokens(mode, accent)
    assert _contrast(t["--ap-text"], t["--ap-surface-2"]) >= 4.5
    assert _contrast(t["--ap-muted"], t["--ap-surface-2"]) >= 4.5
