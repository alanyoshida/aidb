# db-bigquery Specification

## Purpose

Define o comportamento observável de conexões BigQuery no portal AIDB: como a credencial é fornecida, validada, protegida e entregue ao agente e à app gerada, diferenciando-se das conexões TCP (Postgres/MySQL) por usar Service Account JSON como credencial e project/dataset como localização.

## Requirements

### Requirement: Service Account JSON protegido como credencial sensível

O portal SHALL armazenar o Service Account JSON cifrado em repouso e nunca retorná-lo na interface, em logs ou em eventos do agente; apenas o service account email é exibido, e somente a quem gere o catálogo.

#### Scenario: Edição não revela o JSON
- **WHEN** um DB Manager abre uma conexão BigQuery do catálogo para edição
- **THEN** o campo de Service Account JSON não retorna o conteúdo salvo

#### Scenario: Dono não vê o service account email
- **WHEN** o dono de um sistema abre a tela do sistema com uma conexão BigQuery autorizada
- **THEN** a conexão não exibe o service account email, o project ID nem o dataset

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

### Requirement: Modos de acesso disponíveis para BigQuery
O portal SHALL limitar o modo de acesso das autorizações de conexões BigQuery a `read_only` e `read_write`, e SHALL NOT oferecer `schema_admin` para elas.

#### Scenario: schema_admin indisponível
- **WHEN** um DB Manager define o modo da autorização de uma conexão BigQuery
- **THEN** as opções são `read_only` e `read_write`, sem `schema_admin`

#### Scenario: Tentativa direta é recusada
- **WHEN** alguém tenta gravar o modo `schema_admin` numa autorização de conexão BigQuery
- **THEN** o portal recusa informando que o modo não se aplica a BigQuery

### Requirement: Aviso de rotação de chave ao revogar BigQuery
Ao revogar a autorização de uma conexão BigQuery ativa, ou excluí-la do catálogo com autorizações ativas, o portal SHALL cessar a entrega da credencial ao sistema na hora e SHALL avisar quem executou a ação de que uma chave já entregue à app só é invalidada de vez ao ser rotacionada no GCP.

#### Scenario: Revogação com aviso
- **WHEN** um DB Manager revoga a autorização de uma conexão BigQuery ativa no sistema X
- **THEN** a app e o agente de X deixam de receber a credencial, e o DB Manager vê o aviso de que a chave da Service Account precisa ser rotacionada no GCP para invalidar cópias já lidas

#### Scenario: Revogação de conexão nunca ativada
- **WHEN** um DB Manager revoga a autorização de uma conexão BigQuery que nunca foi ativada no sistema
- **THEN** o portal não exibe o aviso de rotação

### Requirement: Cadastro de conexão BigQuery no catálogo

O portal SHALL permitir que quem gere o catálogo cadastre uma conexão BigQuery informando nome, GCP project ID, dataset e Service Account JSON; o campo de senha convencional NÃO é exibido para conexões BigQuery.

#### Scenario: DB Manager cadastra conexão BigQuery com credencial válida
- **WHEN** um DB Manager informa project ID, dataset e um Service Account JSON com acesso ao dataset
- **THEN** o portal confirma o cadastro após teste bem-sucedido
- **AND** exibe o service account email (extraído do JSON) como identificador da credencial

#### Scenario: Service Account JSON inválido é recusado
- **WHEN** um DB Manager informa um JSON malformado ou sem permissão no dataset
- **THEN** o portal recusa o cadastro informando que o teste de conexão falhou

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
