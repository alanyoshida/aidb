## Why

O gate classificava só o que passa pelos proxies do Postgres e do MySQL. O gateway do BigQuery repassava o que a app enviava, e o classificador, que lê SQL no dialeto do Postgres, recusava nome entre crases: o MCP do BigQuery rejeitava consultas comuns e não havia como ligar o gate no gateway.

## What Changes

- O classificador aceita um dialeto (`postgres`, o padrão, ou `bigquery`). As três cópias seguem idênticas.
- `LOAD DATA`, `EXPORT DATA` e `EXTERNAL_QUERY` são bloqueados.
- O gateway do BigQuery aplica o gate: classifica o SQL de `jobs.query` e `jobs.insert` e trata como bloqueado o que a API REST faz sem SQL (jobs de carga, cópia e exportação, `WRITE_TRUNCATE`, upload, criar, alterar ou excluir recursos).
- **BREAKING** Em `enforce`, a app que cria tabela, carrega arquivo ou exclui recurso pela API do BigQuery recebe 403.
- O MCP do BigQuery classifica no dialeto do BigQuery.
- A auditoria leva o dialeto, e o portal reclassifica com ele.

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities

- `db-bigquery`: gate no gateway da app e dialeto no MCP.
- `destructive-gate`: dialeto do classificador e comandos de carga e exportação.

## Impact

- Código: `sqlgate.py` (três cópias), `base-image/dbproxy/bq_gateway.py`, `gate_policy.py`, `portal_gate.py`, `sidecar.py`, `base-image/gated-mcp/mcp_server.py`, `portal/appaiforge/gate.py`, `main.py`.
- Imagem base: muda.
