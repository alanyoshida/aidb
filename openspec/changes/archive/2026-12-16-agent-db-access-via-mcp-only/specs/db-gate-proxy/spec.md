# Spec Delta

## MODIFIED Requirements

### Requirement: Credenciais de banco fora do container do sistema
O provisionamento SHALL entregar as credenciais reais das conexões apenas ao sidecar de gate de banco do sistema, e o container do sistema SHALL receber somente DSNs sem usuário nem senha apontando para portas do proxy em loopback, na variável de ambiente da app gerada. A configuração do agente SHALL conter apenas o endereço HTTP do MCP servido pelo sidecar.

#### Scenario: Ambiente do container não contém credencial de banco
- **WHEN** o ambiente de um container de sistema com conexões Postgres ou MySQL ativas é inspecionado
- **THEN** as variáveis `DATABASE_URL_*` dessas conexões contêm somente DSNs de loopback sem usuário nem senha

#### Scenario: Credencial não aparece na linha de comando do MCP
- **WHEN** a configuração MCP do agente e os processos do container do sistema são inspecionados
- **THEN** cada ferramenta de banco aponta para um endereço HTTP em loopback, sem DSN, usuário ou senha, e nenhum processo do container carrega usuário ou senha de conexão nos argumentos

## ADDED Requirements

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
