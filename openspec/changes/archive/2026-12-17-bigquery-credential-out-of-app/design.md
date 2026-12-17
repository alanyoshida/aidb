# Design

## Context

Ver proposal.md (Why). Estado atual, observado no código da 1.15.0:

- `services/connections.connection_string` monta `bigquery://<project>/<dataset>?credentials_base64=<JSON da SA em base64>`, e `provisioning._connection_env` entrega isso à app sempre que a entrada do manifesto não tem `app_port` (só Postgres/MySQL têm).
- O manifesto já leva as conexões BigQuery ao sidecar `dbgate` (com o DSN completo), que hoje só sobe o MCP do BigQuery para o agente. O sidecar alcança `bigquery.googleapis.com:443` direto (verificado na task 4.2 da change `agent-db-access-via-mcp-only`).
- A imagem base tem `google-cloud-bigquery==3.47.0` e `sqlalchemy-bigquery==1.17.3`. As guidelines não descrevem o uso de BigQuery pela app; a única referência é o spec `db-bigquery` (URL do `sqlalchemy-bigquery`).
- Com conexão de banco ativa, o loopback já está no `NO_PROXY` do container do sistema (1.15.0), então a app alcança `127.0.0.1` sem passar pelo proxy de saída.
- O e2e do projeto tem o `goccy/bigquery-emulator` 0.8.1 (`deploy/docker-compose.e2e.yml`).

Verificado num teste descartável dentro da imagem base: um `bigquery.Client(project=…, credentials=AnonymousCredentials(), client_options={"api_endpoint": "http://127.0.0.1:<p>"})` manda `POST /bigquery/v2/projects/<p>/jobs`, `GET …/queries/<id>` e `POST …/queries` ao loopback **sem cabeçalho `Authorization`**. E o `sqlalchemy-bigquery` 1.17.3 aceita um cliente pronto: `create_engine("bigquery://p/ds?user_supplied_client=True", connect_args={"client": client})`.

## Goals / Non-Goals

**Goals:**
- A chave da Service Account do BigQuery não entra no container do sistema.
- A app continua consultando e escrevendo no BigQuery com o mínimo de mudança no código dela.
- `read_only` passa a valer para a app no BigQuery.
- O gateway só alcança o projeto da conexão.

**Non-Goals:**
- Gate de SQL destrutivo para as consultas da app no BigQuery (o classificador lê tudo como Postgres e recusaria por engano consultas com crase; depende da change de classificador por dialeto).
- Storage Read API (gRPC) e `to_dataframe` com Storage API.
- Identidade federada do GCP (Workload Identity) no lugar da Service Account.
- Mudar o acesso do agente: ele continua só pelo MCP.

## Decisions

### D1. Gateway HTTP do BigQuery dentro do sidecar `dbgate`

Para cada conexão BigQuery do manifesto, o sidecar abre um listener HTTP em `127.0.0.1:<app_port>` que repassa a requisição para `https://bigquery.googleapis.com` (mesmo método, caminho, query e corpo; resposta em streaming), trocando o cabeçalho `Authorization` pelo token da Service Account.

O sidecar já guarda a credencial, já tem a conexão no manifesto e já é o lugar das credenciais de banco (spec `db-gate-proxy`). Implementação em `asyncio` puro com `httpx` (já na imagem), como os listeners existentes.

Alternativas descartadas:
- **Gateway de APIs externas (`apigw`)**: injeta uma chave estática configurada pelo admin. Não gera token OAuth a partir de Service Account, e misturaria credencial de banco com o catálogo de segredos externos.
- **Token de curta duração no ambiente da app**: o agente ainda leria o token pelo `/proc` e teria 1 h de acesso sem modo.
- **Identidade federada**: depende do ambiente GCP de cada instalação; fora do escopo.

### D2. Token gerado e renovado no sidecar, escopo pelo modo

`google.oauth2.service_account.Credentials.from_service_account_info(info, scopes=[…])`, com `bigquery.readonly` em `read_only` e `bigquery` em `read_write` (o mesmo critério do MCP do BigQuery). O token é renovado pelo `google-auth` quando faltam menos de 5 min para expirar, sob um lock por conexão, numa thread (o refresh é síncrono). O `Authorization` que vier da app é descartado.

O escopo somente-leitura é aplicado pelo próprio Google. É a primeira vez que `read_only` vale para a app numa conexão BigQuery.

### D3. Lista de caminhos permitidos

Só passam:
- `/bigquery/v2/projects/<project>/…`
- `/upload/bigquery/v2/projects/<project>/…`

Aqui `<project>` é o projeto da conexão. O caminho é normalizado antes da comparação (sem `..`, sem barras duplas, decodificado). O resto recebe 403 com JSON `{"error": {"code": 403, "message": "<motivo>"}}`, no formato de erro da API, para o cliente mostrar a mensagem.

Consultas que citam tabelas de outro projeto dentro do SQL não são barradas pelo caminho. Elas ficam limitadas pelas permissões da Service Account no GCP, como hoje.

### D4. Contrato com a app: URL sem credencial + endpoint + helper

- `DATABASE_URL_<ALIAS>=bigquery://<project>/<dataset>?user_supplied_client=True`
- `BIGQUERY_ENDPOINT_<ALIAS>=http://127.0.0.1:<app_port>`
- Novo helper canônico `app_template/bigquery_client.py`, materializado em `portal_templates/` como `dbgate.py` e `identity.py`:
  - `bigquery_client(alias)` devolve um `bigquery.Client` com `AnonymousCredentials` e `client_options={"api_endpoint": …}`;
  - `bigquery_engine(alias)` devolve o engine do `sqlalchemy-bigquery` com esse cliente.

O endpoint fica numa variável à parte porque o `sqlalchemy-bigquery` não aceita parâmetros desconhecidos na URL. Uma app antiga que monta o engine só com a URL falha logo ao conectar, com um erro que aponta para o cliente ausente. Isso é melhor do que falhar só na primeira consulta.

### D5. Storage Read API desligada

O gateway não fala gRPC. O helper cria o cliente para não usar a Storage API (o DB-API recebe `prefer_bqstorage_client=False`; `to_dataframe` com `create_bqstorage_client=False`), e as guidelines dizem para não usar `bigquery_storage`. Resultados grandes vêm paginados pela API REST, mais lentos, o que é aceitável para apps administrativas.

### D6. Portas

A conexão BigQuery ganha só `app_port` no manifesto, na mesma sequência de pares do proxy (`DB_GATE_PORT_BASE + índice*2 + 1`; o slot de agente do par fica sem uso). Não ganha `agent_port`. O Landlock do agente não muda: ele só libera as portas MCP, então o agente não alcança o gateway.

### D7. Teste com o emulador

Com `BIGQUERY_EMULATOR_HOST` no env do sidecar, o gateway usa esse endereço como upstream e não envia token, porque o emulador não valida autorização. É a mesma variável que a biblioteca do Google e o teste de conexão do portal já usam para o emulador. O driver Docker a repassa ao sidecar só quando ela está no env do portal, o que só acontece nos testes com o `goccy/bigquery-emulator`. Sem ela, o upstream é fixo em `https://bigquery.googleapis.com`. O MCP do BigQuery no sidecar segue a mesma regra e usa credencial anônima com o emulador, como o teste de conexão do portal.

### D8. Migração das apps

A seção de conexões do AGENTS.md e as guidelines passam a descrever o uso de BigQuery pela app com o helper. O agente migra a app quando ela é editada, como aconteceu com a camada `dbgate.py`. A release avisa que apps com BigQuery param de conectar depois do reprovisionamento até serem migradas.

## Risks / Trade-offs

- **App com BigQuery quebra até ser migrada.** Mitigação: erro imediato e claro na conexão; instrução no AGENTS.md; aviso na release. Não dá para manter o formato antigo sem manter a chave no container, que é justamente o que esta change remove.
- **Bibliotecas que ignoram o `api_endpoint`**, como pandas-gbq em versões antigas ou chamadas diretas a `googleapis.com`, falham sem credencial. Isso é aceitável e cai no lado seguro. As guidelines indicam o helper.
- **Resultados grandes ficam mais lentos sem a Storage API.** Aceito para o escopo das apps geradas.
- **Consultas a outros projetos dentro do SQL** só são limitadas pela permissão da Service Account (D3). É igual a hoje.
- **O aviso de rotação de chave ao revogar continua.** Sistemas provisionados antes desta mudança já receberam a chave no ambiente. O aviso pode ser revisto numa change futura.

## Migration Plan

1. Publicar a imagem base com o gateway e o portal com o novo `_connection_env`.
2. Reprovisionar os sistemas com BigQuery ativo. A app deles passa a receber a URL sem credencial e o endpoint.
3. Pedir ao agente de cada sistema afetado que migre o acesso ao BigQuery para o helper.
4. Recomendar a rotação da chave das Service Accounts usadas por sistemas que rodaram com a chave no ambiente.

Rollback: voltar portal e imagem para a 1.15.x. A app migrada continua funcionando só com o gateway, então o rollback exige reverter também o código da app ou aceitar que ela pare até nova migração.

## Open Questions

Resolvidas na implementação:
- Com o helper, o DB-API do `sqlalchemy-bigquery` não tenta a Storage API: o engine passa `prefer_bqstorage_client=False`, e no teste da imagem base só houve chamadas REST a `/bigquery/v2/projects/<p>/queries`. A imagem nem tem `google-cloud-bigquery-storage`.
- A paginação (`pageToken`) e respostas grandes passam íntegras pelo gateway (`test_bq_gateway.py`).
- O `goccy/bigquery-emulator` 0.8.1 trava em DDL sem dataset quando o job leva `defaultDataset`, o que o BigQuery real aceita. Por isso o teste de ponta a ponta faz o `CREATE TABLE` com o nome qualificado e o resto sem qualificar.
