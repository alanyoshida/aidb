# Spec Delta

## MODIFIED Requirements

### Requirement: Gate do agente sobre SQL destrutivo
O portal SHALL interceptar no data plane toda conexão a um banco cadastrado e classificar cada statement com o classificador canônico, independente de como a SQL foi emitida. `normal` SHALL ser liberada; `bloqueada` e `confirmável` SHALL ser recusadas na hora, sem intervenção humana, exceto as do agente numa conexão em `schema_admin` e a DDL aditiva do agente numa conexão em `read_write`, que SHALL ser executadas. Escrita do agente numa conexão em `read_only` SHALL ser recusada.

#### Scenario: Agente pede TRUNCATE e é recusado automaticamente
- **WHEN** uma conexão do container do sistema, ativa em modo `read_only` ou `read_write`, emite `TRUNCATE TABLE clientes`, por qualquer cliente (MCP ou app)
- **THEN** o proxy recusa a statement, o cliente recebe um erro de protocolo e a operação não executa

#### Scenario: Agente pede DELETE em massa e o editor decide
- **WHEN** o agente executa `DELETE FROM clientes WHERE cidade = 'São Paulo'` (sem escopo de linha) numa conexão que não está em modo `schema_admin`
- **THEN** o proxy recusa a statement na hora (mesmo tratamento de uma DDL), o cliente recebe um erro de protocolo, a operação não executa, e o chat mostra a recusa com a statement e o motivo — ninguém decide por ela (revisão ADR 0023: nenhum editor aprova ou recusa mais este caso)

#### Scenario: SQL escondido em arquivo não contorna o gate
- **WHEN** o agente grava um arquivo `.sql` com uma statement destrutiva e envia o conteúdo dele pela ferramenta MCP
- **THEN** o proxy classifica e aplica a decisão do gate da mesma forma que classificaria a statement digitada diretamente

#### Scenario: Agente reestrutura tabelas em schema_admin
- **WHEN** o agente executa `DROP TABLE clientes_antiga` e `ALTER TABLE clientes ADD COLUMN cpf text` numa conexão ativa em modo `schema_admin`
- **THEN** as duas statements executam no banco

#### Scenario: DELETE em massa em schema_admin
- **WHEN** o agente executa `DELETE FROM clientes` numa conexão ativa em modo `schema_admin`
- **THEN** a statement executa no banco

#### Scenario: App continua sem DDL em schema_admin
- **WHEN** a app gerada emite `DROP TABLE clientes` numa conexão ativa em modo `schema_admin`
- **THEN** a statement é recusada, como em qualquer outro modo

#### Scenario: Rebaixamento volta a recusar
- **WHEN** a conexão deixa o modo `schema_admin` e o agente emite `DROP TABLE clientes`
- **THEN** a statement é recusada

#### Scenario: Agente cria tabela em read_write
- **WHEN** o agente emite `CREATE TABLE entregas (id serial primary key)` numa conexão ativa em modo `read_write`
- **THEN** a statement executa no banco

#### Scenario: App continua sem DDL aditiva em read_write
- **WHEN** a app gerada emite `CREATE TABLE entregas (id serial primary key)` numa conexão ativa em modo `read_write`
- **THEN** a statement é recusada

#### Scenario: Agente não escreve em read_only
- **WHEN** o agente emite `INSERT INTO clientes (nome) VALUES ('Ana')` numa conexão ativa em modo `read_only`
- **THEN** a statement é recusada e nada é gravado

## ADDED Requirements

### Requirement: Comando não modelado pelo parser
O classificador SHALL tratar uma statement que o parser não modela (recaída em comando genérico) conforme a palavra inicial: DDL (`ALTER`, `CREATE`, `DROP`, `TRUNCATE`, `RENAME`, `GRANT`, `REVOKE`, `COMMENT`) SHALL ser `bloqueada` como DDL; `SET`, `SHOW`, `RESET`, `DESCRIBE`, `USE` e `EXPLAIN` sem `ANALYZE` SHALL ser `normal`; `EXPLAIN ANALYZE` SHALL receber a classe da statement que executa; qualquer outro comando SHALL ser `bloqueada`. Vale para o agente e para a app gerada.

#### Scenario: DDL de MySQL não modelada é bloqueada
- **WHEN** a statement é `ALTER TABLE pedidos MODIFY COLUMN valor BIGINT` ou `CREATE TABLE \`p\` (id INT)`
- **THEN** ela é `bloqueada` como DDL, e em `read_write` é recusada nos listeners do agente e da app

#### Scenario: Procedimento e statement preparada são bloqueados
- **WHEN** a statement é `CALL limpa()`, `PREPARE s AS DELETE FROM p` ou `EXECUTE s`
- **THEN** ela é `bloqueada`

#### Scenario: EXPLAIN ANALYZE vale a statement executada
- **WHEN** a statement é `EXPLAIN ANALYZE DELETE FROM pedidos`
- **THEN** ela é `confirmável`, como o `DELETE` sem `WHERE`

#### Scenario: Comandos de sessão dos drivers seguem normais
- **WHEN** a statement é `SET NAMES utf8mb4`, `SHOW VARIABLES LIKE 'sql_mode'`, `RESET ALL` ou `EXPLAIN SELECT 1`
- **THEN** ela é `normal`

### Requirement: DDL aditiva
O portal SHALL tratar como DDL aditiva apenas `CREATE TABLE` (inclusive `CREATE TABLE … AS SELECT`), `CREATE SCHEMA`, `CREATE INDEX`, `CREATE VIEW`, `CREATE SEQUENCE` e `ALTER TABLE … ADD COLUMN`, sem `OR REPLACE`. Um lote SHALL ser aditivo só se toda statement dele for aditiva ou `normal`.

#### Scenario: CREATE TABLE é aditiva
- **WHEN** a statement é `CREATE TABLE entregas (id int)`
- **THEN** ela é DDL aditiva

#### Scenario: ADD COLUMN é aditiva
- **WHEN** a statement é `ALTER TABLE pedidos ADD COLUMN prazo date`
- **THEN** ela é DDL aditiva

#### Scenario: Alterar ou remover coluna não é aditiva
- **WHEN** a statement é `ALTER TABLE pedidos DROP COLUMN prazo` ou `ALTER TABLE pedidos ALTER COLUMN valor TYPE text`
- **THEN** ela não é DDL aditiva

#### Scenario: CREATE OR REPLACE não é aditiva
- **WHEN** a statement é `CREATE OR REPLACE VIEW v AS SELECT 1`
- **THEN** ela não é DDL aditiva

#### Scenario: Lote com DROP não é aditivo
- **WHEN** o lote é `CREATE TABLE a (id int); DROP TABLE b`
- **THEN** o lote não é DDL aditiva

#### Scenario: Outras criações não são aditivas
- **WHEN** a statement é `CREATE FUNCTION`, `CREATE TRIGGER`, `CREATE EXTENSION`, `CREATE ROLE` ou `CREATE DATABASE`
- **THEN** ela não é DDL aditiva
