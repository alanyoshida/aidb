## ADDED Requirements

### Requirement: Gate no gateway da app
O gateway do BigQuery MUST classificar, no dialeto do BigQuery, o SQL que a app envia em `jobs.query` e `jobs.insert`, com as mesmas classes do gate dos outros bancos. Em `enforce`, o pedido bloqueado ou confirmável MUST receber 403 no formato de erro da API sem chegar ao Google; em `shadow` MUST passar. Nos dois modos MUST ficar na auditoria.

#### Scenario: DROP pela consulta em enforce
- **WHEN** a app envia `DROP TABLE` em `jobs.query` com o gate em enforce
- **THEN** recebe 403, o Google não é chamado e a recusa fica na auditoria

#### Scenario: Consulta com nome entre crases
- **WHEN** a app envia um `SELECT` com `WHERE id = 1` sobre uma tabela com nome entre crases
- **THEN** o pedido é repassado sem auditoria

#### Scenario: Corpo que não dá para ler
- **WHEN** a app envia a `jobs.query` um corpo que não é JSON, em enforce
- **THEN** recebe 403

### Requirement: Operações da API REST sem SQL
O que a API REST do BigQuery faz sem SQL MUST contar como bloqueado no gateway: jobs de carga, cópia e exportação, consulta com `WRITE_TRUNCATE` numa tabela de destino, upload de arquivo, e criar, alterar ou excluir dataset, tabela, rotina ou modelo. Leitura, `insertAll`, cancelar um job e ler política MUST passar sem auditoria.

#### Scenario: Exclusão de tabela pela API em enforce
- **WHEN** a app envia `DELETE` no caminho de uma tabela
- **THEN** recebe 403 e o Google não é chamado

#### Scenario: Job de carga em sombra
- **WHEN** a app cria um job de carga com o gate em sombra
- **THEN** o pedido é repassado e fica auditado como bloqueado

#### Scenario: Inserção de linhas
- **WHEN** a app chama `insertAll` numa tabela
- **THEN** o pedido é repassado sem auditoria

### Requirement: MCP do BigQuery classifica no dialeto do BigQuery
As ferramentas do MCP de uma conexão BigQuery MUST classificar o SQL no dialeto do BigQuery, aceitando nome entre crases.

#### Scenario: Leitura com crases
- **WHEN** o agente chama `read_query` com um `SELECT` sobre uma tabela com nome entre crases
- **THEN** a consulta é aceita como leitura
