"""Unitários da decisão do gate por statement (change agent-db-access-via-mcp-only, D6)."""

import pytest

from gate_policy import decide
from portal_gate import GateContext


def _ctx(origin="agente", mode="read_write"):
    return GateContext(system_id="s", origin=origin, mode=mode, allow_destructive=(
        origin == "agente" and mode == "schema_admin"))


@pytest.mark.parametrize("sql", ["SELECT 1", "INSERT INTO t (id) VALUES (1)", "DELETE FROM t WHERE id = 1"])
def test_normal_passa_em_read_write(sql):
    assert decide(_ctx(), sql, "enforce").action == "pass"


def test_ddl_aditiva_liberada_no_agente_em_read_write():
    d = decide(_ctx(), "CREATE TABLE entregas (id int)", "enforce")
    assert d.action == "release"


def test_ddl_aditiva_recusada_na_app_em_read_write():
    d = decide(_ctx(origin="app"), "CREATE TABLE entregas (id int)", "enforce")
    assert d.action == "refuse"


def test_drop_recusado_no_agente_em_read_write():
    d = decide(_ctx(), "DROP TABLE t", "enforce")
    assert d.action == "refuse"
    assert "DROP" in d.reason


def test_delete_em_massa_recusado_no_agente_em_read_write():
    assert decide(_ctx(), "DELETE FROM t", "enforce").action == "refuse"


def test_schema_admin_libera_drop_no_agente():
    assert decide(_ctx(mode="schema_admin"), "DROP TABLE t", "enforce").action == "release"


def test_schema_admin_app_recusa_drop():
    assert decide(_ctx(origin="app", mode="schema_admin"), "DROP TABLE t", "enforce").action == "refuse"


@pytest.mark.parametrize("sql", ["INSERT INTO t (id) VALUES (1)", "UPDATE t SET a = 1 WHERE id = 1",
                                 "CREATE TABLE x (id int)"])
def test_read_only_recusa_escrita_no_agente(sql):
    d = decide(_ctx(mode="read_only"), sql, "enforce")
    assert d.action == "refuse"
    assert "somente-leitura" in d.reason


@pytest.mark.parametrize("sql", ["SELECT * FROM t", "SET NAMES utf8mb4", "SHOW TABLES", "BEGIN"])
def test_read_only_libera_leitura_e_sessao(sql):
    assert decide(_ctx(mode="read_only"), sql, "enforce").action == "pass"


def test_read_only_recusa_escrita_mesmo_em_sombra():
    assert decide(_ctx(mode="read_only"), "INSERT INTO t (id) VALUES (1)", "shadow").action == "refuse"


def test_sombra_deixa_drop_passar_e_audita():
    assert decide(_ctx(), "DROP TABLE t", "shadow").action == "shadow"


def test_read_only_na_app_nao_muda():
    """O listener da app não aplica read_only (fora do escopo desta change)."""
    assert decide(_ctx(origin="app", mode="read_only"), "INSERT INTO t (id) VALUES (1)", "enforce").action == "pass"


def test_modo_ausente_vale_read_write():
    ctx = GateContext(system_id="s", origin="agente")
    assert decide(ctx, "CREATE TABLE x (id int)", "enforce").action == "release"
    assert decide(ctx, "DROP TABLE x", "enforce").action == "refuse"


def test_dialeto_do_contexto_vale_na_decisao():
    from gate_policy import decide
    from portal_gate import GateContext

    bq = GateContext(system_id="s", origin="app", dialect="bigquery")
    pg = GateContext(system_id="s", origin="app")
    sql = "SELECT * FROM `p.d.t` WHERE id = 1"
    assert decide(bq, sql, "enforce").action == "pass"
    assert decide(pg, sql, "enforce").action == "refuse"  # crase não é do dialeto padrão
    assert decide(bq, "DROP TABLE `p.d.t`", "enforce").action == "refuse"
