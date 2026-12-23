"""Grupos de páginas de administração, na engrenagem e na barra lateral
(changes menu-de-administracao-no-topo e permissoes-e-conversa-em-foco, D8)."""

import asyncio

import pytest

from appaiforge.rbac import NotPermitted
from appaiforge.ui import common, sidebar
from appaiforge.ui.common import ADMIN_GROUP, DATABASES_GROUP, nav_groups


def test_paginas_de_cada_grupo_na_ordem_esperada():
    assert [p.id for p in ADMIN_GROUP.pages] == ["users", "groups", "keys", "secrets", "audit", "guidelines", "brand"]
    assert [p.label for p in ADMIN_GROUP.pages] == [
        "Usuários", "Grupos", "Provedores de LLM", "Segredos externos", "Auditoria de gestão", "Guidelines", "Marca",
    ]
    assert [(p.id, p.label) for p in DATABASES_GROUP.pages] == [
        ("catalog", "Catálogo"), ("degraded", "Conexões degradadas"),
    ]


@pytest.mark.parametrize("is_admin,db_manager,expected", [
    (True, True, ["Administração", "Banco de dados"]),
    (True, False, ["Administração", "Banco de dados"]),
    (False, True, ["Banco de dados"]),   # DB Manager que não é admin
    (False, False, []),                  # sem engrenagem
])
def test_grupos_por_permissao(is_admin, db_manager, expected):
    assert [g.label for g in nav_groups(is_admin, db_manager)] == expected


def test_pagina_desconhecida_abre_a_primeira_do_grupo():
    for group in (ADMIN_GROUP, DATABASES_GROUP):
        ids = [p.id for p in group.pages]
        assert sidebar.resolve_section(ids[-1], ids) == ids[-1]
        assert sidebar.resolve_section("naoexiste", ids) == ids[0]
        assert sidebar.resolve_section(None, ids) == ids[0]


def test_toda_pagina_tem_icone_e_subtitulo():
    for group in (ADMIN_GROUP, DATABASES_GROUP):
        assert all(p.icon and len(p.description) > 20 for p in group.pages)


def test_recusa_do_servico_vira_aviso_na_tela(monkeypatch):
    shown = []
    monkeypatch.setattr(common, "notify", lambda text, kind=None: shown.append((text, kind)))

    @common.checked
    def sync_handler():
        raise NotPermitted("sem permissão")

    @common.checked
    async def async_handler():
        raise NotPermitted("sem permissão")

    sync_handler()
    asyncio.run(async_handler())
    assert shown == [("sem permissão", "negative")] * 2
