# agent-db-mcp Specification

## Purpose

Define a ferramenta de banco do agente: onde o MCP roda, que operações oferece, como o modo
da conexão limita o que ele executa e a garantia de que é o único caminho do agente até os
bancos do sistema.

## Requirements

### Requirement: MCP de banco servido fora do container do sistema
O portal SHALL servir a ferramenta MCP de cada conexão ativa a partir do sidecar de banco do sistema, por HTTP em loopback, e SHALL configurar o agente para usá-la como MCP remoto. Nenhum processo do MCP de banco SHALL rodar no container do sistema.

#### Scenario: Agente usa o MCP remoto
- **WHEN** um sistema com uma conexão ativa com alias `logistica` é provisionado
- **THEN** a configuração do agente aponta a ferramenta `logistica` para um endpoint HTTP em loopback servido pelo sidecar de banco, e não para um comando local

#### Scenario: Nenhum MCP de banco no container do sistema
- **WHEN** os processos do container do sistema são listados com o agente em execução
- **THEN** nenhum deles é um servidor MCP de banco

#### Scenario: Vale para os dois perfis de agente
- **WHEN** o sistema usa o perfil `claude-code` em vez de `opencode`
- **THEN** a configuração MCP do agente aponta para o mesmo endpoint HTTP do sidecar

### Requirement: MCP é o único caminho do agente até o banco
O agente confinado, e qualquer processo filho dele, SHALL NOT conseguir abrir conexão de rede com o proxy de banco nem com o banco real. O único acesso a dados do agente SHALL ser a ferramenta MCP.

#### Scenario: Script no bash é barrado
- **WHEN** o agente roda no bash um script Python que conecta à porta de origem `agente` do proxy de banco
- **THEN** a conexão falha por permissão negada antes de alcançar o proxy

#### Scenario: Porta da app também é barrada
- **WHEN** o agente tenta conectar à porta de origem `app` do proxy de banco ou à porta do banco real
- **THEN** a conexão falha por permissão negada

#### Scenario: Ferramenta MCP continua funcionando
- **WHEN** o agente chama `list_tables` na ferramenta MCP de uma conexão ativa
- **THEN** recebe a lista de tabelas normalmente

### Requirement: Ferramentas de leitura e escrita no MCP
A ferramenta MCP de cada conexão SHALL oferecer `list_tables`, `describe_table`, `read_query` (só leitura) e `execute_sql` (escrita e DDL). O resultado de `execute_sql` SHALL informar o status da statement e as linhas afetadas, ou o motivo da recusa.

#### Scenario: Agente insere dados
- **WHEN** o agente chama `execute_sql` com `INSERT INTO pedidos (cliente, valor) VALUES ('Ana', 10)` numa conexão `read_write`
- **THEN** a linha é gravada e a ferramenta informa 1 linha afetada

#### Scenario: Agente atualiza por chave
- **WHEN** o agente chama `execute_sql` com `UPDATE pedidos SET valor = 12 WHERE id = 7` numa conexão `read_write`
- **THEN** a linha é atualizada e a ferramenta informa 1 linha afetada

#### Scenario: read_query continua só de leitura
- **WHEN** o agente envia um `INSERT` por `read_query`
- **THEN** a ferramenta recusa e indica que escritas usam `execute_sql`

### Requirement: Escrita do MCP limitada pelo modo da conexão
`execute_sql` SHALL aplicar o modo vigente da conexão: em `read_only` recusa toda escrita; em `read_write` aceita DML escopado e DDL aditiva; em `schema_admin` aceita DML em massa e qualquer DDL. Uma recusa SHALL dizer o modo exigido.

#### Scenario: read_only recusa escrita
- **WHEN** o agente chama `execute_sql` com um `INSERT` numa conexão `read_only`
- **THEN** a ferramenta recusa informando que a conexão é somente-leitura, e nada é gravado

#### Scenario: Agente cria tabela em read_write
- **WHEN** o agente chama `execute_sql` com `CREATE TABLE entregas (id serial primary key, pedido_id int)` numa conexão `read_write`
- **THEN** a tabela é criada

#### Scenario: Agente cria schema e coluna em read_write
- **WHEN** o agente chama `execute_sql` com `CREATE SCHEMA logistica` e depois com `ALTER TABLE pedidos ADD COLUMN prazo date` numa conexão `read_write`
- **THEN** o schema e a coluna são criados

#### Scenario: DROP em read_write indica o modo exigido
- **WHEN** o agente chama `execute_sql` com `DROP TABLE entregas` numa conexão `read_write`
- **THEN** a ferramenta recusa, nada é alterado e a mensagem informa que a statement exige o modo "DDL liberada"

#### Scenario: DELETE em massa em schema_admin
- **WHEN** o agente chama `execute_sql` com `DELETE FROM pedidos` numa conexão `schema_admin`
- **THEN** a statement executa

### Requirement: Agente inicia com o MCP disponível
O container do sistema SHALL iniciar o agente somente depois que os endpoints MCP das conexões ativas aceitarem conexão, ou depois de um tempo limite, registrando quais endpoints não ficaram prontos.

#### Scenario: Sidecar sobe depois do container
- **WHEN** o container do sistema inicia antes do sidecar de banco ficar pronto
- **THEN** o agente só inicia depois que o endpoint MCP aceita conexão, e a ferramenta aparece como conectada

#### Scenario: Sidecar não sobe
- **WHEN** um endpoint MCP não fica pronto dentro do tempo limite
- **THEN** o agente inicia mesmo assim, e o log do container registra o endpoint que não ficou pronto

#### Scenario: Proxy de saída não intercepta o MCP
- **WHEN** o sistema tem conexão de banco ativa e o container tem `HTTP_PROXY` apontando para o proxy de saída
- **THEN** o loopback está em `NO_PROXY`, e o agente alcança o MCP direto, sem passar pelo proxy

### Requirement: Conexões de banco descritas no AGENTS.md
O AGENTS.md materializado no workspace SHALL ter uma seção gerada com as conexões ativas do sistema (alias, tipo, modo e o que o modo permite) e a instrução de acessar os dados apenas pelas ferramentas MCP, sem nunca expor credenciais.

#### Scenario: Sistema com conexão ativa
- **WHEN** o AGENTS.md de um sistema com a conexão `logistica` ativa em `read_write` é materializado
- **THEN** ele lista `logistica`, diz que DML e DDL aditiva são permitidos por `execute_sql` e que o acesso ao banco é só pelas ferramentas MCP

#### Scenario: Sistema sem conexão ativa
- **WHEN** o AGENTS.md de um sistema sem conexão ativa é materializado
- **THEN** a seção informa que não há banco disponível e que o dono precisa ativar uma conexão no portal

### Requirement: Leitura do MCP é leitura pura
`read_query` e a escrita recusada no modo `read_only` SHALL tratar como não leitura qualquer `SELECT` com efeito colateral: escrita em CTE ou subquery, `SELECT … INTO`, trava de linhas (`FOR UPDATE`), funções de sequência (`nextval`, `setval`), funções de sessão (`set_config`, travas consultivas) e as funções bloqueadas pelo gate.

#### Scenario: CTE de escrita por read_query
- **WHEN** o agente envia `WITH d AS (DELETE FROM clientes) SELECT 1` por `read_query`
- **THEN** a ferramenta recusa e nada é executado

#### Scenario: Função com efeito colateral numa conexão read_only
- **WHEN** o agente envia `SELECT pg_terminate_backend(pid) FROM pg_stat_activity` numa conexão `read_only`
- **THEN** a ferramenta recusa

#### Scenario: Consulta comum segue aceita
- **WHEN** o agente envia `WITH r AS (SELECT id FROM clientes) SELECT * FROM r` por `read_query`
- **THEN** a consulta é executada
