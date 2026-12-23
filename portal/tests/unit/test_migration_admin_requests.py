"""Migração da change permissoes-e-conversa-em-foco (tasks 1.1 e 1.2): roda o Alembic de verdade."""

import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from test_migration_db_catalog import alembic_cfg  # noqa: F401

from appaiforge.db import get_engine

BEFORE = "e3f4a5b6c7d8"
AFTER = "f4a5b6c7d8e9"


def _run(sql: str, **params) -> None:
    with get_engine().begin() as cx:
        cx.execute(text(sql), params)


def _seed(cfg) -> None:
    command.upgrade(cfg, BEFORE)
    _run("INSERT INTO users (id, email, type, active, theme, created_at, break_glass, db_manager) "
         "VALUES ('u1', 'ed@m.local', 'editor', true, 'light-indigo', now(), false, false)")
    for sid in ("s1", "s2"):
        _run("INSERT INTO systems (id, slug, name, owner_id, provider, model, status, status_message, "
             "execution_mode, identity_secret, kind, agent_profile, inference_token_version, "
             "internet_enabled, restricted_network, created_at, updated_at) VALUES "
             "(:id, :id, :id, 'u1', 'glm', 'glm-4.6', 'active', '', 'reduced', 'x', "
             "'agent', 'opencode', 0, true, false, now(), now())", id=sid)
    for i, (cid, name) in enumerate((("c1", "Estoque legado"), ("c2", "estoque_legado"), ("c3", "Vendas"),
                                     ("c4", "Vendas antigas"), ("c5", "Ativa"), ("c6", "日本"))):
        _run("INSERT INTO db_connections (id, name, kind, host, port, database, username, password_encrypted, "
             "status, created_at) VALUES (:id, :name, 'postgres', 'db', 5432, 'app', 'u', 'x', 'unknown', now())",
             id=cid, name=name)
    rows = [
        ("g1", "c1", "s1", "read_write", False, None, "read_write"),
        ("g2", "c2", "s1", "schema_admin", False, None, "read_write"),
        ("g3", "c3", "s1", "read_write", False, "vendas", "read_only"),
        ("g4", "c4", "s1", "read_write", False, "vendas", "read_write"),
        ("g5", "c5", "s1", "schema_admin", True, "Principal", "read_only"),
        ("g6", "c1", "s2", "read_write", False, None, "read_write"),
        ("g7", "c6", "s2", "read_write", False, None, "read_write"),
    ]
    for i, (gid, cid, sid, ceiling, active, alias, mode) in enumerate(rows):
        _run("INSERT INTO db_connection_grants (id, connection_id, system_id, max_mode, active, alias, alias_key, "
             "mode, created_at) VALUES (:id, :cid, :sid, :ceiling, :active, cast(:alias AS varchar), upper(cast(:alias AS varchar)), :mode, "
             f"now() + interval '{i} seconds')",
             id=gid, cid=cid, sid=sid, ceiling=ceiling, active=active, alias=alias, mode=mode)
    for eid, name in (("e1", "OpenAI"), ("e2", "open.ai"), ("e3", "Ligada")):
        _run("INSERT INTO external_secrets (id, name, base_url, header_name, value_encrypted, value_updated_at, "
             "created_at, updated_at) VALUES (:id, :name, 'https://x.example', 'X-Api', 'x', now(), now(), now())",
             id=eid, name=name)
    for i, (gid, eid, active, alias) in enumerate((("x1", "e1", False, None), ("x2", "e2", False, None),
                                                   ("x3", "e3", True, "open_ai"))):
        _run("INSERT INTO external_secret_grants (id, secret_id, system_id, max_rpm, active, alias, alias_key, "
             f"created_at) VALUES (:id, :eid, 's1', 60, :active, cast(:alias AS varchar), upper(cast(:alias AS varchar)), now() + interval '{i} seconds')",
             id=gid, eid=eid, active=active, alias=alias)


def _rows(table: str) -> dict:
    with get_engine().connect() as cx:
        return {r.id: r for r in cx.execute(text(f"SELECT * FROM {table}")).all()}


def test_autorizacoes_sem_alias_ganham_um_sem_repetir_a_variavel(alembic_cfg):  # noqa: F811
    _seed(alembic_cfg)
    command.upgrade(alembic_cfg, AFTER)
    g = _rows("db_connection_grants")
    assert (g["g1"].alias, g["g1"].alias_key) == ("estoque-legado", "ESTOQUE_LEGADO")
    assert (g["g2"].alias, g["g2"].alias_key) == ("estoque_legado-2", "ESTOQUE_LEGADO_2")
    assert g["g6"].alias == "estoque-legado"
    assert g["g7"].alias == "banco"
    x = _rows("external_secret_grants")
    assert x["x1"].alias == "openai"
    assert (x["x2"].alias, x["x2"].alias_key) == ("open-ai-2", "OPEN_AI_2")


def test_alias_existente_e_modo_em_vigor_nao_mudam(alembic_cfg):  # noqa: F811
    _seed(alembic_cfg)
    before = _rows("db_connection_grants")
    command.upgrade(alembic_cfg, AFTER)
    after = _rows("db_connection_grants")
    assert after["g3"].alias == after["g4"].alias == "vendas"
    assert after["g5"].active and after["g5"].alias == "Principal"
    assert _rows("external_secret_grants")["x3"].alias == "open_ai"
    for gid, row in after.items():
        assert row.mode == before[gid].mode and row.active == before[gid].active
        assert row.max_mode == row.mode


def test_um_pedido_aberto_por_app_e_motivo(alembic_cfg):  # noqa: F811
    _seed(alembic_cfg)
    command.upgrade(alembic_cfg, AFTER)
    insert = "INSERT INTO admin_requests (id, system_id, reason, created_at) VALUES (:id, 's1', :reason, now())"
    _run(insert, id="r1", reason="git_setup")
    _run(insert, id="r2", reason="git_conflict")
    with pytest.raises(IntegrityError):
        _run(insert, id="r3", reason="git_setup")
    _run("UPDATE admin_requests SET closed_at = now() WHERE id = 'r1'")
    _run(insert, id="r3", reason="git_setup")


def test_subir_descer_e_subir_de_novo(alembic_cfg):  # noqa: F811
    _seed(alembic_cfg)
    command.upgrade(alembic_cfg, AFTER)
    command.downgrade(alembic_cfg, BEFORE)
    insp = inspect(get_engine())
    assert "admin_requests" not in insp.get_table_names()
    assert not [c["name"] for c in insp.get_columns("system_git_remotes") if c["name"].startswith("mr_")]
    assert _rows("db_connection_grants")["g1"].alias == "estoque-legado"
    command.upgrade(alembic_cfg, AFTER)
    assert _rows("db_connection_grants")["g1"].alias == "estoque-legado"


def test_modelo_e_migracao_tem_as_mesmas_colunas(alembic_cfg):  # noqa: F811
    from appaiforge.models import AdminRequest, SystemGitRemote

    command.upgrade(alembic_cfg, "head")
    insp = inspect(get_engine())
    for model in (AdminRequest, SystemGitRemote):
        assert {c["name"] for c in insp.get_columns(model.__tablename__)} == {c.name for c in model.__table__.columns}
