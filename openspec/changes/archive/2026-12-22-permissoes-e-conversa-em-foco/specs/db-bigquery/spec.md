# Spec Delta

## MODIFIED Requirements

### Requirement: Service Account JSON protegido como credencial sensível

O portal SHALL armazenar o Service Account JSON cifrado em repouso e nunca retorná-lo na interface, em logs ou em eventos do agente; apenas o service account email é exibido, e somente a quem gere o catálogo.

#### Scenario: Edição não revela o JSON
- **WHEN** um DB Manager abre uma conexão BigQuery do catálogo para edição
- **THEN** o campo de Service Account JSON não retorna o conteúdo salvo

#### Scenario: Dono não vê o service account email
- **WHEN** o dono de um sistema abre a tela do sistema com uma conexão BigQuery autorizada
- **THEN** a conexão não exibe o service account email, o project ID nem o dataset

### Requirement: Modos de acesso disponíveis para BigQuery
O portal SHALL limitar o modo de acesso das autorizações de conexões BigQuery a `read_only` e `read_write`, e SHALL NOT oferecer `schema_admin` para elas.

#### Scenario: schema_admin indisponível
- **WHEN** um DB Manager define o modo da autorização de uma conexão BigQuery
- **THEN** as opções são `read_only` e `read_write`, sem `schema_admin`

#### Scenario: Tentativa direta é recusada
- **WHEN** alguém tenta gravar o modo `schema_admin` numa autorização de conexão BigQuery
- **THEN** o portal recusa informando que o modo não se aplica a BigQuery
