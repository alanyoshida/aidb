"""Pedidos do dono ao administrador e a situação da publicação que os oferece (change
permissoes-e-conversa-em-foco, D6 e D7; spec admin-requests)."""

import pytest

from appaiforge import auth, git_sync
from appaiforge.models import SystemStatus, UserType
from appaiforge.publication import choose_state, new_versions, publication
from appaiforge.rbac import NotPermitted
from appaiforge.services import admin_requests, audit, git_remote
from appaiforge.services.admin_requests import GIT_CONFLICT, GIT_SETUP
from appaiforge.services.systems import KIND_DEPLOY_ONLY, create_system, set_status


@pytest.fixture()
def ctx(clean_db):
    admin = auth.create_user("adm@ped.local", "pw", UserType.admin.value)
    owner = auth.create_user("dono@ped.local", "pw", UserType.editor.value)
    return admin, owner, create_system(owner, "Financeiro", "financeiro")


def _link(system, admin, **fields) -> None:
    git_remote.configure(system, admin, url="git@h:a/b.git")
    git_remote.confirm_host_key(system, admin, "ssh-ed25519 QUFBQQ==")
    if fields:
        git_sync._update_remote(system.id, enabled=True, **fields)


def _actions(system) -> list[tuple[str, str]]:
    return [(e["action"], e["actor_email"]) for e in audit.list_by_system(system.id)
            if e["action"].startswith("admin_request.")]


def test_pedido_registrado_uma_vez(ctx):
    admin, owner, system = ctx
    first = admin_requests.create(system, owner, GIT_SETUP)
    assert admin_requests.create(system, owner, GIT_SETUP)["id"] == first["id"]
    [listed] = admin_requests.list_open(admin)
    assert listed["system_name"] == "Financeiro" and listed["author_email"] == "dono@ped.local"
    assert listed["reason_label"] == "ligar ao GitLab" and admin_requests.count_open(admin) == 1
    assert publication(system)["state"] == "requested" and publication(system)["requested_at"]


def test_terceiro_nao_pede_e_so_admin_ve(ctx):
    _, owner, system = ctx
    other = auth.create_user("outro@ped.local", "pw", UserType.editor.value)
    with pytest.raises(NotPermitted):
        admin_requests.create(system, other, GIT_SETUP)
    request = admin_requests.create(system, owner, GIT_SETUP)
    for action in (lambda: admin_requests.list_open(owner), lambda: admin_requests.count_open(owner),
                   lambda: admin_requests.dismiss(request["id"], owner)):
        with pytest.raises(NotPermitted):
            action()


def test_ativar_o_vinculo_encerra_o_pedido_de_ligacao(ctx):
    admin, owner, system = ctx
    admin_requests.create(system, owner, GIT_SETUP)
    _link(system, admin)
    assert admin_requests.count_open(admin) == 1, "confirmar o servidor ainda não liga a app com agente"
    git_remote.set_enabled(system, admin, True)
    assert admin_requests.count_open(admin) == 0
    assert _actions(system)[0] == ("admin_request.close", "adm@ped.local")


def test_so_implantacao_encerra_ao_confirmar_a_conexao(ctx):
    admin, owner, _ = ctx
    system = create_system(owner, "Prod", "prod", kind=KIND_DEPLOY_ONLY)
    admin_requests.create(system, owner, GIT_SETUP)
    _link(system, admin)
    assert admin_requests.count_open(admin) == 0


def test_fim_da_divergencia_encerra_o_pedido_de_conflito(ctx):
    admin, owner, system = ctx
    _link(system, admin, state="diverged")
    assert publication(system)["state"] == "blocked" and publication(system)["requested_at"] is None
    admin_requests.create(system, owner, GIT_CONFLICT)
    git_sync._update_remote(system.id, merge_in_progress=True)
    assert publication(system)["requested_at"]
    git_sync._update_remote(system.id, state="synced")
    assert admin_requests.count_open(admin) == 0
    assert _actions(system)[0] == ("admin_request.close", "")


def test_dispensado_sai_do_contador_e_pode_pedir_de_novo(ctx):
    admin, owner, system = ctx
    first = admin_requests.create(system, owner, GIT_SETUP)
    admin_requests.dismiss(first["id"], admin)
    assert admin_requests.count_open(admin) == 0 and publication(system)["state"] == "unavailable"
    assert admin_requests.create(system, owner, GIT_SETUP)["id"] != first["id"]
    assert set(_actions(system)) == {("admin_request.create", "dono@ped.local"),
                                     ("admin_request.dismiss", "adm@ped.local")}


def test_app_arquivada_nao_conta(ctx):
    admin, owner, system = ctx
    admin_requests.create(system, owner, GIT_SETUP)
    set_status(system.id, SystemStatus.archived, "")
    assert admin_requests.count_open(admin) == 0 and admin_requests.list_open(admin) == []


@pytest.mark.parametrize(("remote", "requested", "new", "expected"), [
    (None, False, 0, "unavailable"),
    (None, True, 0, "requested"),
    ({"enabled": False, "state": "synced", "mr_state": None}, False, 3, "unavailable"),
    ({"enabled": True, "state": "diverged", "mr_state": "opened"}, False, 1, "blocked"),
    ({"enabled": True, "state": "error", "mr_state": None}, False, 1, "blocked"),
    ({"enabled": True, "state": "synced", "mr_state": None}, False, 2, "new"),
    ({"enabled": True, "state": "pending", "mr_state": None}, False, 2, "new"),
    ({"enabled": True, "state": "synced", "mr_state": "opened"}, False, 2, "waiting"),
    ({"enabled": True, "state": "synced", "mr_state": "closed"}, False, 0, "closed"),
    ({"enabled": True, "state": "synced", "mr_state": "merged"}, False, 0, "approved"),
    ({"enabled": True, "state": "synced", "mr_state": "merged"}, False, 1, "new"),
    ({"enabled": True, "state": "synced", "mr_state": None}, False, 0, "nothing"),
])
def test_escolha_do_estado(remote, requested, new, expected):
    assert choose_state(remote, requested=requested, new=new) == expected


def test_versoes_novas_com_a_enviada_fora_do_historico():
    versions = [{"git_sha": "c", "created_at": "2026-12-03"}, {"git_sha": "a", "created_at": "2026-12-01"}]
    assert new_versions(versions, "a", "2026-12-02") == 1
    assert new_versions(versions, "excluida", "2026-12-02") == 1
    assert new_versions(versions, None, None) == 2
