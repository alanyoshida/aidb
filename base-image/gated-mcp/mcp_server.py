"""MCP server de banco do AIDB — a única ferramenta do agente para acessar dados.

Desde a change agent-db-access-via-mcp-only, roda no sidecar de banco do sistema (fora do
container do agente) e atende por HTTP em loopback; o Landlock do agente só libera a porta
deste servidor, então não há outro caminho do agente até o banco.

Ferramentas: `list_tables`, `describe_table`, `read_query` (só leitura) e `execute_sql`
(escrita e DDL). O que `execute_sql` aceita depende do modo vigente da conexão (D4):
- `read_only`: só leitura;
- `read_write`: DML `normal` (escopado por chave) e DDL aditiva;
- `schema_admin`: tudo, inclusive DDL destrutiva e DML em massa.
Para Postgres/MySQL o DSN aponta para o listener de origem `agente` do proxy, que repete a
decisão e audita; BigQuery não tem proxy, então a regra daqui é a única.

Uso: python mcp_server.py <DATABASE_URL> [kind] [access_mode] [--http-port N]
kind: "postgres" (padrão), "mysql" ou "bigquery"
access_mode: "read_write" (padrão), "read_only" ou "schema_admin"
Sem `--http-port`, usa stdio (testes e uso local).
"""

import asyncio
import base64
import json
import os
import re
import sys
from urllib.parse import parse_qs, urlparse

import asyncpg
from mcp.server.fastmcp import FastMCP

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sqlgate import Normal, classify, is_additive_ddl, is_read_only  # noqa: E402  (cópia embarcada)


def _parse_argv(argv: list[str]) -> tuple[list[str], int | None]:
    positional, port = [], None
    it = iter(argv)
    for arg in it:
        if arg == "--http-port":
            port = int(next(it))
        else:
            positional.append(arg)
    return positional, port


_ARGS, HTTP_PORT = _parse_argv(sys.argv[1:])
DATABASE_URL = _ARGS[0] if len(_ARGS) > 0 else os.environ.get("DATABASE_URL", "")
DB_KIND = _ARGS[1] if len(_ARGS) > 1 else "postgres"
ACCESS_MODE = _ARGS[2] if len(_ARGS) > 2 else "read_write"
# dialeto em que o gate lê o SQL: o do BigQuery aceita nome entre crases e a sintaxe própria dele
SQL_DIALECT = "bigquery" if DB_KIND == "bigquery" else "postgres"
if not DATABASE_URL:
    print("uso: mcp_server.py <DATABASE_URL> [kind] [access_mode] [--http-port N]", file=sys.stderr)
    sys.exit(1)

# stateless: sem sessão no servidor, o agente segue funcionando se o sidecar reiniciar
mcp = FastMCP(
    "appaiforge-db", host="127.0.0.1", port=HTTP_PORT or 8000, stateless_http=True, json_response=True,
)

_conn = None
_lock = asyncio.Lock()

_READ_ONLY_MSG = "conexão em modo somente-leitura: escrita recusada"
_NEEDS_SCHEMA_ADMIN_MSG = (
    "a statement exige o modo \"DDL liberada\" (schema_admin) nesta conexão; em \"Leitura e "
    "escrita\" só passam DML por chave e DDL que acrescenta (CREATE TABLE/SCHEMA/INDEX/VIEW/"
    "SEQUENCE, ADD COLUMN). Peça ao dono do sistema para mudar o modo no portal"
)

# --- BigQuery (síncrono via executor) ---

_bq_client_inst = None
_bq_project: str = ""
_bq_dataset: str = ""


def _parse_bq_url(url: str) -> tuple[str, str, str]:
    """Retorna (project, dataset, sa_json) a partir de bigquery://project/dataset?credentials_base64=..."""
    p = urlparse(url)
    project = p.hostname or ""
    dataset = (p.path or "").lstrip("/")
    params = parse_qs(p.query)
    b64 = params.get("credentials_base64", [""])[0]
    # urlsafe_b64decode tolera padding faltante com '=='
    sa_json = base64.urlsafe_b64decode(b64 + "==").decode()
    return project, dataset, sa_json


def _bq_scopes() -> list[str]:
    if ACCESS_MODE == "read_only":
        return ["https://www.googleapis.com/auth/bigquery.readonly"]
    return ["https://www.googleapis.com/auth/bigquery"]


def _bq_client():
    global _bq_client_inst, _bq_project, _bq_dataset
    if _bq_client_inst is None:
        from google.cloud import bigquery
        from google.oauth2 import service_account

        _bq_project, _bq_dataset, sa_json = _parse_bq_url(DATABASE_URL)
        if os.environ.get("BIGQUERY_EMULATOR_HOST"):
            # só em teste: o emulador não valida autorização e a lib já aponta para ele pela env
            # (change bigquery-credential-out-of-app, D7)
            import google.auth.credentials

            creds = google.auth.credentials.AnonymousCredentials()
        else:
            creds = service_account.Credentials.from_service_account_info(json.loads(sa_json), scopes=_bq_scopes())
        _bq_client_inst = bigquery.Client(project=_bq_project, credentials=creds)
    return _bq_client_inst, _bq_project, _bq_dataset


async def _bq_fetch(sql: str) -> list[dict]:
    loop = asyncio.get_event_loop()

    def _sync():
        client, _, _ = _bq_client()
        rows = client.query(sql).result()
        return [dict(r) for r in rows]

    return await loop.run_in_executor(None, _sync)


async def _bq_execute(sql: str) -> dict:
    loop = asyncio.get_event_loop()

    def _sync():
        client, _, _ = _bq_client()
        job = client.query(sql)
        job.result()
        affected = getattr(job, "num_dml_affected_rows", None)
        return {"status": "OK", "rows_affected": int(affected or 0)}

    return await loop.run_in_executor(None, _sync)


# --- Postgres / MySQL ---

def _parse_mysql_url(url: str) -> dict:
    """Extrai componentes de mysql://user:pass@host:port/db"""
    p = urlparse(url)
    return {
        "host": p.hostname or "localhost",
        "port": p.port or 3306,
        "user": p.username or "",
        "password": p.password or "",
        "db": (p.path or "").lstrip("/"),
    }


async def _conn_get():
    global _conn
    async with _lock:
        if DB_KIND == "mysql":
            import aiomysql
            if _conn is None or _conn.closed:
                parts = _parse_mysql_url(DATABASE_URL)
                _conn = await aiomysql.connect(**parts)
        else:
            if _conn is None or _conn.is_closed():
                _conn = await asyncpg.connect(DATABASE_URL)
        return _conn


async def _fetch(sql: str, *args):
    conn = await _conn_get()
    if DB_KIND == "mysql":
        import aiomysql
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(sql, args or None)
            return await cur.fetchall()
    else:
        return await conn.fetch(sql, *args)


def _rows_affected(status: str) -> int:
    """Último número do tag de comando do Postgres (`INSERT 0 3` → 3, `CREATE TABLE` → 0)."""
    match = re.search(r"(\d+)\s*$", status or "")
    return int(match.group(1)) if match else 0


async def _execute(sql: str) -> dict:
    if DB_KIND == "bigquery":
        return await _bq_execute(sql)
    conn = await _conn_get()
    if DB_KIND == "mysql":
        async with conn.cursor() as cur:
            await cur.execute(sql)
            affected = cur.rowcount
        await conn.commit()
        return {"status": "OK", "rows_affected": max(int(affected or 0), 0)}
    status = await conn.execute(sql)
    return {"status": status, "rows_affected": _rows_affected(status)}


def _write_refusal(sql: str) -> str | None:
    """Motivo da recusa de `execute_sql` pelo modo da conexão, ou None se pode executar."""
    if ACCESS_MODE == "read_only":
        ok, _reason = is_read_only(sql, SQL_DIALECT)
        return None if ok else _READ_ONLY_MSG
    if ACCESS_MODE == "schema_admin":
        return None
    result = classify(sql, SQL_DIALECT)
    if isinstance(result, Normal) or is_additive_ddl(sql, SQL_DIALECT):
        return None
    return f"{result.reason} — {_NEEDS_SCHEMA_ADMIN_MSG}"


def _rows_to_json(rows) -> str:
    return json.dumps([dict(r) for r in rows], ensure_ascii=False, default=str)


# --- MCP tools ---

@mcp.tool()
async def list_tables() -> str:
    """Lista as tabelas do banco."""
    if DB_KIND == "bigquery":
        _, project, dataset = _bq_client()
        rows = await _bq_fetch(
            f"SELECT table_name FROM `{project}.{dataset}.INFORMATION_SCHEMA.TABLES` "
            "WHERE table_type='BASE TABLE' ORDER BY table_name"
        )
        return _rows_to_json(rows)
    rows = await _fetch(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema NOT IN ('information_schema','performance_schema','mysql','sys') "
        "AND table_type='BASE TABLE' ORDER BY table_name"
    )
    return _rows_to_json(rows)


@mcp.tool()
async def describe_table(table: str) -> str:
    """Descreve as colunas de uma tabela (nome, tipo, nulo, default)."""
    if not table.replace("_", "").isalnum():
        return json.dumps({"error": "nome de tabela inválido"})
    if DB_KIND == "bigquery":
        _, project, dataset = _bq_client()
        rows = await _bq_fetch(
            f"SELECT column_name, data_type, is_nullable, column_default "
            f"FROM `{project}.{dataset}.INFORMATION_SCHEMA.COLUMNS` "
            f"WHERE table_name='{table}' ORDER BY ordinal_position"
        )
        return _rows_to_json(rows)
    if DB_KIND == "mysql":
        rows = await _fetch(
            "SELECT column_name, data_type, is_nullable, column_default "
            "FROM information_schema.columns WHERE table_name=%s "
            "ORDER BY ordinal_position",
            table,
        )
    else:
        conn = await _conn_get()
        rows = await conn.fetch(
            "SELECT column_name, data_type, is_nullable, column_default "
            "FROM information_schema.columns WHERE table_schema='public' AND table_name=$1 "
            "ORDER BY ordinal_position",
            table,
        )
    return _rows_to_json(rows)


@mcp.tool()
async def read_query(sql: str) -> str:
    """Executa uma consulta de LEITURA (SELECT/EXPLAIN) e devolve as linhas. Para escrever
    (INSERT, UPDATE, DELETE, CREATE …), use `execute_sql`."""
    ok, reason = is_read_only(sql, SQL_DIALECT)
    if not ok:
        if ACCESS_MODE == "read_only":
            msg = "conexão em modo somente-leitura"
        else:
            msg = "read_query só lê; para escrever use a ferramenta execute_sql"
        return json.dumps({"error": f"gate: {msg} — {reason}"}, ensure_ascii=False)
    if DB_KIND == "bigquery":
        rows = await _bq_fetch(sql)
        return _rows_to_json(rows)
    if DB_KIND == "mysql":
        rows = await _fetch(sql)
    else:
        conn = await _conn_get()
        rows = await conn.fetch(sql)
    return _rows_to_json(rows)


@mcp.tool()
async def execute_sql(sql: str) -> str:
    """Executa escrita no banco: INSERT, UPDATE, DELETE e DDL (CREATE TABLE, CREATE SCHEMA,
    ALTER TABLE … ADD COLUMN, …). Devolve o status e as linhas afetadas, ou o motivo da recusa.
    O modo da conexão limita o que passa: somente-leitura recusa toda escrita; leitura e
    escrita aceita DML por chave e DDL que só acrescenta; DDL liberada aceita tudo."""
    refusal = _write_refusal(sql)
    if refusal is not None:
        return json.dumps({"error": f"gate: {refusal}"}, ensure_ascii=False)
    try:
        result = await _execute(sql)
    except Exception as exc:  # recusa do proxy (erro de protocolo) ou erro do próprio banco
        return json.dumps({"error": str(exc)}, ensure_ascii=False)
    return json.dumps(result, ensure_ascii=False)


def main_transport() -> str:
    return "streamable-http" if HTTP_PORT else "stdio"


if __name__ == "__main__":
    mcp.run(transport=main_transport())
