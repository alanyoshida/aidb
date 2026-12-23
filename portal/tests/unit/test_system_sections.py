"""Ajustes técnicos da tela da app e resolução de `?tab=`
(change permissoes-e-conversa-em-foco, task 6.5; spec system-navigation)."""

from types import SimpleNamespace

import pytest

from appaiforge.models import UserType
from appaiforge.ui import system_detail as sd


def _system(kind: str):
    return SimpleNamespace(id="s1", slug="loja", owner_id="dono", kind=kind)


ADMIN = SimpleNamespace(id="adm", type=UserType.admin)
OWNER = SimpleNamespace(id="dono", type=UserType.editor)


def _ids(user, kind="agent"):
    return [s.id for s in sd.technical_sections(_system(kind), user)]


def test_admin_tem_as_seis_secoes_na_ordem():
    assert [s.label for s in sd.technical_sections(_system("agent"), ADMIN)] == [
        "Git e branches", "Modelo de LLM", "Rede e domínios", "Código", "Auditoria", "Arquivar e excluir",
    ]
    assert _ids(ADMIN) == ["repo", "model", "net", "editor", "audit", "lifecycle"]


def test_app_so_implantacao_nao_tem_modelo_e_o_git_inclui_a_implantacao_automatica():
    sections = sd.technical_sections(_system("deploy_only"), ADMIN)
    assert [s.id for s in sections] == ["repo", "net", "editor", "audit", "lifecycle"]
    assert sections[0].label == "Repositório e implantação automática"


@pytest.mark.parametrize("kind", ["agent", "deploy_only"])
def test_dono_que_nao_e_admin_nao_tem_secao_nenhuma(kind):
    assert _ids(OWNER, kind) == []


@pytest.mark.parametrize("kind", ["agent", "deploy_only"])
def test_cada_secao_tem_icone_subtitulo_e_construtor(kind):
    for section in sd.technical_sections(_system(kind), ADMIN):
        assert section.icon and len(section.description) > 20 and callable(section.build)


def test_link_abre_a_secao_para_o_admin():
    sections = sd.technical_sections(_system("agent"), ADMIN)
    assert sd.open_section("repo", sections).id == "repo"
    assert sd.open_section("audit", sections).id == "audit"


@pytest.mark.parametrize("requested", ["repo", "audit", "chat", "conn", "ckpt", "cfg", "naoexiste", None])
def test_link_antigo_do_dono_abre_a_conversa(requested):
    assert sd.open_section(requested, sd.technical_sections(_system("agent"), OWNER)) is None


@pytest.mark.parametrize("requested", ["chat", "conn", "ckpt", "cfg", "deploy", "naoexiste", None])
def test_id_que_deixou_de_existir_abre_a_conversa_tambem_para_o_admin(requested):
    assert sd.open_section(requested, sd.technical_sections(_system("agent"), ADMIN)) is None
