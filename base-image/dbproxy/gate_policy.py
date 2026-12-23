"""Decisão do gate por statement, compartilhada pelos proxies Postgres e MySQL.

Ações:
- `pass`: repassa ao banco sem auditar (classificação `normal`);
- `shadow`: repassa e audita como observada (modo sombra);
- `release`: repassa e audita como liberada (destrutiva em `schema_admin` no listener do
  agente, ou DDL aditiva em `read_write` no listener do agente);
- `refuse`: recusa ao cliente e audita como aplicada.

Regras por listener (change agent-db-access-via-mcp-only, D6):
- `read_only` no listener do agente recusa qualquer escrita, inclusive em modo sombra — o
  modo sombra existe para validar o classificador de destrutivas, não para afrouxar uma
  permissão explícita do dono;
- DDL aditiva passa no listener do agente em `read_write`;
- o listener da app segue só a classificação canônica, como antes.
"""

from __future__ import annotations

import dataclasses

from portal_gate import GateContext
from sqlgate import Blocked, Confirmable, classify, is_additive_ddl, is_write

READ_ONLY_REASON = "conexão em modo somente-leitura: escrita recusada pelo gate"


@dataclasses.dataclass(frozen=True)
class Decision:
    action: str
    label: str = "normal"
    reason: str = ""


def decide(ctx: GateContext, sql: str, gate_mode: str) -> Decision:
    agent = ctx.origin == "agente"
    dialect = ctx.dialect
    if agent and ctx.mode == "read_only" and is_write(sql, dialect):
        return Decision("refuse", "somente-leitura", READ_ONLY_REASON)
    result = classify(sql, dialect)
    if not isinstance(result, (Blocked, Confirmable)):
        return Decision("pass")
    label = "bloqueada" if isinstance(result, Blocked) else "confirmavel"
    if gate_mode != "enforce":
        return Decision("shadow", label, result.reason)
    if ctx.allow_destructive:
        return Decision("release", label, "schema_admin")
    if agent and ctx.mode == "read_write" and isinstance(result, Blocked) and is_additive_ddl(sql, dialect):
        return Decision("release", label, "DDL aditiva")
    return Decision("refuse", label, result.reason)
