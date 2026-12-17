# Proposal

## Why

A app gerada recebe a chave da Service Account do BigQuery inteira no ambiente
(`DATABASE_URL_<ALIAS>=bigquery://…?credentials_base64=…`). Como a app roda no mesmo container e
com o mesmo usuário do agente, o agente consegue ler a chave pelo `/proc` da app e chamar o
BigQuery direto, sem passar pelo MCP e sem limite de modo. Esse é o risco residual registrado na
change `agent-db-access-via-mcp-only`. Para Postgres e MySQL isso já não acontece desde a etapa 4
do confinamento: a credencial só existe no sidecar de banco. O BigQuery é a única conexão de banco
que ainda entrega o segredo ao container do sistema.

## What Changes

- **Gateway do BigQuery no sidecar de banco.** Para cada conexão BigQuery ativa, o sidecar `dbgate`
  abre um endpoint HTTP em loopback (porta `app` da conexão) que repassa a API REST do BigQuery e
  acrescenta o token de acesso gerado a partir da Service Account. A chave nunca sai do sidecar.
- **O gateway só alcança o projeto da conexão.** Ele aceita só caminhos da API v2 do BigQuery
  (consultas, jobs, datasets, tabelas e upload) para o projeto cadastrado, e recusa o resto.
- **Somente leitura passa a valer para a app.** Numa conexão em `read_only`, o token é gerado com
  o escopo `bigquery.readonly`, e o próprio Google recusa qualquer escrita da app. Hoje a app
  escreve mesmo em `read_only`.
- **BREAKING:** a app deixa de receber `credentials_base64`. Ela recebe
  `DATABASE_URL_<ALIAS>=bigquery://<project>/<dataset>?user_supplied_client=True` e
  `BIGQUERY_ENDPOINT_<ALIAS>=http://127.0.0.1:<porta>`, e monta o cliente com o helper canônico
  `portal_templates/bigquery_client.py` (cliente sem credencial apontado para o gateway, também
  como engine do `sqlalchemy-bigquery`). Uma app gerada antes desta mudança que use BigQuery
  deixa de conectar depois do reprovisionamento, até o agente migrá-la para o helper na próxima
  edição. O AGENTS.md e as guidelines passam a descrever o uso do BigQuery pela app.
- **Leitura em massa pela Storage Read API (gRPC) fica fora.** O gateway cobre só a API REST, e o
  helper desliga o uso da Storage API.
- O agente não ganha acesso ao gateway: a porta `app` continua fora do Landlock dele, e o acesso do
  agente ao BigQuery segue só pelo MCP.

Fora do escopo:
- gate de SQL destrutivo para as consultas BigQuery da app (o classificador ainda não reconhece o
  dialeto do BigQuery e recusaria por engano consultas com crase; fica para a change de
  classificador por dialeto);
- a Storage Read API;
- trocar a Service Account por identidade federada do GCP.

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities

- `db-bigquery`: a provisão à app deixa de entregar a chave e passa a ser por gateway local no
  sidecar; ganha a garantia de que a credencial do BigQuery não entra no container do sistema e a
  de que `read_only` vale para a app.
- `db-connections`: o requisito "App gerada recebe credenciais de banco conforme tipo" deixa de
  prever `credentials_base64` para BigQuery.

## Impact

- `base-image/dbproxy/`: novo gateway HTTP do BigQuery no sidecar (`sidecar.py` sobe um listener
  por conexão BigQuery), com geração e renovação de token via `google-auth`.
- `portal/appaiforge/provisioning.py`: a conexão BigQuery ganha `app_port` no manifesto;
  `_connection_env` entrega `DATABASE_URL_<ALIAS>` sem credencial e `BIGQUERY_ENDPOINT_<ALIAS>`.
- `portal/appaiforge/app_template/`: novo helper `bigquery_client.py`, materializado em
  `portal_templates/` como os demais.
- `portal/appaiforge/guidelines.py` e a seção de conexões do AGENTS.md: instruções do BigQuery
  para a app.
- Docs: `docs/seguranca.md` e `docs/guia-de-uso.md`.
- Sistemas com BigQuery precisam de reprovisionamento e de imagem base nova, e suas apps precisam
  migrar para o helper.
