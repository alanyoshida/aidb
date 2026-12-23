## ADDED Requirements

### Requirement: Dialeto do classificador
O classificador MUST aceitar o dialeto em que lê o SQL: `postgres`, o padrão, ou `bigquery`. Um dialeto desconhecido MUST valer como o padrão. A auditoria enviada ao portal MUST levar o dialeto, e o portal MUST reclassificar com ele.

#### Scenario: Crase no dialeto padrão
- **WHEN** o classificador recebe um `SELECT` sobre uma tabela com nome entre crases, sem dialeto
- **THEN** classifica como bloqueada, por não interpretar a statement

#### Scenario: Crase no dialeto do BigQuery
- **WHEN** o classificador recebe a mesma consulta com o dialeto `bigquery`
- **THEN** classifica como normal

### Requirement: Carga e exportação em massa
`LOAD DATA`, `EXPORT DATA` e a função `EXTERNAL_QUERY` MUST ser classificados como bloqueados.

#### Scenario: Exportação para armazenamento externo
- **WHEN** chega `EXPORT DATA OPTIONS(uri='gs://…') AS SELECT …`
- **THEN** a classe é bloqueada
