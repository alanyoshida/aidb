"""Unitários do orquestrador do sidecar (task 5.1/5.3) — sem rede real."""

import asyncio

import sidecar


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def test_build_tasks_cria_dois_listeners_por_conexao(monkeypatch):
    calls = []

    async def fake_serve(host, port, cfg, gate_ctx, gate_mode="shadow"):
        calls.append((host, port, cfg.database, gate_ctx.origin, gate_ctx.connection_name, gate_mode))

    monkeypatch.setitem(sidecar._SERVE, "postgres", fake_serve)
    monkeypatch.setitem(sidecar._SERVE, "mysql", fake_serve)

    connections = [
        {"name": "vendas", "kind": "postgres", "dsn": "postgresql://u:p@h:5432/vendasdb",
         "agent_port": 15400, "app_port": 15401},
        {"name": "legado", "kind": "mysql", "dsn": "mysql://u:p@h:3306/legadodb",
         "agent_port": 15402, "app_port": 15403},
    ]
    tasks = sidecar.build_tasks("sys-1", connections, "enforce")
    assert len(tasks) == 4

    async def go():
        await asyncio.gather(*tasks)

    _run(go())

    assert ("127.0.0.1", 15400, "vendasdb", "agente", "vendas", "enforce") in calls
    assert ("127.0.0.1", 15401, "vendasdb", "app", "vendas", "enforce") in calls
    assert ("127.0.0.1", 15402, "legadodb", "agente", "legado", "enforce") in calls
    assert ("127.0.0.1", 15403, "legadodb", "app", "legado", "enforce") in calls


def test_build_tasks_ignora_kind_desconhecido():
    connections = [{"name": "x", "kind": "oracle", "dsn": "oracle://x/y", "agent_port": 1, "app_port": 2}]
    assert sidecar.build_tasks("sys-1", connections) == []


def test_bigquery_ganha_so_o_gateway_da_app(monkeypatch):
    """change bigquery-credential-out-of-app, task 1.3: um gateway na `app_port`, nenhum listener de
    agente — o agente só fala com o BigQuery pelo MCP."""
    served = []
    gates = []

    async def fake_serve(host, port, gateway):
        served.append((host, port, gateway.name, gateway.project, gateway._token_source is None))
        gates.append((gateway._gate_ctx, gateway._gate_mode))

    monkeypatch.setattr(sidecar.bq_gateway, "serve", fake_serve)
    connections = [{"name": "dw", "kind": "bigquery", "dsn": "bigquery://proj/ds", "mcp_port": 15450,
                    "app_port": 15401, "mode": "read_only"}]
    tasks = sidecar.build_tasks("sys-1", connections, env={"BIGQUERY_EMULATOR_HOST": "http://emu:9050"})
    assert len(tasks) == 1

    async def go():
        await asyncio.gather(*tasks)

    _run(go())
    assert served == [("127.0.0.1", 15401, "dw", "proj", True)]
    # o gate vale no gateway: contexto da app, dialeto do BigQuery, modo vindo do sidecar
    ctx, mode = gates[0]
    assert (ctx.system_id, ctx.origin, ctx.connection_name, ctx.dialect, ctx.mode) == (
        "sys-1", "app", "dw", "bigquery", "read_only")
    assert ctx.allow_destructive is False and mode == "shadow"


def test_build_tasks_sem_conexoes_devolve_lista_vazia():
    assert sidecar.build_tasks("sys-1", []) == []


# --- schema_admin só no listener do agente (change add-db-manager-role, task 6.1) ---

def _contexts(monkeypatch, connections):
    ctxs = []

    async def fake_serve(host, port, cfg, gate_ctx, gate_mode="shadow"):
        ctxs.append(gate_ctx)

    monkeypatch.setitem(sidecar._SERVE, "postgres", fake_serve)
    monkeypatch.setitem(sidecar._SERVE, "mysql", fake_serve)
    tasks = sidecar.build_tasks("sys-1", connections, "enforce")

    async def go():
        await asyncio.gather(*tasks)

    _run(go())
    return {(c.connection_name, c.origin): c.allow_destructive for c in ctxs}


def test_schema_admin_libera_so_o_listener_do_agente(monkeypatch):
    allowed = _contexts(monkeypatch, [
        {"name": "ddl", "kind": "postgres", "dsn": "postgresql://u:p@h:5432/d", "agent_port": 1, "app_port": 2,
         "mode": "schema_admin"},
        {"name": "rw", "kind": "mysql", "dsn": "mysql://u:p@h:3306/d", "agent_port": 3, "app_port": 4,
         "mode": "read_write"},
    ])
    assert allowed == {
        ("ddl", "agente"): True, ("ddl", "app"): False,
        ("rw", "agente"): False, ("rw", "app"): False,
    }


def test_modo_ausente_equivale_a_read_write(monkeypatch):
    allowed = _contexts(monkeypatch, [
        {"name": "antigo", "kind": "postgres", "dsn": "postgresql://u:p@h:5432/d", "agent_port": 1, "app_port": 2},
    ])
    assert allowed == {("antigo", "agente"): False, ("antigo", "app"): False}


def test_modo_da_conexao_chega_aos_dois_listeners(monkeypatch):
    """change agent-db-access-via-mcp-only, D6: o listener do agente aplica read_only e a DDL
    aditiva a partir do modo; ausente vale read_write."""
    ctxs = []

    async def fake_serve(host, port, cfg, gate_ctx, gate_mode="shadow"):
        ctxs.append(gate_ctx)

    monkeypatch.setitem(sidecar._SERVE, "postgres", fake_serve)
    tasks = sidecar.build_tasks("sys-1", [
        {"name": "ro", "kind": "postgres", "dsn": "postgresql://u:p@h:5432/d", "agent_port": 1, "app_port": 2,
         "mode": "read_only"},
        {"name": "sem", "kind": "postgres", "dsn": "postgresql://u:p@h:5432/d", "agent_port": 3, "app_port": 4},
    ], "enforce")

    async def go():
        await asyncio.gather(*tasks)

    _run(go())
    assert {(c.connection_name, c.origin): c.mode for c in ctxs} == {
        ("ro", "agente"): "read_only", ("ro", "app"): "read_only",
        ("sem", "agente"): "read_write", ("sem", "app"): "read_write",
    }


# --- MCP de banco servido pelo sidecar (change agent-db-access-via-mcp-only, D1/D7) ---

_CONNS = [
    {"name": "logistica", "kind": "postgres", "dsn": "postgresql://u:p@db:5432/log", "database": "log",
     "agent_port": 15400, "app_port": 15401, "mcp_port": 15450, "mode": "read_write"},
    {"name": "legado", "kind": "mysql", "dsn": "mysql://u:p@db:3306/leg", "database": "leg",
     "agent_port": 15402, "app_port": 15403, "mcp_port": 15451, "mode": "read_only"},
    {"name": "bq", "kind": "bigquery", "dsn": "bigquery://proj/ds?credentials_base64=abc", "mcp_port": 15452,
     "mode": "read_write"},
]


def test_mcp_commands_um_por_conexao_com_dsn_de_loopback():
    cmds = sidecar.mcp_commands(_CONNS, python="py", script="/opt/gated-mcp/mcp_server.py")
    assert cmds == [
        ("logistica", ["py", "/opt/gated-mcp/mcp_server.py", "postgresql://127.0.0.1:15400/log", "postgres",
                       "read_write", "--http-port", "15450"]),
        ("legado", ["py", "/opt/gated-mcp/mcp_server.py", "mysql://127.0.0.1:15402/leg", "mysql",
                    "read_only", "--http-port", "15451"]),
        ("bq", ["py", "/opt/gated-mcp/mcp_server.py", "bigquery://proj/ds?credentials_base64=abc", "bigquery",
                "read_write", "--http-port", "15452"]),
    ]


def test_mcp_de_postgres_nunca_recebe_a_credencial_real():
    cmds = sidecar.mcp_commands(_CONNS[:2], python="py", script="s")
    assert all("u:p@" not in arg for _name, argv in cmds for arg in argv)


def test_bigquery_nao_ganha_listener_de_proxy():
    assert sidecar.build_tasks("sys-1", [_CONNS[2]]) == []


def test_mcp_supervisionado_reinicia_quando_morre(monkeypatch):
    starts = []

    class FakeProc:
        async def wait(self):
            return 1

    async def fake_exec(*argv, **kwargs):
        starts.append(argv)
        return FakeProc()

    sleeps = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        if len(starts) >= 3:
            raise asyncio.CancelledError

    monkeypatch.setattr(sidecar.asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(sidecar.asyncio, "sleep", fake_sleep)

    async def go():
        try:
            await sidecar.supervise_mcp("logistica", ["py", "s"])
        except asyncio.CancelledError:
            pass

    _run(go())
    assert len(starts) == 3
    assert sleeps and all(s > 0 for s in sleeps)
