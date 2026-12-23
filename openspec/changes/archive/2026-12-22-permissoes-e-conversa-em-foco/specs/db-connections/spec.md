# Spec Delta

## MODIFIED Requirements

### Requirement: Estado de saúde visível na interface
O portal SHALL exibir o estado de saúde de cada conexão no catálogo e, para as conexões autorizadas, na página do sistema, com indicação visual distinta para cada estado.

#### Scenario: Badge saudável
- **WHEN** um editor abre a tela de um sistema do qual é dono
- **THEN** cada conexão autorizada exibe um indicador de estado que reflete o último resultado da verificação

#### Scenario: Conexão nunca verificada
- **WHEN** uma conexão foi cadastrada mas ainda não passou pelo ciclo de verificação
- **THEN** seu estado aparece como desconhecido, não como erro

#### Scenario: Estado no catálogo
- **WHEN** um DB Manager abre o catálogo
- **THEN** cada conexão exibe o indicador de estado de saúde

### Requirement: Descrição da conexão no catálogo
O portal SHALL permitir que quem gere o catálogo informe uma descrição textual ao cadastrar ou editar uma conexão, exibida a quem gere o catálogo e aos donos dos sistemas autorizados. O modo de acesso não é atributo da conexão: é definido por sistema, conforme a capability `db-connection-access`.

#### Scenario: Descrição visível ao dono
- **WHEN** um DB Manager cadastra uma conexão com descrição e a autoriza para o sistema X
- **THEN** o painel de bancos de X exibe a descrição junto do nome

#### Scenario: Cadastro sem descrição
- **WHEN** um DB Manager cadastra uma conexão sem preencher a descrição
- **THEN** a conexão é salva sem descrição

### Requirement: Dados da conexão restritos a quem gere o catálogo
O portal SHALL exibir a quem gerencia um sistema, para cada conexão autorizada, somente nome, descrição, tipo, estado de saúde, alias e modo de acesso. Host, porta, nome do banco, usuário e identificador da credencial SHALL ser visíveis apenas a quem gere o catálogo.

#### Scenario: Dono não vê o endereço do banco
- **WHEN** o dono do sistema X abre a tela do sistema
- **THEN** nenhuma conexão exibe host, porta, nome do banco ou usuário

#### Scenario: DB Manager vê o endereço
- **WHEN** um DB Manager abre uma conexão no catálogo
- **THEN** vê host, porta, nome do banco e usuário, sem a senha

#### Scenario: Dono não vê o catálogo
- **WHEN** um editor que não é DB Manager nem admin tenta abrir o catálogo de conexões
- **THEN** o portal recusa o acesso, e ele só vê as conexões autorizadas para os próprios sistemas
