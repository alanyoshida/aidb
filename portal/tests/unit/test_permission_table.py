"""Quem pode o quê em cada app, conferido no serviço (change permissoes-e-conversa-em-foco, D1 e D2).

Cada ação é pedida por cada perfil. Quem não pode recebe a recusa de permissão; para quem pode, basta
a ação passar da conferência: o que vier depois (sem remoto, sem driver) não interessa aqui."""

import pytest

from appaiforge import auth, checkpoints, deploy, git_sync, provisioning
from appaiforge.db import session_scope
from appaiforge.models import ChatSession, Checkpoint, DbConnection, ExternalSecret, Session, User, UserType
from appaiforge.rbac import NotPermitted, can_configure_system
from appaiforge.services import connections, directory, external_secrets, git_remote, network_policy, systems
from appaiforge.services.systems import create_system

ADMIN = {"admin"}
MANAGERS = {"admin", "dono"}
CATALOG = {"admin", "dba"}
PROFILES = ("dono", "admin", "grupo", "terceiro", "dba", "sem_ator", "admin_rebaixado", "admin_deslogado")

ACTIONS = {
    # configuração técnica: só admin
    "git_remote.ensure_remote": (ADMIN, lambda c, a: git_remote.ensure_remote(c.system, a)),
    "git_remote.configure": (ADMIN, lambda c, a: git_remote.configure(c.system, a, url="git@h:a/b.git")),
    "git_remote.rotate_key": (ADMIN, lambda c, a: git_remote.rotate_key(c.system, a)),
    "git_remote.set_api_token": (ADMIN, lambda c, a: git_remote.set_api_token(c.system, a, "tok")),
    "git_remote.remove_api_token": (ADMIN, lambda c, a: git_remote.remove_api_token(c.system, a)),
    "git_remote.confirm_host_key": (ADMIN, lambda c, a: git_remote.confirm_host_key(c.system, a, "ssh-ed25519 A")),
    "git_remote.set_enabled": (ADMIN, lambda c, a: git_remote.set_enabled(c.system, a, False)),
    "git_sync.test_access": (ADMIN, lambda c, a: git_sync.test_access(c.system, a)),
    "git_sync.activate": (ADMIN, lambda c, a: git_sync.activate(c.system, a)),
    "git_sync.push_now": (ADMIN, lambda c, a: git_sync.push_now(c.system, a)),
    "git_sync.sync_now": (ADMIN, lambda c, a: git_sync.sync_now(c.system, a)),
    "git_sync.resolve_in_workspace": (ADMIN, lambda c, a: git_sync.resolve_in_workspace(c.system, a)),
    "git_sync.cancel_resolution": (ADMIN, lambda c, a: git_sync.cancel_resolution(c.system, a)),
    "git_sync.adopt_remote": (ADMIN, lambda c, a: git_sync.adopt_remote(c.system, a)),
    "git_sync.check_api_token": (ADMIN, lambda c, a: git_sync.check_api_token(c.system, a)),
    "network.add_domain": (ADMIN, lambda c, a: network_policy.add_allowed_domain(c.system.id, "a.com", a)),
    "network.remove_domain": (ADMIN, lambda c, a: network_policy.remove_allowed_domain(c.system.id, "x", a)),
    "network.internet": (ADMIN, lambda c, a: network_policy.set_internet_enabled(c.system.id, True, a)),
    "network.restricted": (ADMIN, lambda c, a: network_policy.set_restricted_network(c.system.id, False, a)),
    "systems.set_provider": (ADMIN, lambda c, a: systems.set_provider(c.system.id, "glm", "glm-4.6", a)),
    "systems.revoke_inference": (ADMIN, lambda c, a: systems.revoke_inference_access(c.system.id, a)),
    "systems.revoke_session": (ADMIN, lambda c, a: systems.revoke_session_inference(c.chat_id, a)),
    "checkpoints.delete": (ADMIN, lambda c, a: checkpoints.delete_checkpoint(c.system, c.checkpoint_id, a)),
    "deploy.update_settings": (ADMIN, lambda c, a: deploy.update_settings(
        c.system, a, tag_pattern="v*", mode="manual", detection="polling")),
    "deploy.rotate_webhook_secret": (ADMIN, lambda c, a: deploy.rotate_webhook_secret(c.system, a)),
    "provisioning.archive": (ADMIN, lambda c, a: provisioning.archive_system(c.system, a)),
    "provisioning.delete": (ADMIN, lambda c, a: provisioning.delete_system(c.system, a)),
    # dia a dia da app: dono ou admin
    "systems.rename": (MANAGERS, lambda c, a: systems.rename_system(c.system, "Novo nome", a)),
    "systems.remove_cover": (MANAGERS, lambda c, a: systems.remove_system_cover(c.system, a)),
    "systems.set_cover": (MANAGERS, lambda c, a: systems.set_system_cover(c.system, b"x", a)),
    "checkpoints.record": (MANAGERS, lambda c, a: checkpoints.record_checkpoint(c.system, None, "m", a)),
    "checkpoints.rollback": (MANAGERS, lambda c, a: checkpoints.rollback(c.system, "abc", a)),
    "git_sync.request_promotion": (MANAGERS, lambda c, a: git_sync.request_promotion(c.system, a)),
    "git_sync.save_unsaved": (MANAGERS, lambda c, a: git_sync.save_unsaved(c.system, a)),
    "git_sync.discard_unsaved": (MANAGERS, lambda c, a: git_sync.discard_unsaved(c.system, a)),
    "deploy.deploy_by_user": (MANAGERS, lambda c, a: deploy.deploy_by_user(c.system, a, "v1")),
    "connections.activate": (MANAGERS, lambda c, a: connections.activate(c.system, "x", a)),
    "connections.deactivate": (MANAGERS, lambda c, a: connections.deactivate(c.system, "x", a)),
    "connections.dismiss_notice": (MANAGERS, lambda c, a: connections.dismiss_notice(c.system, "x", a)),
    "external.activate": (MANAGERS, lambda c, a: external_secrets.activate(c.system, "x", a)),
    "external.deactivate": (MANAGERS, lambda c, a: external_secrets.deactivate(c.system, "x", a)),
    "external.dismiss_notice": (MANAGERS, lambda c, a: external_secrets.dismiss_notice(c.system, "x", a)),
    # o que a app recebe do catálogo
    "connections.grant": (CATALOG, lambda c, a: connections.grant_connection(c.conn_id, c.system.id, "b", actor=a)),
    "connections.set_alias": (CATALOG, lambda c, a: connections.set_alias("x", "b", a)),
    "connections.set_mode": (CATALOG, lambda c, a: connections.set_mode("x", "read_only", a)),
    "connections.revoke": (CATALOG, lambda c, a: connections.revoke_grant("x", a)),
    "external.grant": (ADMIN, lambda c, a: external_secrets.grant_secret(c.secret_id, c.system.id, 5, "b", a)),
    "external.set_alias": (ADMIN, lambda c, a: external_secrets.set_alias("x", "b", a)),
    "external.set_limit": (ADMIN, lambda c, a: external_secrets.set_limit("x", 5, a)),
    "external.revoke": (ADMIN, lambda c, a: external_secrets.revoke_grant("x", a)),
}


class _Ctx:
    pass


@pytest.fixture()
def ctx(clean_db, monkeypatch, tmp_path):
    from appaiforge.config import get_settings

    monkeypatch.setenv("APPAIFORGE_WORKSPACES_DIR", str(tmp_path / "ws"))
    monkeypatch.setenv("APPAIFORGE_CONFIGS_DIR", str(tmp_path / "cfg"))
    get_settings.cache_clear()
    monkeypatch.setattr(provisioning, "stop_and_remove", lambda *a, **k: None)
    monkeypatch.setattr(provisioning, "unpublish_app", lambda *a, **k: None)
    monkeypatch.setattr(systems, "_reprovision_async", lambda *a: None)
    monkeypatch.setattr(network_policy, "_refresh_sidecar_async", lambda *a: None)
    monkeypatch.setattr(external_secrets, "refresh_gateways", lambda ids: None)

    def _sem_git(*a, **k):
        raise RuntimeError("sem git neste teste")

    monkeypatch.setattr("appaiforge.git_backend.get_backend", _sem_git)
    monkeypatch.setattr("appaiforge.drivers.get_driver", _sem_git)

    c = _Ctx()
    owner = auth.create_user("dono@perm.local", "pw", UserType.editor.value)
    c.system = create_system(owner, "Perm", "perm")
    c.actors = {"dono": owner, "sem_ator": None}
    for name, kind in (("admin", UserType.admin), ("grupo", UserType.editor), ("terceiro", UserType.editor),
                       ("dba", UserType.app_user), ("admin_rebaixado", UserType.admin),
                       ("admin_deslogado", UserType.admin)):
        c.actors[name] = auth.create_user(f"{name}@perm.local", "pw", kind.value)
    directory.create_group("time", actor=c.actors["admin"])
    directory.add_member("time", "grupo@perm.local", actor=c.actors["admin"])
    directory.link_group_to_system("time", "perm", actor=c.actors["admin"])
    c.actors["admin_deslogado"] = auth.resolve_principal(auth.create_session(c.actors["admin_deslogado"].id))
    with session_scope() as s:
        s.get(User, c.actors["dba"].id).db_manager = True
        s.get(User, c.actors["admin_rebaixado"].id).type = UserType.editor
        s.delete(s.get(Session, c.actors["admin_deslogado"].session_id))
        chat = ChatSession(system_id=c.system.id, user_id=owner.id)
        cp = Checkpoint(system_id=c.system.id, git_sha="abc", message="m", author_id=owner.id, author_email="x")
        conn = DbConnection(name="v", kind="postgres", host="db", port=5432, database="v", username="u",
                            password_encrypted="x")
        secret = ExternalSecret(name="s", base_url="https://a.com", header_name="X", value_encrypted="x")
        s.add_all([chat, cp, conn, secret])
        s.flush()
        c.chat_id, c.checkpoint_id, c.conn_id, c.secret_id = chat.id, cp.id, conn.id, secret.id
    yield c
    get_settings.cache_clear()


def _denied(action, ctx, actor) -> bool:
    try:
        action(ctx, actor)
    except (NotPermitted, PermissionError):
        return True
    except deploy.DeployError as e:
        return "permissão" in str(e)
    except Exception:
        return False
    return False


@pytest.mark.parametrize("name", list(ACTIONS))
def test_so_quem_pode_passa_da_conferencia(ctx, name):
    allowed, action = ACTIONS[name]
    refused = [p for p in PROFILES if p not in allowed]
    assert [p for p in refused if not _denied(action, ctx, ctx.actors[p])] == []
    for profile in sorted(allowed):
        assert not _denied(action, ctx, ctx.actors[profile]), profile


def test_dono_db_manager_nao_configura_a_propria_app(ctx):
    owner = ctx.actors["dono"]
    directory.set_db_manager(owner.email, True, ctx.actors["admin"])
    with session_scope() as s:
        fresh = s.get(User, owner.id)
        assert not can_configure_system(fresh, ctx.system)
    with pytest.raises(NotPermitted):
        network_policy.set_internet_enabled(ctx.system.id, False, owner)
    assert connections.grant_connection(ctx.conn_id, ctx.system.id, "vendas", actor=owner)["alias"] == "vendas"


def test_provedor_na_criacao_e_so_do_admin(ctx):
    with pytest.raises(NotPermitted):
        create_system(ctx.actors["terceiro"], "Outra", "outra", provider="openrouter")
    assert create_system(ctx.actors["admin"], "Outra", "outra", provider="openrouter").provider == "openrouter"
