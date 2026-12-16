# Spec Delta

## MODIFIED Requirements

### Requirement: Provisão ao agente como ferramenta MCP de leitura

O portal SHALL disponibilizar uma conexão BigQuery ao agente como ferramenta MCP servida pelo sidecar de banco do sistema, com as mesmas operações de conexões SQL: `list_tables`, `describe_table`, `read_query` e `execute_sql`. A escrita SHALL seguir o modo da conexão: `read_only` recusa toda escrita; `read_write` aceita DML escopado e DDL aditiva. A credencial SHALL ficar só no sidecar, nunca na configuração do agente.

#### Scenario: Agente lista tabelas de um dataset BigQuery
- **WHEN** o agente invoca `list_tables` em uma conexão BigQuery
- **THEN** recebe a lista de tabelas do dataset cadastrado

#### Scenario: Escrita recusada via MCP
- **WHEN** o agente tenta executar INSERT ou UPDATE via `read_query`
- **THEN** a ferramenta recusa com mensagem de gate (apenas leitura é permitida em `read_query`) e indica que escritas usam `execute_sql`

#### Scenario: Escrita em BigQuery read_write
- **WHEN** o agente executa `INSERT INTO pedidos (id, valor) VALUES (1, 10)` via `execute_sql` numa conexão BigQuery em `read_write`
- **THEN** a linha é gravada no dataset

#### Scenario: Escrita recusada em BigQuery read_only
- **WHEN** o agente executa um `INSERT` via `execute_sql` numa conexão BigQuery em `read_only`
- **THEN** a ferramenta recusa informando que a conexão é somente-leitura

#### Scenario: DDL destrutiva recusada em BigQuery
- **WHEN** o agente executa `DROP TABLE pedidos` via `execute_sql` numa conexão BigQuery em `read_write`
- **THEN** a ferramenta recusa, e nada é alterado no dataset

#### Scenario: Credencial fora da configuração do agente
- **WHEN** a configuração MCP do agente de um sistema com conexão BigQuery ativa é inspecionada
- **THEN** ela contém só o endereço HTTP do MCP no sidecar, sem a chave da service account
