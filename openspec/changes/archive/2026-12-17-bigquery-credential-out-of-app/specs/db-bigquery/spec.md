# Spec Delta

## ADDED Requirements

### Requirement: Credencial do BigQuery fora do container do sistema
O portal SHALL manter a chave da Service Account de cada conexão BigQuery só no sidecar de banco do sistema. Nenhuma variável de ambiente, arquivo de configuração ou argumento de processo do container do sistema SHALL conter a chave, nem parte dela.

#### Scenario: Ambiente da app sem a chave
- **WHEN** um sistema com uma conexão BigQuery ativa é provisionado
- **THEN** nenhuma variável de ambiente do container do sistema contém `credentials_base64`, a chave privada da Service Account ou o JSON dela

#### Scenario: Agente não obtém a chave pelo processo da app
- **WHEN** o agente lê o ambiente do processo da app gerada pelo `/proc`
- **THEN** encontra apenas o endereço local do gateway e a URL sem credencial

### Requirement: Provisão à app gerada por gateway local
O portal SHALL disponibilizar cada conexão BigQuery ativa à app gerada por um gateway HTTP em loopback servido pelo sidecar de banco, que repassa a API REST do BigQuery acrescentando a autorização da Service Account. A app SHALL receber `DATABASE_URL_<ALIAS>=bigquery://<project>/<dataset>?user_supplied_client=True` e `BIGQUERY_ENDPOINT_<ALIAS>` com o endereço do gateway, e SHALL conseguir consultar o dataset sem possuir credencial.

#### Scenario: App consulta o dataset pelo gateway
- **WHEN** a app gerada, usando o helper canônico de BigQuery, executa `SELECT` numa tabela do dataset de uma conexão ativa
- **THEN** a consulta chega ao BigQuery autorizada pela Service Account da conexão e o resultado volta à app

#### Scenario: Requisição com credencial da app é ignorada
- **WHEN** uma requisição ao gateway chega com cabeçalho `Authorization` próprio
- **THEN** o gateway descarta esse cabeçalho e usa só a autorização da Service Account da conexão

#### Scenario: Agente não alcança o gateway
- **WHEN** o agente confinado tenta conectar na porta do gateway do BigQuery
- **THEN** a conexão é negada, e o acesso do agente ao BigQuery continua só pelo MCP

### Requirement: Gateway restrito ao projeto da conexão
O gateway do BigQuery SHALL repassar apenas requisições da API REST v2 do BigQuery (incluindo upload) cujo caminho se refere ao projeto da conexão, e SHALL recusar qualquer outra com erro HTTP 403 e o motivo, sem repassá-la.

#### Scenario: Outro projeto é recusado
- **WHEN** a app pede ao gateway uma consulta no projeto `outro-projeto`, diferente do projeto da conexão
- **THEN** o gateway responde 403 sem chamar o BigQuery

#### Scenario: Outra API do Google é recusada
- **WHEN** a app pede ao gateway um caminho fora da API do BigQuery, como `/storage/v1/b`
- **THEN** o gateway responde 403 sem chamar nenhum serviço

### Requirement: Somente leitura vale para a app no BigQuery
Numa conexão BigQuery em `read_only`, o gateway SHALL obter a autorização com escopo somente-leitura, de modo que toda escrita da app seja recusada pelo BigQuery. Em `read_write`, SHALL usar o escopo completo do BigQuery.

#### Scenario: Escrita da app recusada em read_only
- **WHEN** a app executa `INSERT` pelo gateway numa conexão BigQuery em `read_only`
- **THEN** a escrita é recusada e a app recebe o erro de permissão

#### Scenario: Leitura da app em read_only
- **WHEN** a app executa `SELECT` pelo gateway numa conexão BigQuery em `read_only`
- **THEN** a consulta executa normalmente

## REMOVED Requirements

### Requirement: Provisão à app gerada via DATABASE_URL com credentials_base64
**Reason**: Entregava a chave da Service Account ao container do sistema, onde o agente consegue lê-la pelo `/proc` da app.
**Migration**: A app passa a usar o gateway local (requisito "Provisão à app gerada por gateway local") pelo helper canônico de BigQuery. Apps geradas antes desta mudança são migradas pelo agente na próxima edição.
