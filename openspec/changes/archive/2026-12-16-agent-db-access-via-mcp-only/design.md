# Design

## Context

Motivação em `proposal.md`. Estado atual relevante:

- `write_opencode_config`/`write_claude_code_config` (`portal/appaiforge/provisioning.py`)
  geram uma entrada MCP **local** por conexão ativa: `python /opt/gated-mcp/mcp_server.py
  <dsn> <kind> <mode>`, processo filho do agente, dentro do mesmo sandbox (Landlock + seccomp).
- O DSN do MCP aponta para a porta de origem `agente` do proxy (`agent_port`,
  `DB_GATE_PORT_BASE + i*2`); a app usa a de origem `app` (`agent_port + 1`), via
  `DATABASE_URL_<ALIAS>`. O sidecar `dbgate` (`base-image/dbproxy/sidecar.py`) compartilha o
  netns do container do sistema (Docker: `network_mode: container:<id>`; K8s: mesmo Pod) e
  só sobe quando há conexão Postgres/MySQL.
- `write_agent_profile` põe `agent_port` de cada conexão em `connect_tcp_ports` do Landlock.
  Como o Landlock vale para o processo e todos os filhos, qualquer filho do agente (bash,
  Python) alcança essa porta: não dá para liberar o MCP e barrar o bash no mesmo processo.
- O agente lê `/proc` e roda com o mesmo uid dos outros processos do container: o que
  estiver no ambiente de um processo vizinho fica legível para ele.
- `gated-mcp` só lê (`is_read_only`). O proxy usa o `mode` do manifesto apenas para
  `schema_admin` (`allow_destructive` no listener `agente`); `read_only` não é aplicado.
- `sqlgate.py` tem cópias byte a byte em `base-image/dbproxy/`, `base-image/gated-mcp/` e
  `portal/appaiforge/app_template/`, guardadas por teste de igualdade. A app gerada
  (`dbgate.py`) trata `Blocked` como recusa.
- BigQuery não passa pelo proxy: o MCP recebe a credencial real na linha de comando e a app
  recebe a credencial real em `DATABASE_URL_<ALIAS>`.

## Goals / Non-Goals

**Goals:**
- Rota de rede do agente até dados restrita aos endpoints MCP, garantida pelo kernel.
- Escrita pelo MCP com a mesma regra de modo e o mesmo gate de hoje, mais DDL aditiva.
- Nenhum DSN nem credencial na configuração do agente.

**Non-Goals:**
- Autenticar o chamador do endpoint MCP: a app gerada, que não roda confinada, consegue
  chamá-lo. Ela já alcança a porta de origem `agente` do proxy hoje; esta change não piora
  nem resolve isso.
- Tirar a credencial do BigQuery do ambiente da app (risco residual, ver Riscos).
- Mudar a classificação que a app gerada usa.

## Decisions

### D1. MCP servido pelo sidecar `dbgate`, um endpoint HTTP por conexão
O `sidecar.py` passa a iniciar, para cada entrada do manifesto, um processo
`gated-mcp` em modo HTTP (*streamable HTTP* do `FastMCP`, `mcp==1.30.0` já pinado),
escutando em `127.0.0.1:<mcp_port>`, com supervisão simples (reinicia se morrer). Para
Postgres/MySQL, esse MCP conecta ao `agent_port` do próprio proxy em loopback, então toda
statement passa pelo gate e é auditada com origem `agente`, como hoje.

- Porta: nova base `DB_MCP_PORT_BASE = 15450`, `mcp_port = DB_MCP_PORT_BASE + i`, indexada
  sobre todas as conexões ativas (Postgres, MySQL e BigQuery). As portas atuais do proxy não
  mudam.
- Um processo por conexão, e não um servidor único com vários caminhos: o nome da ferramenta
  no agente continua sendo o rótulo por conexão, e uma falha numa conexão não derruba as
  outras.
- Alternativas descartadas: MCP pelo supervisor no container do sistema (credencial do
  BigQuery legível via `/proc`); MCP centralizado no portal (o portal passaria a alcançar o
  banco de todos os sistemas, e uma falha afetaria todos ao mesmo tempo).

### D2. Configuração remota nos dois perfis
- opencode: `"mcp": {"<rótulo>": {"type": "remote", "url": "http://127.0.0.1:<mcp_port>/mcp", "enabled": true}}`.
- claude-code: `mcp-servers.json` com `{"type": "http", "url": "…"}` por alias; o shim
  continua passando `--mcp-config` só quando o arquivo existe.
- O rótulo (alias + descrição + sufixo de modo) não muda; o opencode deriva o nome da
  ferramenta com `[^a-zA-Z0-9_-] → _` (verificado no binário 1.19.5).

### D3. Landlock troca `agent_port` por `mcp_port`
`write_agent_profile` monta `connect_tcp_ports` com os `mcp_port` em vez dos `agent_port`.
Nenhuma porta do proxy (`agente` ou `app`) nem de banco entra na lista. Isso é o que
transforma "só via MCP" em garantia: bash, `psql`, `asyncpg`, todos recebem `EACCES`.

### D4. Ferramenta `execute_sql` e regra de modo no MCP
`execute_sql(sql)` executa uma ou mais statements e devolve `{"status": …, "rows_affected": N}`
ou `{"error": …}` com o modo exigido. Regra aplicada no MCP antes de enviar:
- `read_only`: só `is_read_only`; qualquer outra coisa é recusada ali mesmo.
- `read_write`: `normal` ou DDL aditiva; o resto é recusado com "exige o modo DDL liberada".
- `schema_admin`: tudo.

O MCP verifica para dar mensagem clara e para o BigQuery (sem proxy). O proxy repete a
decisão para Postgres/MySQL (D6). `read_query` continua só de leitura e, ao recusar, indica
`execute_sql`.

### D5. DDL aditiva como função separada no `sqlgate`
Nova função `is_additive_ddl(sql) -> bool` em `sqlgate.py`, sem mudar `classify` nem as três
classes. Assim, a app gerada (`dbgate.py`) e o listener `app` continuam exatamente iguais.
Aditiva: `CREATE TABLE` (inclusive `AS SELECT`), `CREATE SCHEMA`, `CREATE INDEX`,
`CREATE VIEW`, `CREATE SEQUENCE`, `ALTER TABLE … ADD COLUMN` (todas as ações do ALTER
precisam ser `ADD COLUMN`), sem `OR REPLACE`; um lote é aditivo se toda statement for
aditiva ou `normal`. As três cópias do `sqlgate.py` são atualizadas juntas (o teste de
igualdade obriga).

### D6. Proxy: DDL aditiva e `read_only` no listener `agente`
`GateContext` ganha o modo da conexão. No listener `agente`:
- `read_only`: tudo que não for `is_read_only` é recusado, **mesmo em modo sombra** (o modo
  sombra existe para validar o classificador de destrutivas, não para afrouxar uma permissão
  explícita do dono).
- `read_write`: `Blocked` que seja `is_additive_ddl` passa e é auditado como liberado.
- `schema_admin`: como hoje.
O listener `app` não muda.

### D7. Sidecar também para BigQuery
`db_connections_manifest` passa a incluir as conexões BigQuery (`kind: "bigquery"`, `dsn`
com a credencial, `mcp_port`, sem `agent_port`/`app_port`). O sidecar não sobe proxy de wire
protocol para elas, só o MCP. Os drivers sobem o sidecar sempre que o manifesto não está
vazio (já é a regra; muda só o que entra no manifesto). O MCP do BigQuery pede o escopo
`bigquery` (não `bigquery.readonly`) quando o modo é `read_write`.
`_connection_env` continua entregando a credencial do BigQuery à app.

### D8. Supervisor espera os endpoints MCP
O perfil do agente ganha `wait_tcp_ports` (os `mcp_port`). O supervisor, que não roda
confinado, tenta conectar em cada porta antes de iniciar o agente, até 30 s, e registra no log
as que não ficaram prontas. No Docker o sidecar é criado depois do container do sistema; no
K8s os containers do Pod sobem sem ordem garantida; sem a espera, o opencode marcaria o MCP
como falho na partida.

### D9. Seção de conexões no AGENTS.md
`guidelines._agents_md` passa a somar `connections_agents_md_section(system_id)`, análoga à
das APIs externas: por conexão ativa, alias, tipo, modo, o que o modo permite e a ferramenta
a usar; e a regra "o acesso a dados é só pelas ferramentas MCP; `psql`, scripts e drivers no
bash são bloqueados pela rede". Sem conexão ativa: "nenhum banco disponível; peça ao dono para
ativar uma conexão no portal". A seção sobre a camada `dbgate` continua valendo para a app.

### D10. Comando não modelado pelo parser não passa como normal

Achado durante a implementação: para sintaxe que não entende, o sqlglot devolve `exp.Command`,
e `_classify_one` caía no `Normal()` final. Em `read_write` passavam DDL de MySQL (`MODIFY`,
`CHANGE`, crases), `TRUNCATE \`t\``, `RENAME TABLE`, `CREATE/ALTER USER`, `CALL`, `DO`,
`PREPARE`/`EXECUTE` (que escondem DML) e `EXPLAIN ANALYZE DELETE …` (que executa o DELETE),
pelo listener do agente e pelo da app.

`_classify_one` passa a tratar `Command` à parte: `ALTER/CREATE/DROP/TRUNCATE/RENAME/GRANT/
REVOKE/COMMENT` viram `Blocked` como DDL; `SET/SHOW/RESET/DESCRIBE/DESC/USE` e `EXPLAIN` sem
`ANALYZE` seguem `Normal` (é o que os drivers mandam ao conectar); `EXPLAIN ANALYZE` vale a classe
da statement que executa; qualquer outro comando vira `Blocked` como não interpretado — a postura
que o módulo já declara para o que o parser não entende. `is_write` usa o mesmo conjunto de
comandos de sessão.

Alternativa descartada aqui: classificar com o dialeto da conexão (`mysql`). Corrige também
falsos positivos (`INSERT` com crase), mas mexe na assinatura do `classify` em todos os
chamadores; e o fallback para `Command` existe em qualquer dialeto, então a regra acima é
necessária de qualquer forma. Fica para uma change própria.

Risco aceito: app gerada que use `CALL`/`PREPARE` passa a ser recusada. É o lado seguro, e a
recusa traz o motivo.

## Risks / Trade-offs

- [Credencial do BigQuery continua no ambiente da app, legível pelo agente via `/proc`] →
  Registrado como fora do escopo; a change seguinte coloca o BigQuery atrás de um gateway,
  como as APIs externas. Esta change já tira a credencial do `opencode.json`.
- [Endpoint MCP sem autenticação, alcançável pela app] → Mesmo nível de exposição da porta
  `agente` do proxy hoje. As escritas continuam passando pelo gate e pela auditoria.
- [O container do sistema tem `HTTP_PROXY` apontando para o proxy de saída] → Achado da
  verificação de ponta a ponta (task 7.1): opencode e a CLI `claude` respeitam `HTTP_PROXY` e
  mandavam a chamada ao MCP (127.0.0.1) pelo proxy, que a recusava com 403 — o agente ficaria sem
  a ferramenta, o mesmo sintoma do bug original. O provisionamento passa a pôr o loopback em
  `NO_PROXY` sempre que há conexão de banco ativa (antes, só com API externa). Não amplia nada: o
  Landlock por porta continua sendo a barreira do agente.
- [opencode pode não reconectar um MCP remoto se o sidecar reiniciar com o agente rodando] →
  Verificado na implementação (task 6.2) com o opencode 1.19.5 e um LLM falso: com o MCP no
  modo HTTP *stateless* (sem sessão no servidor), a chamada feita com o MCP fora do ar falha
  com `ECONNREFUSED` e a seguinte, com o MCP de volta, funciona sem reiniciar o agente. O
  supervisor não precisa reiniciar o agente.
- [Saída de rede do MCP do BigQuery no sidecar] → Verificado na implementação (task 4.2): o
  sidecar não é confinado por Landlock, a rede Docker dos sistemas (`appaiforge-net`) não é
  interna e o driver Kubernetes não cria NetworkPolicy, então o MCP do BigQuery alcança
  `bigquery.googleapis.com:443` direto, sem passar pelo proxy HTTP(S) do agente. Se um dia a
  rede dos sistemas ficar só com saída pelo proxy, o MCP do BigQuery precisará de
  `HTTPS_PROXY` e da entrada na allow-list.
- [Lote misto: um único `execute_sql` com várias statements] → Classificado pelo pior caso,
  como hoje; sem transação implícita entre statements.
- [Sistemas existentes] → Só mudam no próximo reprovisionamento, que exige a imagem base
  nova. Até lá, continuam com o MCP local somente-leitura.

## Migration Plan

1. Publicar a imagem base nova (gated-mcp HTTP, sidecar, sqlgate, supervisor).
2. Atualizar o portal; o reprovisionamento passa a gerar a configuração remota e o perfil
   com as portas MCP.
3. Reprovisionar os sistemas com agente (qualquer ação que chame `provision_system`, como
   reaplicar as conexões). Os bancos não mudam.
4. Rollback: voltar portal e imagem para a versão anterior e reprovisionar; a configuração
   volta a ser o MCP local somente-leitura.
