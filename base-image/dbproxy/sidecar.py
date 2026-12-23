"""Orquestrador do sidecar de gate de banco por sistema (tasks 5.1-5.3,
change db-proxy-gate-data-plane).

Um processo por sistema (container próprio, `network_mode: container:<id>`
do sistema — ADR D1) que sobe, para cada conexão Postgres/MySQL do
manifesto, dois listeners de loopback: um pra origem `agente` (MCP/bash,
porta "agent_port") e um pra origem `app` (app gerada, porta "app_port") —
D4, atribuição de origem por listener separado. BigQuery não ganha proxy
de wire protocol (é HTTPS): desde a change bigquery-credential-out-of-app, a
app fala com ele por um gateway HTTP na "app_port" (`bq_gateway`), que põe o
token da Service Account em cada requisição.

Desde a change agent-db-access-via-mcp-only, o sidecar também serve o MCP de
banco de cada conexão (porta "mcp_port", HTTP em loopback), inclusive BigQuery:
é a única ferramenta do agente para acessar dados.

Manifesto (`APPAIFORGE_DB_CONNECTIONS`, uma entrada por conexão, JSON):
    {"name": "...", "kind": "postgres"|"mysql",
     "dsn": "postgresql://user:pass@host:port/db",
     "agent_port": 15400, "app_port": 15401, "mode": "read_write"}

`mode` (change add-db-manager-role, D8) é o modo vigente da conexão no sistema; ausente vale
`read_write`. Só `schema_admin` muda algo aqui: libera DDL e DML em massa no listener do agente.

As credenciais reais só existem neste env — o container do sistema recebe
só os DSNs de loopback sem usuário/senha (task 5.2).

Uso: SYSTEM_ID=<id> APPAIFORGE_DB_CONNECTIONS='[...]' python3 sidecar.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bq_gateway  # noqa: E402
import mysql_proxy  # noqa: E402
import pg_proxy  # noqa: E402
import portal_gate  # noqa: E402

_SERVE = {"postgres": pg_proxy.serve, "mysql": mysql_proxy.serve}
_UPSTREAM_CONFIG = {"postgres": pg_proxy.UpstreamConfig, "mysql": mysql_proxy.UpstreamConfig}


def log(*args) -> None:
    print("[dbproxy-sidecar]", *args, flush=True)


def build_tasks(system_id: str, connections: list[dict], gate_mode: str = "shadow", env=None) -> list:
    tasks = []
    for conn in connections:
        kind = conn["kind"]
        if kind == "bigquery":
            # só o gateway da app; o agente usa o MCP (mcp_commands) e não tem listener aqui
            if "app_port" in conn:
                gate_ctx = portal_gate.GateContext(
                    system_id=system_id, origin="app", connection_name=conn["name"],
                    mode=conn.get("mode", "read_write"), dialect="bigquery",
                )
                gateway = bq_gateway.from_connection(conn, env, gate_ctx=gate_ctx, gate_mode=gate_mode)
                tasks.append(bq_gateway.serve("127.0.0.1", conn["app_port"], gateway))
            continue
        if kind not in _SERVE:
            log("kind desconhecido, ignorando conexão:", conn.get("name"), kind)
            continue
        cfg = _UPSTREAM_CONFIG[kind].from_dsn(conn["dsn"])
        serve = _SERVE[kind]
        mode = conn.get("mode", "read_write")
        schema_admin = mode == "schema_admin"
        for origin, port in (("agente", conn["agent_port"]), ("app", conn["app_port"])):
            gate_ctx = portal_gate.GateContext(
                system_id=system_id, origin=origin, connection_name=conn["name"],
                allow_destructive=schema_admin and origin == "agente", mode=mode,
            )
            tasks.append(serve("127.0.0.1", port, cfg, gate_ctx, gate_mode))
    return tasks


_LOOPBACK_SCHEMES = {"postgres": "postgresql", "mysql": "mysql"}
MCP_SCRIPT = "/opt/gated-mcp/mcp_server.py"


def mcp_commands(connections: list[dict], python: str = sys.executable,
                 script: str = MCP_SCRIPT) -> list[tuple[str, list[str]]]:
    """Um MCP de banco por conexão com `mcp_port` (change agent-db-access-via-mcp-only, D1/D7).

    Postgres/MySQL: o MCP fala com o listener de origem `agente` deste próprio sidecar, por DSN
    de loopback sem credencial — toda statement passa pelo gate e pela auditoria. BigQuery não
    tem proxy: o MCP recebe o DSN com a credencial, que só existe neste container."""
    cmds = []
    for conn in connections:
        port = conn.get("mcp_port")
        if port is None:
            continue
        kind = conn["kind"]
        if kind in _LOOPBACK_SCHEMES:
            dsn = f"{_LOOPBACK_SCHEMES[kind]}://127.0.0.1:{conn['agent_port']}/{conn.get('database', '')}"
        else:
            dsn = conn["dsn"]
        mode = conn.get("mode", "read_write")
        cmds.append((conn["name"], [python, script, dsn, kind, mode, "--http-port", str(port)]))
    return cmds


async def supervise_mcp(name: str, argv: list[str], base: float = 1.0, cap: float = 30.0) -> None:
    """Mantém um MCP de banco no ar, reiniciando com backoff exponencial se ele sair."""
    failures = 0
    while True:
        log("subindo MCP de banco:", name, "porta", argv[-1])
        started = asyncio.get_event_loop().time()
        proc = await asyncio.create_subprocess_exec(*argv)
        code = await proc.wait()
        # um processo que ficou de pé por um bom tempo zera o backoff
        failures = 1 if asyncio.get_event_loop().time() - started > cap else failures + 1
        delay = min(cap, base * (2 ** (failures - 1)))
        log(f"MCP de banco {name} saiu com código {code}; reiniciando em {delay:.0f}s")
        await asyncio.sleep(delay)


async def main_async() -> None:
    system_id = os.environ.get("SYSTEM_ID", "")
    if not system_id:
        print("uso: SYSTEM_ID=<id> APPAIFORGE_DB_CONNECTIONS='[...]' sidecar.py", file=sys.stderr)
        sys.exit(1)
    connections = json.loads(os.environ.get("APPAIFORGE_DB_CONNECTIONS", "[]"))
    gate_mode = os.environ.get("APPAIFORGE_DB_GATE_MODE", "shadow")
    tasks = build_tasks(system_id, connections, gate_mode)
    mcp_tasks = [supervise_mcp(name, argv) for name, argv in mcp_commands(connections)]
    if not tasks and not mcp_tasks:
        log("nenhuma conexão de banco neste sistema — sidecar ocioso")
        await asyncio.Event().wait()
        return
    log(f"subindo {len(tasks)} listener(s) e {len(mcp_tasks)} MCP(s) para {len(connections)} conexão(ões), "
        f"modo {gate_mode}")
    await asyncio.gather(*tasks, *mcp_tasks)


def main() -> None:
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
