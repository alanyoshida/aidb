"""Seções da barra lateral do sistema e resolução de `?tab=`
(change sidebar-lateral-do-sistema, tasks 1.1, 1.2 e 3.1)."""

from appaiforge.ui import sidebar, system_detail as sd


def _sections(kind: str):
    args = (None, None, None, None)
    return sd._agent_sections(*args, None) if kind == "agent" else sd._deploy_only_sections(*args)


def test_sistema_com_agente_tem_as_8_secoes_na_ordem():
    ids = [s[0] for s in _sections("agent")]
    assert ids == ["chat", "editor", "conn", "net", "ckpt", "repo", "cfg", "audit"]


def test_sistema_so_implantacao_tem_apenas_as_suas_secoes():
    ids = [s[0] for s in _sections("deploy_only")]
    assert ids == ["deploy", "editor", "conn", "net", "cfg", "audit"]
    assert "chat" not in ids and "ckpt" not in ids


def test_cada_secao_tem_rotulo_icone_e_construtor():
    for kind in ("agent", "deploy_only"):
        for sid, label, icon, _testid, build in _sections(kind):
            assert sid and label and icon and callable(build)


def test_data_testids_das_abas_antigas_sao_preservados():
    testids = {s[0]: s[3] for s in _sections("agent")}
    assert testids["editor"] == "tab-editor"
    assert testids["net"] == "tab-domains"
    assert testids["repo"] == "tab-repository"
    assert {s[0]: s[3] for s in _sections("deploy_only")}["deploy"] == "tab-deploy"


def test_tab_valido_abre_a_secao_pedida():
    ids = [s[0] for s in _sections("agent")]
    assert sidebar.resolve_section("audit", ids) == "audit"


def test_tab_invalido_ausente_ou_sem_permissao_cai_na_inicial():
    agent = [s[0] for s in _sections("agent")]
    deploy = [s[0] for s in _sections("deploy_only")]
    assert sidebar.resolve_section("naoexiste", agent) == "chat"
    assert sidebar.resolve_section(None, agent) == "chat"
    assert sidebar.resolve_section("chat", deploy) == "deploy"  # seção que o tipo de sistema não tem
