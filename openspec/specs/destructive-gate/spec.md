# destructive-gate Specification

## Purpose

Impede operações SQL destrutivas contra os bancos das conexões: o classificador canônico distingue operação normal, confirmável e bloqueada; o agente tem DDL recusado e DML em massa sujeito a aprovação no chat; a app gerada confirma operações em massa na própria interface; toda decisão fica auditada.

## Requirements

### Requirement: Classificação canônica de statements SQL
O portal SHALL classificar statements SQL com parser estrutural (sqlglot) em três classes — `normal` (DML escopado a linhas, ex.: DELETE/UPDATE por chave), `confirmável` (DELETE/UPDATE sem WHERE restritivo, sem LIMIT, ou afetando tabela inteira) e `bloqueada` (DDL: DROP, TRUNCATE, ALTER, CREATE, e múltiplas statements das quais qualquer uma seja bloqueada ou confirmável) — e essa classificação SHALL ser a mesma usada pelo gate do agente e pela app gerada.

#### Scenario: DELETE por PK é normal
- **WHEN** a statement é `DELETE FROM clientes WHERE id = 3`
- **THEN** a classificação é `normal` e não gera pedido de confirmação

#### Scenario: DELETE sem WHERE é confirmável
- **WHEN** a statement é `DELETE FROM clientes`
- **THEN** a classificação é `confirmável`

#### Scenario: DROP é bloqueado mesmo com comentários e CTEs
- **WHEN** a statement é `WITH x AS (SELECT 1) /* limpeza */ DROP TABLE clientes`
- **THEN** a classificação é `bloqueada`, independentemente de comentários, CTEs ou caixa alta/baixa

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

### Requirement: Aprovação no chat com registro
O portal SHALL exibir no chat os pedidos de operação `confirmável` vindos do agente — com o SQL e a conexão de destino — e SHALL permitir que o próprio editor que conduz a sessão aprove ou recuse; cada decisão SHALL ser registrada com autor, SQL, conexão, decisão e timestamp.

#### Scenario: Editor aprova DELETE em massa
- **WHEN** o editor aprova o pedido de `DELETE FROM clientes WHERE cidade = 'São Paulo'`
- **THEN** o harness recebe a aprovação, a statement executa, e a decisão fica registrada com o editor como autor

#### Scenario: Editor recusa e o agente continua
- **WHEN** o editor recusa o pedido
- **THEN** a statement não executa, o agente é notificado da recusa e a sessão continua

### Requirement: Gate na app gerada
Toda app gerada SHALL acessar o banco por meio da camada de acesso a dados do template da plataforma, que classifica toda statement com o classificador canônico: `confirmável` SHALL exigir confirmação explícita na interface (diálogo com a SQL e a contagem estimada de linhas afetadas) antes de executar, e `bloqueada` SHALL ser recusada com mensagem clara.

#### Scenario: App confirma exclusão em massa
- **WHEN** um usuário da app dispara uma operação classificada como `confirmável`
- **THEN** a app exibe diálogo com a SQL e a contagem estimada de linhas e só executa após confirmação

#### Scenario: App recusa DDL
- **WHEN** a app tenta executar uma statement classificada como `bloqueada`
- **THEN** a operação é recusada com mensagem clara e nada é enviado ao banco

### Requirement: Auditoria das decisões do gate
O portal SHALL registrar toda decisão do gate — aprovada, recusada pelo editor, bloqueada automaticamente ou liberada por a conexão estar em modo `schema_admin` — com autor (quando houver), SQL, conexão, classificação e timestamp, e SHALL exibir esse histórico na auditoria do sistema para admins.

#### Scenario: Histórico visível na página do sistema
- **WHEN** um admin abre a auditoria do sistema após uma aprovação e um bloqueio
- **THEN** o histórico do gate lista ambos os eventos com SQL, decisão, autor e data

#### Scenario: DDL liberada fica no histórico
- **WHEN** o agente executa `DROP TABLE clientes_antiga` numa conexão ativa em modo `schema_admin`
- **THEN** o histórico do gate lista a statement com a classificação `bloqueada` e a indicação de que foi liberada pelo modo `schema_admin`

### Requirement: Guidelines e template obrigatórios para apps geradas
As guidelines da plataforma SHALL exigir que toda app gerada use a camada de acesso a dados do template (com o classificador canônico) para qualquer acesso ao banco, e o provisionamento SHALL garantir que a dependência do classificador esteja disponível na app.

#### Scenario: App gerada após a change usa o gate
- **WHEN** o agente gera uma nova app após esta mudança
- **THEN** a app contém a camada do template e operações confirmáveis nela disparam confirmação

### Requirement: Recusa do gate visível no chat
Quando houver uma run ativa do agente, a recusa de `bloqueada` ou `confirmável` SHALL aparecer no chat com a statement e o motivo.

#### Scenario: Recusa de TRUNCATE aparece no chat
- **WHEN** o agente emite `TRUNCATE TABLE clientes` durante uma run ativa e o proxy recusa a statement
- **THEN** o chat mostra a recusa com a statement e o motivo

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

### Requirement: Classificação pela árvore inteira da statement
O classificador SHALL avaliar todos os níveis da statement — CTEs, CTEs aninhadas, subqueries e o corpo de `INSERT … SELECT` — e a classe da statement SHALL ser a pior entre os níveis. Uma statement com escrita em qualquer nível SHALL NOT contar como leitura.

#### Scenario: Exclusão ampla dentro de CTE
- **WHEN** a statement é `WITH d AS (DELETE FROM clientes) SELECT 1`
- **THEN** a classificação é `confirmável` e a statement não é aceita como leitura

#### Scenario: Exclusão por chave dentro de CTE
- **WHEN** a statement é `WITH d AS (DELETE FROM clientes WHERE id = 1 RETURNING *) SELECT * FROM d`
- **THEN** a classificação é `normal`, mas a statement conta como escrita e não é aceita como leitura

#### Scenario: Escrita em subquery do FROM
- **WHEN** a statement é `SELECT * FROM (WITH d AS (DELETE FROM c RETURNING *) SELECT * FROM d) x`
- **THEN** a classificação é `confirmável`

### Requirement: Comentário executável é bloqueado
O classificador SHALL classificar como `bloqueada` qualquer texto que contenha comentário executável do MySQL ou do MariaDB (`/*! … */`, `/*M! … */`), porque o banco executa um conteúdo que o parser descarta.

#### Scenario: WHERE estendido por comentário executável
- **WHEN** a statement é `DELETE FROM clientes WHERE id = 1 /*!50000 OR 1=1 */`
- **THEN** a classificação é `bloqueada` e o motivo cita o comentário executável

#### Scenario: Comentário comum não altera a classe
- **WHEN** a statement é `DELETE FROM clientes WHERE id = 1 -- por chave`
- **THEN** a classificação é `normal`

### Requirement: Statements que alcançam o servidor do banco
O classificador SHALL classificar como `bloqueada`: `COPY` de ou para arquivo ou programa; `SELECT … INTO`; `SET` que altera o servidor, outra conta ou a identidade da sessão; e chamadas a funções que leem ou escrevem arquivo do servidor, agem sobre outros backends ou sobre a configuração, abrem conexão a outro banco ou executam SQL passado como texto.

#### Scenario: COPY para programa
- **WHEN** a statement é `COPY clientes TO PROGRAM '/bin/sh -c id'`
- **THEN** a classificação é `bloqueada`

#### Scenario: Leitura de arquivo do servidor
- **WHEN** a statement é `SELECT pg_read_file('/etc/passwd')`, com ou sem schema e aspas no nome da função
- **THEN** a classificação é `bloqueada`

#### Scenario: SET de sessão continua normal
- **WHEN** a statement é `SET search_path TO public` ou `SET application_name = 'global'`
- **THEN** a classificação é `normal`

#### Scenario: SET fora da sessão
- **WHEN** a statement é `SET GLOBAL max_connections = 10000` ou `SET PASSWORD FOR 'dba'@'%' = 'x'`
- **THEN** a classificação é `bloqueada`

### Requirement: Escritas em massa fora de DELETE e UPDATE
O classificador SHALL classificar como `confirmável`: `COPY … FROM STDIN`, `MERGE` com ramo que altera ou exclui, `INSERT OVERWRITE` e `setval`. `COPY … TO STDOUT` e `MERGE` só com ramo de inserção SHALL ser `normal`.

#### Scenario: MERGE que exclui
- **WHEN** a statement é `MERGE ds.t USING src ON t.id = src.id WHEN MATCHED THEN DELETE`
- **THEN** a classificação é `confirmável`

#### Scenario: Reset do pool continua normal
- **WHEN** o driver envia `SELECT pg_advisory_unlock_all(); CLOSE ALL; UNLISTEN *; RESET ALL;`
- **THEN** a classificação é `normal` e o lote não conta como escrita

### Requirement: Comando de bash com vários trechos de SQL
Quando um comando de bash do agente traz mais de um trecho de SQL, o gate MUST classificar todos e aplicar a pior classe entre eles.

#### Scenario: Leitura na frente de uma DDL
- **WHEN** o agente pede `psql -c "SELECT 1" && psql -c "DROP TABLE clientes"`
- **THEN** o pedido é classificado como bloqueado

#### Scenario: Só leituras
- **WHEN** o agente pede `psql -c "SELECT 1" -c "SELECT 2"`
- **THEN** o pedido é classificado como normal

### Requirement: Quem decide um pedido precisa ter acesso na hora
Aprovar ou recusar um pedido confirmável e interromper uma execução MUST conferir, no momento da ação, que o usuário está ativo, pode conversar com o agente e acessa o sistema da execução. Sem isso a ação MUST ser recusada e o pedido MUST continuar pendente.

#### Scenario: Usuário desativado com a tela aberta
- **WHEN** um editor desativado clica em aprovar numa tela aberta antes da desativação
- **THEN** a aprovação é recusada e nada é gravado como decisão

#### Scenario: Usuário de outro sistema
- **WHEN** um editor sem acesso ao sistema tenta decidir um pedido dele
- **THEN** a decisão é recusada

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
