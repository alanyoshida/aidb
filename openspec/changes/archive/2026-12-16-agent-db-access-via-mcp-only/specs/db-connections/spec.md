# Spec Delta

## MODIFIED Requirements

### Requirement: Provisão da conexão ao agente e à app
O portal SHALL disponibilizar cada conexão ativa de um sistema ao agente como ferramenta de acesso ao banco (MCP remoto servido pelo sidecar de banco, com leitura e escrita conforme o modo) e à app gerada como credencial de ambiente, identificada pelo alias escolhido na ativação. Conexões do catálogo não autorizadas para o sistema, ou autorizadas e não ativadas, SHALL NOT ser entregues.

#### Scenario: Agente inspeciona o banco
- **WHEN** um editor pede ao agente do sistema que analise as tabelas de uma conexão ativa
- **THEN** o agente consegue listar e descrever o schema usando essa conexão

#### Scenario: Agente gera dados no banco
- **WHEN** um editor pede ao agente que insira dados de exemplo numa conexão ativa em `read_write`
- **THEN** o agente grava os dados pela ferramenta MCP da conexão

#### Scenario: App gerada conecta ao banco
- **WHEN** a app gerada inicia no container do sistema
- **THEN** recebe as credenciais das conexões ativas do sistema por variáveis de ambiente

#### Scenario: Ferramenta do agente leva o alias
- **WHEN** o dono ativa uma conexão do catálogo com o alias `vendas`
- **THEN** a ferramenta de acesso ao banco entregue ao agente é identificada por `vendas`, não pelo nome da conexão no catálogo

#### Scenario: Conexão não ativada não é entregue
- **WHEN** uma conexão está autorizada para o sistema mas não foi ativada
- **THEN** o agente não tem ferramenta para ela e a app não recebe variável de ambiente correspondente

### Requirement: Agente acessa bancos MySQL via MCP
O portal SHALL disponibilizar conexões MySQL ao agente com as mesmas ferramentas disponíveis para PostgreSQL (listar tabelas, descrever tabela, consulta de leitura e execução de escrita), com o mesmo gate e as mesmas regras de modo.

#### Scenario: Agente inspeciona tabelas de banco MySQL
- **WHEN** um editor pede ao agente que analise as tabelas de uma conexão MySQL cadastrada
- **THEN** o agente consegue listar e descrever o schema usando essa conexão

#### Scenario: Escrita em MySQL via MCP
- **WHEN** o agente executa um `INSERT` pela ferramenta de escrita numa conexão MySQL ativa em `read_write`
- **THEN** a linha é gravada, da mesma forma que em conexões PostgreSQL

#### Scenario: Escrita bloqueada em MySQL via MCP
- **WHEN** o agente executa `DROP TABLE` numa conexão MySQL ativa em `read_write`
- **THEN** a operação é recusada pelo gate, da mesma forma que em conexões PostgreSQL

### Requirement: Contexto da conexão exposto ao agente
O portal SHALL incluir a descrição da conexão e o modo de acesso vigente no sistema na configuração entregue ao agente e na seção de conexões do AGENTS.md, de forma que o agente receba esse contexto sem instrução manual do editor.

#### Scenario: Agente recebe contexto da conexão
- **WHEN** o agente inicia uma sessão em um sistema com conexões ativas que possuem descrição cadastrada
- **THEN** as ferramentas MCP correspondentes exibem a descrição como parte do seu nome ou documentação

#### Scenario: Agente sabe que a DDL está liberada
- **WHEN** o agente inicia uma sessão em um sistema com uma conexão ativa em `schema_admin`
- **THEN** a ferramenta correspondente indica que alterações de estrutura estão liberadas naquela conexão

#### Scenario: Agente sabe que a conexão é somente-leitura
- **WHEN** o agente inicia uma sessão em um sistema com uma conexão ativa em `read_only`
- **THEN** a ferramenta correspondente indica que a conexão é somente-leitura

#### Scenario: AGENTS.md lista as conexões
- **WHEN** o AGENTS.md de um sistema com conexões ativas é materializado
- **THEN** ele traz o alias, o tipo e o modo de cada conexão ativa, sem credencial

### Requirement: Modo somente-leitura enforçado pelo portal
O portal SHALL garantir que conexões configuradas como `read_only` não permitam operações de escrita via MCP, por nenhuma das ferramentas, mesmo que o agente tente executá-las.

#### Scenario: Escrita bloqueada em conexão read_only
- **WHEN** o agente tenta executar uma query de escrita (INSERT, UPDATE, DELETE, DDL) usando uma conexão configurada como `read_only`, por `read_query` ou `execute_sql`
- **THEN** a operação é recusada com mensagem indicando que a conexão é somente-leitura

#### Scenario: Leitura permitida em conexão read_only
- **WHEN** o agente executa uma query de leitura (SELECT, EXPLAIN) em uma conexão configurada como `read_only`
- **THEN** a query é executada normalmente
