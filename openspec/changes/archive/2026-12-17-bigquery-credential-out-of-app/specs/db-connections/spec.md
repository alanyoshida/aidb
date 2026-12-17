# Spec Delta

## MODIFIED Requirements

### Requirement: App gerada recebe credenciais de banco conforme tipo
O portal SHALL gerar a variável de ambiente `DATABASE_URL_<ALIAS>`, a partir do alias da conexão ativa no sistema, com o scheme correto para o tipo da conexão (`postgresql://` para PostgreSQL, `mysql://` para MySQL, `bigquery://` para BigQuery). Nenhum tipo SHALL levar credencial na URL: PostgreSQL e MySQL apontam para o proxy de banco, e BigQuery é acompanhado de `BIGQUERY_ENDPOINT_<ALIAS>` com o endereço do gateway local.

#### Scenario: App recebe URL com scheme mysql
- **WHEN** a app gerada inicia no container de um sistema com uma conexão MySQL ativa
- **THEN** recebe `DATABASE_URL_<ALIAS>=mysql://...` nas variáveis de ambiente

#### Scenario: App recebe URL com scheme bigquery
- **WHEN** a app gerada inicia no container de um sistema com uma conexão BigQuery ativa
- **THEN** recebe `DATABASE_URL_<ALIAS>=bigquery://<project>/<dataset>?user_supplied_client=True`, sem `credentials_base64`, e `BIGQUERY_ENDPOINT_<ALIAS>` com o endereço do gateway

#### Scenario: Mesma conexão com aliases diferentes
- **WHEN** a mesma conexão do catálogo está ativa no sistema X com o alias `vendas` e no sistema Y com o alias `erp`
- **THEN** a app de X recebe `DATABASE_URL_VENDAS` e a app de Y recebe `DATABASE_URL_ERP`
