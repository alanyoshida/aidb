"""Unitários do mcp_server: access_mode read_only recusa escritas; SELECT passa."""

import asyncio
import importlib
import sys
import types
from unittest.mock import AsyncMock, MagicMock, patch


def _build_module(access_mode: str, kind: str = "postgres", extra_argv: tuple = ()):
    """Carrega mcp_server com DATABASE_URL e ACCESS_MODE fixos, sem side effects."""
    # Simula os módulos que o server importa
    fake_asyncpg = MagicMock()
    fake_mcp_module = types.ModuleType("mcp")
    fake_server = types.ModuleType("mcp.server")
    fake_fastmcp_mod = types.ModuleType("mcp.server.fastmcp")

    class FakeFastMCP:
        def __init__(self, name, **kwargs):
            self.tools = {}
            self.kwargs = kwargs
            self.ran_with = None

        def tool(self):
            def decorator(fn):
                self.tools[fn.__name__] = fn
                return fn
            return decorator

        def run(self, transport=None):
            self.ran_with = transport

    fake_fastmcp_mod.FastMCP = FakeFastMCP
    fake_mcp_module.server = fake_server
    fake_server.fastmcp = fake_fastmcp_mod

    saved_argv = sys.argv[:]
    saved_modules = {}
    for mod in ["asyncpg", "mcp", "mcp.server", "mcp.server.fastmcp"]:
        saved_modules[mod] = sys.modules.get(mod)

    url = "bigquery://p/d?credentials_base64=e30" if kind == "bigquery" else "postgresql://localhost/test"
    sys.argv = ["mcp_server.py", url, kind, access_mode, *extra_argv]
    sys.modules["asyncpg"] = fake_asyncpg
    sys.modules["mcp"] = fake_mcp_module
    sys.modules["mcp.server"] = fake_server
    sys.modules["mcp.server.fastmcp"] = fake_fastmcp_mod

    # Remove cached module if any
    sys.modules.pop("mcp_server", None)

    import importlib.util
    import os

    spec = importlib.util.spec_from_file_location(
        "mcp_server",
        os.path.join(os.path.dirname(__file__), "mcp_server.py"),
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    sys.argv = saved_argv
    for key, val in saved_modules.items():
        if val is None:
            sys.modules.pop(key, None)
        else:
            sys.modules[key] = val

    return mod


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


def test_read_only_rejeita_insert():
    mod = _build_module("read_only")
    result = _run(mod.read_query("INSERT INTO t VALUES (1)"))
    import json
    data = json.loads(result)
    assert "error" in data
    assert "somente-leitura" in data["error"]


def test_read_only_rejeita_update():
    mod = _build_module("read_only")
    result = _run(mod.read_query("UPDATE t SET x=1 WHERE id=1"))
    import json
    data = json.loads(result)
    assert "error" in data


def test_read_only_rejeita_delete():
    mod = _build_module("read_only")
    result = _run(mod.read_query("DELETE FROM t WHERE id=1"))
    import json
    data = json.loads(result)
    assert "error" in data


def test_read_only_select_passa():
    mod = _build_module("read_only")
    rows = [{"id": 1}]
    fake_conn = MagicMock()
    fake_conn.is_closed.return_value = False
    fake_conn.fetch = AsyncMock(return_value=rows)
    mod._conn = fake_conn

    import json
    result = _run(mod.read_query("SELECT * FROM t"))
    data = json.loads(result)
    assert "error" not in data or "gate" not in data.get("error", "")


def test_read_write_select_passa():
    mod = _build_module("read_write")
    rows = [{"id": 1}]
    fake_conn = MagicMock()
    fake_conn.is_closed.return_value = False
    fake_conn.fetch = AsyncMock(return_value=rows)
    mod._conn = fake_conn

    import json
    result = _run(mod.read_query("SELECT * FROM t"))
    data = json.loads(result)
    assert "error" not in data or "gate" not in data.get("error", "")


def test_read_write_insert_ainda_bloqueado():
    """Mesmo em read_write o gate de read_query bloqueia escritas."""
    mod = _build_module("read_write")
    import json
    result = _run(mod.read_query("INSERT INTO t VALUES (1)"))
    data = json.loads(result)
    assert "error" in data


# --- schema_admin (change add-db-manager-role, task 6.4): ferramentas continuam só de leitura ---

def test_schema_admin_continua_recusando_escrita_via_mcp():
    import json

    mod = _build_module("schema_admin")
    for sql in ("DROP TABLE t", "INSERT INTO t VALUES (1)", "ALTER TABLE t ADD COLUMN c int"):
        data = json.loads(_run(mod.read_query(sql)))
        assert "error" in data
        assert "execute_sql" in data["error"]  # aponta a ferramenta de escrita


def test_schema_admin_select_passa():
    import json

    mod = _build_module("schema_admin")
    fake_conn = MagicMock()
    fake_conn.is_closed.return_value = False
    fake_conn.fetch = AsyncMock(return_value=[{"id": 1}])
    mod._conn = fake_conn
    data = json.loads(_run(mod.read_query("SELECT * FROM t")))
    assert "error" not in data or "gate" not in data.get("error", "")


# --- escrita pelo MCP (change agent-db-access-via-mcp-only, D4) -----------------------------

import json  # noqa: E402

import pytest  # noqa: E402


def _pg_conn(status="INSERT 0 1"):
    conn = MagicMock()
    conn.is_closed.return_value = False
    conn.execute = AsyncMock(return_value=status)
    conn.fetch = AsyncMock(return_value=[{"id": 1}])
    return conn


def _exec(mod, sql):
    return json.loads(_run(mod.execute_sql(sql)))


def test_quatro_ferramentas_registradas():
    mod = _build_module("read_write")
    assert set(mod.mcp.tools) == {"list_tables", "describe_table", "read_query", "execute_sql"}


def test_read_write_insert_executa_e_informa_linhas():
    mod = _build_module("read_write")
    mod._conn = _pg_conn("INSERT 0 1")
    data = _exec(mod, "INSERT INTO pedidos (cliente, valor) VALUES ('Ana', 10)")
    assert data == {"status": "INSERT 0 1", "rows_affected": 1}
    mod._conn.execute.assert_awaited_once()


def test_read_write_update_por_chave_executa():
    mod = _build_module("read_write")
    mod._conn = _pg_conn("UPDATE 1")
    assert _exec(mod, "UPDATE pedidos SET valor = 12 WHERE id = 7")["rows_affected"] == 1


@pytest.mark.parametrize("sql", [
    "CREATE TABLE entregas (id serial primary key, pedido_id int)",
    "CREATE SCHEMA logistica",
    "ALTER TABLE pedidos ADD COLUMN prazo date",
])
def test_read_write_ddl_aditiva_executa(sql):
    mod = _build_module("read_write")
    mod._conn = _pg_conn("CREATE TABLE")
    assert "error" not in _exec(mod, sql)


@pytest.mark.parametrize("sql", ["DROP TABLE entregas", "DELETE FROM pedidos", "TRUNCATE pedidos"])
def test_read_write_destrutiva_recusa_indicando_modo(sql):
    mod = _build_module("read_write")
    mod._conn = _pg_conn()
    data = _exec(mod, sql)
    assert "error" in data
    assert "DDL liberada" in data["error"]
    mod._conn.execute.assert_not_awaited()


def test_read_only_execute_recusa_escrita():
    mod = _build_module("read_only")
    mod._conn = _pg_conn()
    data = _exec(mod, "INSERT INTO pedidos (id) VALUES (1)")
    assert "somente-leitura" in data["error"]
    mod._conn.execute.assert_not_awaited()


def test_schema_admin_delete_em_massa_executa():
    mod = _build_module("schema_admin")
    mod._conn = _pg_conn("DELETE 30")
    assert _exec(mod, "DELETE FROM pedidos") == {"status": "DELETE 30", "rows_affected": 30}


def test_recusa_do_proxy_vira_erro_legivel():
    mod = _build_module("read_write")
    conn = _pg_conn()
    conn.execute = AsyncMock(side_effect=Exception("DDL (DROP) é sempre bloqueada pelo gate"))
    mod._conn = conn
    data = _exec(mod, "INSERT INTO t (id) VALUES (1)")
    assert "bloqueada pelo gate" in data["error"]


def test_read_query_recusa_escrita_apontando_execute_sql():
    mod = _build_module("read_write")
    data = json.loads(_run(mod.read_query("INSERT INTO t VALUES (1)")))
    assert "execute_sql" in data["error"]


def test_mysql_execute_faz_commit_e_informa_linhas(monkeypatch):
    monkeypatch.setitem(sys.modules, "aiomysql", types.ModuleType("aiomysql"))
    mod = _build_module("read_write", kind="mysql")
    cur = MagicMock()
    cur.execute = AsyncMock(return_value=2)
    cur.rowcount = 2
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=cur)
    ctx.__aexit__ = AsyncMock(return_value=False)
    conn = MagicMock()
    conn.closed = False
    conn.cursor.return_value = ctx
    conn.commit = AsyncMock()
    mod._conn = conn
    data = _exec(mod, "INSERT INTO t (id) VALUES (1), (2)")
    assert data["rows_affected"] == 2
    conn.commit.assert_awaited_once()


# --- BigQuery (sem proxy: a regra de modo é só do MCP) ---

def _bq(mod, affected=1):
    job = MagicMock()
    job.result.return_value = []
    job.num_dml_affected_rows = affected
    client = MagicMock()
    client.query.return_value = job
    mod._bq_client_inst = client
    mod._bq_project, mod._bq_dataset = "p", "d"
    return client


def test_bigquery_read_write_insert_executa():
    mod = _build_module("read_write", kind="bigquery")
    client = _bq(mod, affected=1)
    data = _exec(mod, "INSERT INTO pedidos (id, valor) VALUES (1, 10)")
    assert data["rows_affected"] == 1
    client.query.assert_called_once()


def test_bigquery_read_only_recusa():
    mod = _build_module("read_only", kind="bigquery")
    client = _bq(mod)
    assert "somente-leitura" in _exec(mod, "INSERT INTO pedidos (id) VALUES (1)")["error"]
    client.query.assert_not_called()


def test_bigquery_drop_recusado_em_read_write():
    mod = _build_module("read_write", kind="bigquery")
    client = _bq(mod)
    assert "error" in _exec(mod, "DROP TABLE pedidos")
    client.query.assert_not_called()


def test_bigquery_escopo_de_escrita_so_em_read_write():
    assert _build_module("read_write", kind="bigquery")._bq_scopes() == ["https://www.googleapis.com/auth/bigquery"]
    assert _build_module("read_only", kind="bigquery")._bq_scopes() == [
        "https://www.googleapis.com/auth/bigquery.readonly"]


# --- transporte HTTP ---

def test_http_port_liga_streamable_http_em_loopback():
    mod = _build_module("read_write", extra_argv=("--http-port", "15450"))
    assert mod.HTTP_PORT == 15450
    assert mod.mcp.kwargs["host"] == "127.0.0.1"
    assert mod.mcp.kwargs["port"] == 15450
    assert mod.mcp.kwargs["stateless_http"] is True
    assert mod.main_transport() == "streamable-http"


def test_sem_http_port_continua_stdio():
    mod = _build_module("read_write")
    assert mod.HTTP_PORT is None
    assert mod.main_transport() == "stdio"


# ---------- dialeto do BigQuery no gate do MCP ----------

def test_bigquery_aceita_nome_entre_crases():
    mod = _build_module("read_write", kind="bigquery")
    client = _bq(mod, affected=1)
    assert mod.SQL_DIALECT == "bigquery"
    data = _exec(mod, "UPDATE `p.d.pedidos` SET pago = true WHERE id = 7")
    assert "error" not in data
    client.query.assert_called_once()


def test_bigquery_leitura_com_crases_e_leitura():
    mod = _build_module("read_only", kind="bigquery")
    assert mod.is_read_only("SELECT * EXCEPT(a) FROM `p.d.pedidos`", mod.SQL_DIALECT)[0]


def test_bigquery_exportacao_e_carga_sao_recusadas():
    mod = _build_module("read_write", kind="bigquery")
    client = _bq(mod)
    assert "error" in _exec(mod, "EXPORT DATA OPTIONS(uri='gs://b/x-*.csv', format='CSV') AS SELECT 1")
    assert "error" in _exec(mod, "LOAD DATA INTO `p.d.t` FROM FILES(format='CSV', uris=['gs://b/x'])")
    client.query.assert_not_called()


def test_postgres_continua_recusando_crases():
    mod = _build_module("read_write")
    assert mod.SQL_DIALECT == "postgres"
    assert "error" in _exec(mod, "UPDATE `pedidos` SET pago = true WHERE id = 7")
