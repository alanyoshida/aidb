# db-gate-proxy Specification

## Purpose
Move o gate de operações destrutivas para o data plane: um proxy por sistema intercepta toda conexão a banco cadastrado no wire protocol, guarda as credenciais reais fora do container do agente e aplica a classificação canônica independente de como a SQL foi emitida.

## Requirements

### Requirement: Credenciais de banco fora do container do sistema
O provisionamento SHALL entregar as credenciais reais das conexões apenas ao sidecar de gate de banco do sistema, e o container do sistema SHALL receber somente DSNs sem usuário nem senha apontando para portas do proxy em loopback, na variável de ambiente da app gerada. A configuração do agente SHALL conter apenas o endereço HTTP do MCP servido pelo sidecar.

#### Scenario: Ambiente do container não contém credencial de banco
- **WHEN** o ambiente de um container de sistema com conexões Postgres ou MySQL ativas é inspecionado
- **THEN** as variáveis `DATABASE_URL_*` dessas conexões contêm somente DSNs de loopback sem usuário nem senha

#### Scenario: Credencial não aparece na linha de comando do MCP
- **WHEN** a configuração MCP do agente e os processos do container do sistema são inspecionados
- **THEN** cada ferramenta de banco aponta para um endereço HTTP em loopback, sem DSN, usuário ou senha, e nenhum processo do container carrega usuário ou senha de conexão nos argumentos

### Requirement: Proxy injeta a credencial na conexão upstream
O proxy SHALL autenticar a conexão ao banco real usando a credencial guardada nele, sem que o cliente (agente ou app gerada) precise conhecê-la.

#### Scenario: Cliente sem senha executa consulta
- **WHEN** o agente ou a app gerada abre uma conexão ao proxy sem fornecer senha
- **THEN** o proxy completa a autenticação com o banco real e a consulta executa normalmente

### Requirement: Gate sobre toda statement do wire protocol
O proxy SHALL classificar cada statement que atravessa a conexão com o classificador canônico e repassar as `normal`. As `bloqueada` e `confirmável` SHALL ser recusadas na hora, com erro de protocolo ao cliente, sem tocar o banco e sem esperar decisão humana (ADR 0023), salvo quando chegam pelo listener de origem agente de uma conexão ativa em modo `schema_admin`, que SHALL repassá-las.

#### Scenario: DELETE em massa via arquivo é recusado direto, sem pedir decisão
- **WHEN** o agente grava um arquivo `.sql` contendo `DELETE FROM clientes` e executa `psql -f arquivo.sql` apontando para o DSN de loopback de uma conexão que não está em modo `schema_admin`
- **THEN** o proxy classifica a statement como confirmável e a recusa na hora — o cliente recebe erro de protocolo, o banco não é tocado e nenhuma decisão humana é solicitada

#### Scenario: DDL recusada por qualquer caminho
- **WHEN** uma statement `DROP TABLE` chega por qualquer cliente (MCP, psql, script Python, app gerada) de uma conexão que não está em modo `schema_admin`
- **THEN** o proxy recusa a statement com erro de protocolo e o banco não é tocado

#### Scenario: Listener do agente repassa DDL em schema_admin
- **WHEN** uma statement `DROP TABLE` chega pelo listener de origem agente de uma conexão ativa em modo `schema_admin`
- **THEN** o proxy repassa a statement ao banco e registra a decisão como liberada

#### Scenario: Listener da app recusa DDL em schema_admin
- **WHEN** uma statement `DROP TABLE` chega pelo listener de origem app de uma conexão ativa em modo `schema_admin`
- **THEN** o proxy recusa a statement com erro de protocolo e o banco não é tocado

#### Scenario: Modo ausente equivale a read_write
- **WHEN** o proxy recebe a configuração de uma conexão sem indicação de modo
- **THEN** trata a conexão como `read_write` e recusa statements `bloqueada` e `confirmável` nas duas origens

### Requirement: Gate independente do protocolo de permissão do agente
O gate do proxy SHALL funcionar para qualquer cliente que fale o wire protocol do banco, sem depender do harness do agente nem de um protocolo de permissão.

#### Scenario: Agente sem protocolo de permissão continua protegido
- **WHEN** um cliente que não emite pedidos de permissão (ex.: um `psql` ou script direto) envia uma statement bloqueada ou confirmável
- **THEN** o proxy aplica a mesma decisão do gate

### Requirement: Atribuição de origem na decisão do gate
O proxy SHALL distinguir a origem da conexão (agente vs app gerada) por listeners separados e SHALL propagar essa origem ao registro da decisão do gate.

#### Scenario: Decisão da app gerada registra a origem correta
- **WHEN** uma statement confirmável vem do listener da app gerada
- **THEN** a decisão registrada carrega a origem da app, distinguível das decisões originadas no agente

### Requirement: Modo sombra antes do enforcing
O proxy SHALL suportar um modo sombra em que classifica e audita cada statement mas deixa tudo executar, e um modo enforcing que aplica as decisões do gate, com o modo selecionável por configuração.

#### Scenario: Sombra audita sem bloquear
- **WHEN** o proxy está em modo sombra e recebe `DELETE FROM clientes`
- **THEN** a statement executa no banco e a classificação confirmável fica registrada

#### Scenario: Enforcing recusa a mesma statement direto
- **WHEN** o proxy está em modo enforcing e recebe a mesma statement
- **THEN** a statement é recusada na hora, sem segurar a execução nem pedir decisão de ninguém

### Requirement: Listener do agente aceita DDL aditiva em read_write
O listener de origem `agente` de uma conexão ativa em modo `read_write` SHALL repassar ao banco a DDL aditiva (capability `destructive-gate`) e registrar a decisão como liberada. O listener de origem `app` SHALL continuar recusando-a.

#### Scenario: CREATE TABLE pelo listener do agente
- **WHEN** `CREATE TABLE entregas (id int)` chega pelo listener de origem `agente` de uma conexão em `read_write`
- **THEN** o proxy repassa a statement ao banco e registra a decisão como liberada

#### Scenario: CREATE TABLE pelo listener da app
- **WHEN** `CREATE TABLE entregas (id int)` chega pelo listener de origem `app` de uma conexão em `read_write`
- **THEN** o proxy recusa com erro de protocolo e o banco não é tocado

### Requirement: Listener do agente aplica read_only
O listener de origem `agente` de uma conexão ativa em modo `read_only` SHALL repassar apenas statements de leitura e SHALL recusar qualquer outra com erro de protocolo, inclusive em modo sombra.

#### Scenario: INSERT em read_only
- **WHEN** `INSERT INTO clientes (nome) VALUES ('Ana')` chega pelo listener de origem `agente` de uma conexão em `read_only`
- **THEN** o proxy recusa com erro de protocolo e o banco não é tocado

#### Scenario: SELECT em read_only
- **WHEN** `SELECT * FROM clientes` chega pelo listener de origem `agente` de uma conexão em `read_only`
- **THEN** o proxy repassa a statement e o resultado chega ao cliente

### Requirement: Chamada de função pelo protocolo não desvia do gate
O proxy do Postgres MUST recusar em modo enforce a mensagem de chamada de função do protocolo (fastpath), sem repassá-la ao banco, e MUST registrar a recusa na auditoria. Em modo sombra MUST repassar e auditar. A conexão MUST continuar utilizável depois da recusa.

#### Scenario: Fastpath em enforce
- **WHEN** um cliente envia uma chamada de função pelo protocolo com o gate em enforce
- **THEN** recebe um erro, o banco não recebe a mensagem e a próxima consulta na mesma conexão funciona
