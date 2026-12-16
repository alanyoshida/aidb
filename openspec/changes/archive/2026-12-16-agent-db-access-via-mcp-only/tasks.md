# Tasks

## 1. Classificador: DDL aditiva

- [x] 1.1 Rodar `impact` do GitNexus em `classify` e `is_read_only` e registrar chamadores e risco; implementar `is_additive_ddl(sql)` em `base-image/dbproxy/sqlgate.py` conforme D5 e copiar byte a byte para `base-image/gated-mcp/sqlgate.py` e `portal/appaiforge/app_template/sqlgate.py`; verificar com testes em `portal/tests/unit/test_sqlgate.py` cobrindo cada cenário de "DDL aditiva" (CREATE TABLE/SCHEMA/INDEX/VIEW/SEQUENCE, ADD COLUMN, DROP/ALTER TYPE/RENAME COLUMN, OR REPLACE, lote misto, FUNCTION/TRIGGER/EXTENSION/ROLE/DATABASE) para os dialetos postgres e mysql, e com o teste de igualdade das cópias passando

- [x] 1.2 Corrigir o bypass de `exp.Command` (D10): rodar `impact` em `_classify_one`, tratar comando não modelado pela palavra inicial e copiar o `sqlgate` para as três cópias; verificar em `test_sqlgate.py` os cenários de "Comando não modelado pelo parser" e em `test_mysql_proxy.py` que `ALTER … MODIFY`, `TRUNCATE` com crase e `CALL` são recusados nos dois listeners em `read_write`

## 2. Proxy: modo no listener do agente

- [x] 2.1 Rodar `impact` em `GateContext` e nos pontos de decisão de `pg_proxy`/`mysql_proxy`; passar o modo da conexão ao `GateContext` em `sidecar.build_tasks` e aplicar D6 no listener `agente` (`read_only` recusa não-leitura mesmo em sombra; `read_write` libera `Blocked` aditiva e audita como liberada); verificar em `base-image/dbproxy/test_pg_proxy.py` e no teste equivalente de MySQL os cenários de "Listener do agente aceita DDL aditiva em read_write" e "Listener do agente aplica read_only", e que o listener `app` segue recusando CREATE TABLE em `read_write`

## 3. MCP: transporte HTTP e escrita

- [x] 3.1 Adicionar a `base-image/gated-mcp/mcp_server.py` o modo HTTP (`--http --port <p>`, bind em `127.0.0.1`, *streamable HTTP*), mantendo stdio para os testes; verificar com teste que sobe o servidor numa porta livre e lista as quatro ferramentas por um cliente MCP HTTP
- [x] 3.2 Implementar `execute_sql` com a regra de modo de D4 (resultado com status e linhas afetadas; recusa com o modo exigido) e fazer a recusa do `read_query` indicar `execute_sql`; verificar em `base-image/gated-mcp/test_mcp_access_mode.py` os cenários de "Ferramentas de leitura e escrita no MCP" e "Escrita do MCP limitada pelo modo da conexão" para postgres e mysql
- [x] 3.3 Implementar `execute_sql` para BigQuery (escopo `bigquery` em `read_write`, classificação local com `is_read_only`/`classify`/`is_additive_ddl`); verificar com teste usando cliente BigQuery falso os cenários de escrita do delta `db-bigquery`

## 4. Sidecar sobe os MCP servers

- [x] 4.1 Fazer `base-image/dbproxy/sidecar.py` iniciar um `gated-mcp` HTTP por entrada do manifesto (DSN de loopback do `agent_port` para Postgres/MySQL; DSN com credencial para BigQuery, sem listeners de proxy) e reiniciá-lo se morrer; verificar com teste de `build_tasks`/orquestração que um manifesto com uma conexão postgres e uma bigquery gera dois MCP, um proxy e nenhum listener para o BigQuery
- [x] 4.2 Verificar a saída de rede do MCP do BigQuery dentro do netns do sistema (direta ou pelo proxy HTTP(S)) e, se for pelo proxy, configurar `HTTPS_PROXY` no processo e incluir `bigquery.googleapis.com` na allow-list quando houver conexão BigQuery ativa; verificar com teste de integração ou registro da verificação manual na descrição do PR

## 5. Provisionamento e drivers

- [x] 5.1 Rodar `impact` em `db_connections_manifest`, `_agent_db_tools`, `write_opencode_config`, `write_claude_code_config` e `write_agent_profile`; incluir BigQuery e `mcp_port` (`DB_MCP_PORT_BASE = 15450`) no manifesto conforme D1/D7; verificar com testes unitários de provisionamento que as portas do proxy não mudam e que cada conexão ativa ganha uma `mcp_port` distinta
- [x] 5.2 Gerar a configuração MCP remota nos dois perfis conforme D2 (sem DSN nem credencial); verificar em `portal/tests/unit/test_llm_provisioning.py` e `test_claude_code_provisioning.py` os cenários "Agente usa o MCP remoto", "Vale para os dois perfis de agente", "Credencial não aparece na linha de comando do MCP" e "Credencial fora da configuração do agente"
- [x] 5.3 Trocar `agent_port` por `mcp_port` em `connect_tcp_ports` e adicionar `wait_tcp_ports` ao perfil (D3, D8); verificar com teste de `write_agent_profile` que nenhuma porta do proxy aparece e que as portas MCP aparecem
- [x] 5.4 Ajustar os drivers Docker e Kubernetes para subir o sidecar quando o manifesto tiver só BigQuery; verificar com os testes unitários dos drivers e com `portal/tests/integration/test_kubernetes_driver.py`

## 6. Supervisor e AGENTS.md

- [x] 6.1 Implementar em `base-image/afsupervisor/supervisor.py` a espera por `wait_tcp_ports` antes de iniciar o agente (até 30 s, log das portas que não ficaram prontas); verificar com teste usando o `ProcessRunner` falso os dois cenários de "Agente inicia com o MCP disponível"
- [x] 6.2 Verificar se o opencode 1.19.5 reconecta um MCP remoto depois que o endpoint cai e volta; se não reconectar, fazer o supervisor reiniciar o agente nesse caso e cobrir com teste
- [x] 6.3 Adicionar a seção de conexões ao AGENTS.md (D9); verificar em `portal/tests/unit/test_guidelines_openspec.py` (ou teste novo de guidelines) os cenários de "Conexões de banco descritas no AGENTS.md" e "AGENTS.md lista as conexões", sem credencial no texto
- [x] 6.4 Atualizar `docs/guia-de-uso.md` e o README (seção de segurança) para dizer que o agente acessa dados só pelo MCP, com escrita por modo e DDL aditiva em "Leitura e escrita"; verificar que os links internos abrem

## 7. Verificação de ponta a ponta

- [x] 7.1 Construir a imagem base, provisionar um sistema com conexão Postgres ativa em `read_write` e confirmar: `curl localhost:4096/mcp` mostra a ferramenta conectada; o agente cria uma tabela, insere e atualiza dados pelo MCP; `DROP TABLE` é recusado indicando "DDL liberada"; um script `asyncpg` no bash do agente contra o `agent_port` falha por permissão negada (cenários de "MCP é o único caminho do agente até o banco"); registrar a saída no PR
- [x] 7.2 Repetir o essencial de 7.1 com MySQL e com o perfil `claude-code`, e com uma conexão em `read_only` confirmar a recusa de escrita pelo MCP e pelo proxy
- [x] 7.3 Rodar a suíte unitária e de integração do portal e da imagem base e `openspec validate agent-db-access-via-mcp-only --strict`; verificar que tudo passa

## Workflow follow-up

- Rodar `detect_changes` do GitNexus antes de cada commit.
- Arquivar a change antes de abrir o PR (propose → apply → archive → PR → merge → release).
- Abrir a change separada para tirar a credencial do BigQuery do ambiente da app.
