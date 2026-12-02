"""Menu de Administração na barra superior e páginas da Administração
(change menu-de-administracao-no-topo, tasks 1.1 e 2.x)."""

import pytest

from appaiforge.ui import sidebar
from appaiforge.ui.common import ADMIN_PAGES, header_nav_entries


def test_paginas_da_administracao_na_ordem_esperada():
    assert [p[0] for p in ADMIN_PAGES] == ["users", "groups", "keys", "secrets", "audit", "guidelines", "brand"]
    assert [p[1] for p in ADMIN_PAGES] == [
        "Usuários", "Grupos", "Provedores de LLM", "Segredos externos", "Auditoria de gestão", "Guidelines", "Marca",
    ]
    assert len({p[0] for p in ADMIN_PAGES}) == len(ADMIN_PAGES)  # ids únicos
    assert all(icon for _, _, icon in ADMIN_PAGES)


@pytest.mark.parametrize("is_admin,db_manager,menu,button", [
    (True, True, True, False),    # admin: tudo dentro do menu, sem o botão solto
    (True, False, True, False),
    (False, True, False, True),   # DB Manager que não é admin: só o botão Bancos de dados
    (False, False, False, False), # usuário comum: nada
])
def test_entradas_da_barra_por_permissao(is_admin, db_manager, menu, button):
    assert header_nav_entries(is_admin, db_manager) == {"admin_menu": menu, "databases_button": button}


def test_abertura_por_tab_na_administracao():
    ids = [p[0] for p in ADMIN_PAGES]
    assert sidebar.resolve_section("brand", ids) == "brand"
    assert sidebar.resolve_section("naoexiste", ids) == "users"
    assert sidebar.resolve_section(None, ids) == "users"


# --- cabeçalho com subtítulo em cada página (task 2.3) ---

def test_toda_pagina_da_administracao_tem_subtitulo():
    from appaiforge.ui.admin import ADMIN_PAGE_DESCRIPTIONS

    assert set(ADMIN_PAGE_DESCRIPTIONS) == {p[0] for p in ADMIN_PAGES}
    assert all(len(d) > 20 for d in ADMIN_PAGE_DESCRIPTIONS.values())


def test_toda_secao_do_sistema_tem_subtitulo():
    from appaiforge.ui import system_detail as sd

    ids = {s[0] for kind in (sd._agent_sections(None, None, None, None, None), sd._deploy_only_sections(None, None, None, None)) for s in kind}
    assert ids <= set(sd.SECTION_DESCRIPTIONS)
    assert all(len(d) > 20 for d in sd.SECTION_DESCRIPTIONS.values())


def test_o_titulo_do_cabecalho_e_o_rotulo_da_barra_lateral():
    """O título vem do rótulo da própria seção: barra lateral e cabeçalho nunca divergem."""
    import inspect

    src = inspect.getsource(sidebar.render_panels)
    assert "render_section_header(label, icon" in src
