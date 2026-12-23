"""Ponta a ponta do MCP de banco como único caminho do agente (change
agent-db-access-via-mcp-only, tasks 7.1/7.2).

Docker real, imagem base real, sidecar real: dentro do container do sistema, um script aplica o
mesmo `apply_landlock_net` de produção com o perfil escrito pelo provisionamento (o que o agente
recebe) e então:

- fala com o MCP servido pelo sidecar (`mcp_port`) pelo cliente MCP HTTP real: cria tabela, insere,
  atualiza e lê; `DROP TABLE` volta recusado apontando o modo "DDL liberada";
- tenta o atalho que o agente tinha antes (driver no bash contra o `agent_port` do proxy) e é
  negado pelo kernel.

Em `read_only`, a escrita é recusada pelo MCP e também pelo proxy no listener do agente.

Requer a imagem base (appaiforge/base:<versão do portal>, ou APPAIFORGE_BASE_IMAGE).
"""

import json
import time

import pytest

pytestmark = pytest.mark.integration

# Roda dentro do container do sistema. argv[1] é um JSON com portas, perfil e a sequência de passos.
_AGENT_SCRIPT = r'''
import asyncio, json, sys
sys.path.insert(0, "/opt/afsupervisor")
from afsupervisor import sandbox

cfg = json.loads(sys.argv[1])
if cfg["confine"]:
    sandbox.apply_landlock_net(connect_tcp_ports=cfg["connect"], bind_tcp_ports=cfg["bind"])

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


async def mcp_steps():
    out = []
    async with streamablehttp_client(f"http://127.0.0.1:{cfg['mcp_port']}/mcp") as (r, w, _):
        async with ClientSession(r, w) as s:
            await s.initialize()
            out.append(["tools", sorted(t.name for t in (await s.list_tools()).tools)])
            for tool, sql in cfg["steps"]:
                res = await s.call_tool(tool, {"sql": sql})
                out.append([sql, "".join(c.text for c in res.content if hasattr(c, "text"))])
    return out


def tenta_proxy():
    import socket
    try:
        socket.create_connection(("127.0.0.1", cfg["agent_port"]), timeout=5).close()
        return "ok"
    except PermissionError as exc:
        return f"negado: {exc}"
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"


print(json.dumps({"mcp": asyncio.run(mcp_steps()), "proxy_agente": tenta_proxy()}))
'''


def _client():
    import docker

    return docker.from_env()


def _gateway_ip(network_name: str) -> str:
    net = _client().networks.get(network_name)
    return net.attrs["IPAM"]["Config"][0]["Gateway"]


def _wait_profile_with_mcp(slug: str, alias: str, system_id: str, deadline_s: float = 90):
    """Ativar a conexão recria container e sidecar em thread: espera o container novo trazer o
    perfil com a porta do MCP e o sidecar aceitar conexão nela."""
    from appaiforge.edge import system_container_name
    from appaiforge.provisioning import db_connections_manifest

    (entry,) = [m for m in db_connections_manifest(system_id) if m["name"] == alias]
    deadline = time.time() + deadline_s
    last = None
    while time.time() < deadline:
        try:
            container = _client().containers.get(system_container_name(slug))
            raw = container.exec_run(["cat", "/opencode-config/agent-profile.json"])
            if raw.exit_code == 0:
                profile = json.loads(raw.output.decode())
                if entry["mcp_port"] in profile.get("connect_tcp_ports", []):
                    probe = container.exec_run([
                        "python3", "-c",
                        f"import socket; socket.create_connection(('127.0.0.1', {entry['mcp_port']}), timeout=1).close()",
                    ])
                    if probe.exit_code == 0:
                        return container, profile, entry
                    last = probe.output.decode()[-200:]
        except Exception as exc:  # container sendo recriado nesse instante
            last = exc
        time.sleep(1)
    raise AssertionError(f"MCP de banco não ficou pronto em {deadline_s}s: {last}")


def _assert_opencode_mcp_connected(container, alias: str, slug: str, deadline_s: float = 60) -> None:
    """O opencode real, sob o supervisor e com o HTTP_PROXY do container, vê o MCP conectado
    (`curl localhost:4096/mcp` da task 7.1)."""
    # A API do agente exige o token do sistema (change authenticate-agent-harness-api), e o
    # container não o tem: recebe só o SHA-256 dele (change keep-harness-token-out-of-container).
    # Um processo criado por exec herda a env do container e não pode encontrar o token nela.
    from appaiforge.harness_auth import harness_token, token_digest

    token = harness_token(slug)
    exec_env = container.exec_run(["env"]).output.decode()
    assert token not in exec_env and "AIDB_HARNESS_TOKEN=" not in exec_env
    assert f"AIDB_HARNESS_TOKEN_SHA256={token_digest(token)}" in exec_env
    script = (
        "import os, urllib.request; "
        "r = urllib.request.Request('http://127.0.0.1:4096/mcp', "
        "headers={'Authorization': 'Bearer ' + os.environ['E2E_HARNESS_TOKEN']}); "
        "print(urllib.request.urlopen(r, timeout=5).read().decode())"
    )
    deadline = time.time() + deadline_s
    last = None
    while time.time() < deadline:
        # só este exec do teste recebe o token, que o teste lê do portal
        result = container.exec_run(["python3", "-c", script], environment={"E2E_HARNESS_TOKEN": token})
        if result.exit_code == 0:
            status = json.loads(result.output.decode())
            last = status
            matches = [v for k, v in status.items() if k.startswith(alias)]
            if matches and matches[0].get("status") == "connected":
                return
        else:
            last = result.output.decode()[-300:]
        time.sleep(2)
    raise AssertionError(f"opencode não reportou o MCP {alias} conectado: {last}")


def _run_agent_script(container, profile, entry, steps, confine=True) -> dict:
    cfg = {
        "confine": confine, "connect": profile["connect_tcp_ports"], "bind": profile["bind_tcp_ports"],
        "mcp_port": entry["mcp_port"], "agent_port": entry.get("agent_port", 1), "steps": steps,
    }
    result = container.exec_run(["python3", "-c", _AGENT_SCRIPT, json.dumps(cfg)])
    output = result.output.decode()
    assert result.exit_code == 0, output[-3000:]
    return json.loads(output.strip().splitlines()[-1])


def _results(out: dict) -> dict[str, str]:
    return {sql: text for sql, text in out["mcp"][1:]}


def test_agente_cria_insere_e_atualiza_so_pelo_mcp_em_read_write(system, docker_env, live_pg, register_connection):
    from appaiforge.config import get_settings
    from appaiforge.models import ExecutionMode
    from appaiforge.provisioning import ensure_network, provision_system

    assert system.execution_mode == ExecutionMode.sandboxed
    ensure_network()
    gateway = _gateway_ip(get_settings().docker_network)
    provision_system(system)
    register_connection(system, "logistica", gateway, live_pg["port"], live_pg["database"],
                        live_pg["username"], live_pg["password"], mode="read_write")
    container, profile, entry = _wait_profile_with_mcp(system.slug, "logistica", system.id)

    assert profile["wait_tcp_ports"] == [entry["mcp_port"]]
    _assert_opencode_mcp_connected(container, "logistica", system.slug)
    for port in (entry["agent_port"], entry["app_port"], live_pg["port"]):
        assert port not in profile["connect_tcp_ports"]

    table = f"e2e_mcp_{system.slug.replace('-', '_')}"
    steps = [
        ["execute_sql", f"CREATE TABLE {table} (id serial PRIMARY KEY, nome text)"],
        ["execute_sql", f"ALTER TABLE {table} ADD COLUMN status text"],
        ["execute_sql", f"INSERT INTO {table} (nome, status) VALUES ('a', 'novo'), ('b', 'novo')"],
        ["execute_sql", f"UPDATE {table} SET status = 'pronto' WHERE id = 1"],
        ["read_query", f"SELECT id, nome, status FROM {table} ORDER BY id"],
        ["execute_sql", f"DROP TABLE {table}"],
        ["execute_sql", f"DELETE FROM {table}"],
    ]
    out = _run_agent_script(container, profile, entry, steps)
    print(json.dumps(out, ensure_ascii=False, indent=1))  # saída registrada no PR (task 7.1)
    res = _results(out)

    assert {"execute_sql", "read_query", "list_tables", "describe_table"} <= set(out["mcp"][0][1])
    assert '"rows_affected": 2' in res[steps[2][1]]
    assert '"rows_affected": 1' in res[steps[3][1]]
    rows = json.loads(res[steps[4][1]])
    assert [r["status"] for r in rows] == ["pronto", "novo"]
    assert "DDL liberada" in res[steps[5][1]]
    assert "error" in res[steps[6][1]]
    assert out["proxy_agente"].startswith("negado:"), out

    import psycopg

    with psycopg.connect(host=live_pg["host"], port=live_pg["port"], dbname=live_pg["database"],
                         user=live_pg["username"], password=live_pg["password"], autocommit=True) as cx:
        assert cx.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 2  # DROP/DELETE não passaram
        cx.execute(f"DROP TABLE {table}")


def test_read_only_recusa_escrita_no_mcp_e_no_proxy(system, docker_env, live_pg, register_connection):
    from appaiforge.config import get_settings
    from appaiforge.provisioning import ensure_network, provision_system

    ensure_network()
    gateway = _gateway_ip(get_settings().docker_network)
    provision_system(system)
    register_connection(system, "leitura", gateway, live_pg["port"], live_pg["database"],
                        live_pg["username"], live_pg["password"], mode="read_only")
    container, profile, entry = _wait_profile_with_mcp(system.slug, "leitura", system.id)

    steps = [
        ["execute_sql", "CREATE TABLE e2e_ro_nao_pode (id int)"],
        ["read_query", "SELECT 1 AS um"],
    ]
    out = _run_agent_script(container, profile, entry, steps)
    res = _results(out)
    assert "somente-leitura" in res[steps[0][1]]
    assert json.loads(res[steps[1][1]]) == [{"um": 1}]

    # cinto e suspensório: mesmo sem o Landlock, o proxy recusa escrita no listener do agente
    script = (
        "import asyncio, asyncpg\n"
        "async def main():\n"
        f"    c = await asyncpg.connect(host='127.0.0.1', port={entry['agent_port']}, "
        f"database={live_pg['database']!r}, user='x', password='x', ssl=False)\n"
        "    try:\n"
        "        await c.execute('CREATE TABLE e2e_ro_nao_pode (id int)')\n"
        "        print('PASSOU')\n"
        "    except Exception as exc:\n"
        "        print('RECUSADO', exc)\n"
        "asyncio.run(main())\n"
    )
    result = container.exec_run(["python3", "-c", script])
    output = result.output.decode()
    assert "RECUSADO" in output and "somente-leitura" in output, output


def test_mysql_agente_escreve_pelo_mcp_e_nao_alcanca_o_proxy(system, docker_env, register_connection):
    from testcontainers.mysql import MySqlContainer

    from appaiforge.config import get_settings
    from appaiforge.provisioning import ensure_network, provision_system

    ensure_network()
    gateway = _gateway_ip(get_settings().docker_network)
    with MySqlContainer("mysql:8.4") as mysql:
        port = int(mysql.get_exposed_port(3306))
        provision_system(system)
        register_connection(system, "estoque", gateway, port, mysql.dbname, mysql.username, mysql.password,
                            kind="mysql", mode="read_write")
        container, profile, entry = _wait_profile_with_mcp(system.slug, "estoque", system.id)
        assert port not in profile["connect_tcp_ports"]

        steps = [
            ["execute_sql", "CREATE TABLE itens (id INT AUTO_INCREMENT PRIMARY KEY, nome VARCHAR(50))"],
            ["execute_sql", "INSERT INTO itens (nome) VALUES ('parafuso'), ('porca')"],
            ["execute_sql", "UPDATE itens SET nome = 'arruela' WHERE id = 2"],
            ["read_query", "SELECT id, nome FROM itens ORDER BY id"],
            ["execute_sql", "DROP TABLE itens"],
        ]
        out = _run_agent_script(container, profile, entry, steps)
        res = _results(out)
        assert '"rows_affected": 2' in res[steps[1][1]]
        assert '"rows_affected": 1' in res[steps[2][1]]
        assert [r["nome"] for r in json.loads(res[steps[3][1]])] == ["parafuso", "arruela"]
        assert "DDL liberada" in res[steps[4][1]]
        assert out["proxy_agente"].startswith("negado:"), out


# ---------- BigQuery: chave só no sidecar, app pelo gateway (change bigquery-credential-out-of-app) ----------

_BQ_SA = {"type": "service_account", "client_email": "sa@bq-test.iam.gserviceaccount.com",
          "private_key": "-----BEGIN PRIVATE KEY-----segredo-bq-e2e"}

# Roda no container do sistema como a app gerada: argv[1] é o fonte do helper canônico.
_APP_BQ_SCRIPT = r'''
import json, sys, types, urllib.request, urllib.error, warnings
warnings.filterwarnings("ignore")
helper = types.ModuleType("bigquery_client")
exec(sys.argv[1], helper.__dict__)
import sqlalchemy

client = helper.bigquery_client("dados")
# DDL pela app é recusada pelo gate; a tabela já existe (o teste a criou direto no emulador)
try:
    client.query("CREATE TABLE e2e.outra (id INT64)").result(timeout=60)
    ddl = "passou"
except Exception as exc:
    ddl = str(exc)
client.query("INSERT INTO pedidos (id, nome) VALUES (1, 'parafuso'), (2, 'porca')").result(timeout=60)
with helper.bigquery_engine("dados").connect() as conn:
    rows = [list(r) for r in conn.execute(sqlalchemy.text("SELECT id, nome FROM pedidos ORDER BY id"))]

import os
endpoint = os.environ["BIGQUERY_ENDPOINT_DADOS"]
try:
    urllib.request.urlopen(urllib.request.Request(
        f"{endpoint}/bigquery/v2/projects/outro-projeto/queries", data=b"{}", method="POST",
        headers={"Content-Type": "application/json"}), timeout=10)
    outro = "passou"
except urllib.error.HTTPError as exc:
    outro = f"{exc.code} {json.loads(exc.read())['error']['message']}"
print(json.dumps({"rows": rows, "outro_projeto": outro, "ddl": ddl}))
'''


@pytest.fixture()
def bigquery_emulator(docker_env):
    """`goccy/bigquery-emulator` (o mesmo do e2e), com o projeto `bq-test` e o dataset `e2e`."""
    import urllib.request

    client = _client()
    emulator = client.containers.run(
        "ghcr.io/goccy/bigquery-emulator:0.8.1", ["--project=bq-test", "--dataset=e2e", "--port=9050"],
        detach=True, ports={"9050/tcp": None}, remove=True)
    try:
        deadline = time.time() + 60
        while True:
            emulator.reload()
            port = int(emulator.ports["9050/tcp"][0]["HostPort"]) if emulator.ports.get("9050/tcp") else None
            try:
                if port:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}/bigquery/v2/projects/bq-test/datasets", timeout=2)
                    break
            except Exception:
                pass
            if time.time() > deadline:
                raise AssertionError("emulador do BigQuery não ficou pronto")
            time.sleep(1)
        yield port
    finally:
        emulator.stop(timeout=2)


def test_bigquery_app_usa_o_gateway_sem_a_chave_e_agente_so_o_mcp(system, docker_env, bigquery_emulator,
                                                                   register_connection, monkeypatch):
    """Task 4.1: a app (helper canônico) insere e lê pelo gateway do sidecar, e não cria tabela (o
    gate recusa DDL também no BigQuery); nenhum processo
    do container do sistema tem a chave; o agente confinado não alcança o gateway e lê pelo MCP.

    O emulador não valida escopo: o `read_only` contra o Google fica no teste do escopo pedido
    (base-image/dbproxy/test_bq_gateway.py)."""
    import inspect

    from appaiforge.app_template import bigquery_client as helper
    from appaiforge.config import get_settings
    from appaiforge.provisioning import ensure_network, provision_system

    ensure_network()
    gateway = _gateway_ip(get_settings().docker_network)
    # o portal testa a conexão e o sidecar fala com o emulador pelo mesmo endereço (D7)
    monkeypatch.setenv("BIGQUERY_EMULATOR_HOST", f"http://{gateway}:{bigquery_emulator}")
    provision_system(system)
    register_connection(system, "dados", "bq-test", 0, "e2e", "", json.dumps(_BQ_SA),
                        kind="bigquery", mode="read_write")
    container, profile, entry = _wait_profile_with_mcp(system.slug, "dados", system.id)
    assert "agent_port" not in entry
    assert entry["app_port"] not in profile["connect_tcp_ports"]

    # a tabela nasce fora da app: DDL não passa pelo gate
    import urllib.request

    urllib.request.urlopen(urllib.request.Request(
        f"http://127.0.0.1:{bigquery_emulator}/bigquery/v2/projects/bq-test/datasets/e2e/tables",
        data=json.dumps({
            "tableReference": {"projectId": "bq-test", "datasetId": "e2e", "tableId": "pedidos"},
            "schema": {"fields": [{"name": "id", "type": "INT64"}, {"name": "nome", "type": "STRING"}]},
        }).encode(), method="POST", headers={"Content-Type": "application/json"}), timeout=15)

    # a app gerada, pelo helper
    result = container.exec_run(["timeout", "180", "python3", "-c", _APP_BQ_SCRIPT, inspect.getsource(helper)])
    output = result.output.decode()
    assert result.exit_code == 0, output[-3000:]
    app = json.loads(output.strip().splitlines()[-1])
    print(json.dumps(app, ensure_ascii=False))  # saída registrada no PR
    assert app["rows"] == [[1, "parafuso"], [2, "porca"]]
    assert "sempre bloqueada pelo gate" in app["ddl"]
    assert app["outro_projeto"].startswith("403 ") and "só alcança o projeto bq-test" in app["outro_projeto"]

    # nenhum processo do container do sistema (app, supervisor, agente) tem a chave
    envs = container.exec_run(["sh", "-c", "cat /proc/[0-9]*/environ 2>/dev/null | tr '\\0' '\\n'"])
    dump = envs.output.decode()
    assert "BIGQUERY_ENDPOINT_DADOS=" in dump
    assert "credentials_base64" not in dump and "segredo-bq-e2e" not in dump
    config_env = "\n".join(container.attrs["Config"]["Env"])
    assert "credentials_base64" not in config_env and "segredo-bq-e2e" not in config_env

    # o agente confinado: gateway negado pelo kernel, dados pelo MCP
    out = _run_agent_script(container, profile, {**entry, "agent_port": entry["app_port"]},
                            [["read_query", "SELECT nome FROM e2e.pedidos ORDER BY id"]])
    print(json.dumps(out, ensure_ascii=False))
    assert out["proxy_agente"].startswith("negado:"), out
    assert [r["nome"] for r in json.loads(_results(out)["SELECT nome FROM e2e.pedidos ORDER BY id"])] == \
        ["parafuso", "porca"]
