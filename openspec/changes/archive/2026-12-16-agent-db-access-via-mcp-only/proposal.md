# Proposal

## Why

Num ambiente novo, o agente de um sistema com conexão PostgreSQL ativa em "Leitura e
escrita" se recusou a gerar dados: o MCP de banco só oferece ferramentas de leitura em
qualquer modo, e o caminho de escrita previsto no design (bash com `psql`/`mysql`) não
existe — a imagem base não traz esses clientes, e o AGENTS.md não ensina o agente a
escrever. O resultado é um agente que, na prática, não consegue popular nem evoluir o
banco que o dono autorizou.

Ao mesmo tempo, o agente tem hoje outro caminho até o banco além do MCP: o Landlock
libera a porta de origem `agente` do proxy de gate para o processo do agente inteiro,
então qualquer script no bash que descubra essa porta conecta direto, e o modo
`read_only` não é aplicado no proxy. A decisão do operador é que **o agente interaja com
o banco somente pelo MCP**, como garantia, não como convenção.

## What Changes

- O MCP de banco ganha **escrita**: uma ferramenta `execute_sql` para DML e DDL, ao lado
  de `list_tables`, `describe_table` e `read_query`. O que ela aceita segue o modo vigente
  da conexão: `read_only` recusa qualquer escrita; `read_write` aceita DML escopado e
  **DDL aditiva**; `schema_admin` aceita tudo.
- Nova categoria de **DDL aditiva** para o agente: `CREATE TABLE`, `CREATE SCHEMA`,
  `CREATE INDEX`, `CREATE VIEW`, `CREATE SEQUENCE` e `ALTER TABLE … ADD COLUMN` passam no
  modo `read_write` quando vêm do agente. DDL que destrói ou altera (`DROP`, `TRUNCATE`,
  `ALTER … DROP/TYPE/RENAME`, `CREATE OR REPLACE`) continua exigindo `schema_admin`. A
  app gerada não muda: segue sem DDL em qualquer modo.
- **BREAKING (interno)**: o MCP de banco deixa de rodar dentro do container do sistema.
  Ele passa a ser servido por HTTP pelo **sidecar de banco** (`dbgate`), que já guarda as
  credenciais, e o agente o configura como MCP remoto (opencode e claude-code).
- **BREAKING (interno)**: o Landlock do agente deixa de liberar as portas de origem
  `agente` do proxy e passa a liberar só as portas do MCP. O agente perde qualquer rota
  direta ao banco: bash, `psql`, scripts Python e drivers falham por permissão negada.
- O proxy passa a aplicar `read_only` no listener de origem `agente` (segunda camada,
  além do MCP).
- O supervisor espera os endpoints MCP ficarem prontos antes de subir o agente, para o
  agente não iniciar com o MCP marcado como falho.
- O AGENTS.md ganha uma seção gerada com as conexões ativas (alias, tipo, modo, o que é
  permitido) e a instrução de usar só as ferramentas MCP.
- **Correção de segurança no classificador** (vale para agente e app): comando que o parser
  não modela (`exp.Command`) deixa de passar como DML normal. Hoje passam em `read_write`, nos
  dois listeners, `ALTER TABLE … MODIFY/CHANGE` e DDL com crase do MySQL, `TRUNCATE \`t\``,
  `RENAME TABLE`, `CREATE/ALTER USER`, `CALL`, `DO`, `PREPARE`/`EXECUTE` e
  `EXPLAIN ANALYZE DELETE …`. Passam a ser bloqueados (DDL como DDL); sessão e inspeção
  (`SET`, `SHOW`, `RESET`, `EXPLAIN` sem `ANALYZE`) seguem normais.
- BigQuery: o MCP também passa para o sidecar (que passa a subir para sistemas com
  BigQuery) e ganha escrita conforme o modo; a credencial sai do `opencode.json`.

Fora do escopo: tirar a credencial do BigQuery do ambiente da app gerada (o agente ainda
consegue lê-la pelo `/proc` da app, que roda no mesmo container — risco residual
registrado, a tratar numa change própria com um gateway para BigQuery); aplicar
`read_only` no listener da app gerada; reconhecer o dialeto MySQL no classificador (hoje tudo é
lido como Postgres, o que também recusa por engano `INSERT` com crase e `SELECT DATABASE()`).

## Capabilities

### New Capabilities
- `agent-db-mcp`: a ferramenta de banco do agente — onde o MCP roda, quais ferramentas
  oferece, como o modo da conexão limita a escrita, e a garantia de que é o único caminho
  do agente ao banco.

### Modified Capabilities
- `destructive-gate`: o gate do agente passa a liberar DDL aditiva em `read_write` e a
  recusar escrita em `read_only` no listener do agente.
- `db-gate-proxy`: o container do sistema deixa de ter linha de comando de MCP; o
  listener de origem `agente` passa a aceitar DDL aditiva em `read_write`, a recusar
  escrita em `read_only`, e só o MCP do sidecar o alcança.
- `agent-sandbox`: as portas liberadas ao agente passam a ser as do MCP, não as do proxy.
- `db-connections`: provisão ao agente via MCP remoto com escrita; MySQL com as mesmas
  ferramentas de escrita; `read_only` aplicado também na escrita; contexto da conexão
  também no AGENTS.md.
- `db-bigquery`: a ferramenta MCP do BigQuery deixa de ser só leitura e sai do container
  do sistema.

## Impact

- `base-image/gated-mcp/mcp_server.py`: transporte HTTP, `execute_sql`, regra de modo.
- `base-image/dbproxy/sidecar.py`, `pg_proxy.py`, `mysql_proxy.py`, `sqlgate.py` (e as
  cópias byte a byte em `gated-mcp/` e `portal/appaiforge/app_template/`): sobe os MCP
  servers, DDL aditiva e `read_only` no listener do agente.
- `portal/appaiforge/provisioning.py`: manifesto com porta MCP e BigQuery,
  `write_opencode_config`/`write_claude_code_config` com MCP remoto,
  `write_agent_profile` com as portas novas.
- `portal/appaiforge/drivers/docker_driver.py` e `kubernetes_driver.py`: sidecar também
  para sistemas só com BigQuery.
- `base-image/afsupervisor/supervisor.py`: espera de prontidão dos endpoints MCP.
- `portal/appaiforge/guidelines.py`: seção de conexões no AGENTS.md.
- Testes unitários e de integração do MCP, proxy, provisionamento e perímetro de rede.
- Sistemas existentes passam a usar o novo arranjo no próximo reprovisionamento (a
  imagem base precisa ser publicada numa versão nova).
