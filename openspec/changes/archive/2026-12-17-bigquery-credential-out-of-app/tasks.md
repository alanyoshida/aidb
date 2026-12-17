# Tasks

## 1. Gateway do BigQuery no sidecar

- [x] 1.1 Criar `base-image/dbproxy/bq_gateway.py` com o repasse HTTP (D1), a lista de caminhos permitidos com normalização (D3) e o descarte do `Authorization` da app. Verificar com `base-image/dbproxy/test_bq_gateway.py` usando um upstream falso em loopback:
  - consulta, job e upload do projeto da conexão chegam ao upstream com o token da Service Account;
  - outro projeto, `/storage/v1/b`, `..` e barra dupla recebem 403 sem chamar o upstream;
  - o `Authorization` vindo da app é substituído;
  - o corpo e a resposta passam íntegros, incluindo `pageToken`.
- [x] 1.2 Gerar e renovar o token no gateway (D2). Escopo `bigquery.readonly` em `read_only` e `bigquery` em `read_write`. Renovar sob lock quando faltarem menos de 5 min. Aceitar o emulador (`BIGQUERY_EMULATOR_HOST`), sem token, só por ambiente (D7). Verificar em `test_bq_gateway.py`:
  - o escopo pedido corresponde a cada modo;
  - duas requisições simultâneas com o token vencido fazem um único refresh;
  - sem `BIGQUERY_EMULATOR_HOST`, o upstream é `https://bigquery.googleapis.com`.
- [x] 1.3 Rodar `impact` do GitNexus em `build_tasks` do `sidecar.py` e registrar o risco. Subir um gateway por conexão BigQuery que tenha `app_port` no manifesto, ao lado do MCP que já existe. Confirmar que `google-auth` e `httpx` estão na imagem do sidecar. Verificar:
  - em `base-image/dbproxy/test_sidecar.py`: BigQuery gera a tarefa do gateway na `app_port` e continua sem listener de agente;
  - os testes do `dbproxy` passam no container da imagem.

## 2. Provisionamento sem a chave

- [x] 2.1 Rodar `impact` em `db_connections_manifest` e `_connection_env` (`portal/appaiforge/provisioning.py`) e registrar o risco. Dar `app_port` à conexão BigQuery na sequência de pares, sem `agent_port` (D6). Entregar `DATABASE_URL_<ALIAS>=bigquery://<project>/<dataset>?user_supplied_client=True` e `BIGQUERY_ENDPOINT_<ALIAS>`. Verificar em `portal/tests/unit/test_llm_provisioning.py` e `test_https_proxy_allowlist.py`:
  - nenhum valor do ambiente do sistema contém `credentials_base64` nem o `private_key` da SA;
  - com um BigQuery no meio da lista, as portas de todas as conexões seguem distintas e cada Postgres/MySQL mantém o par agente/app;
  - o Landlock do agente continua só com as portas MCP;
  - o `NO_PROXY` cobre o loopback.
- [x] 2.2 Conferir pelo `impact` os outros chamadores de `connection_string` e `get_connection_secret` (o manifesto do sidecar continua levando a chave ao sidecar). Garantir que nenhum outro caminho leva a chave ao container do sistema, como o driver Kubernetes ou o env do workspace. Verificar em `portal/tests/integration/test_kubernetes_driver.py` (ou no teste unitário do `_dbgate_container`) que o Secret/env do container do sistema não tem a chave e o do sidecar tem.

## 3. Helper da app e instruções ao agente

- [x] 3.1 Criar `portal/appaiforge/app_template/bigquery_client.py` com `bigquery_client(alias)` e `bigquery_engine(alias)` (D4, D5): cliente anônimo apontado para `BIGQUERY_ENDPOINT_<ALIAS>`, sem Storage API, e erro claro quando o endpoint falta. Materializar o helper em `portal_templates/` como os demais. Verificar:
  - em `portal/tests/unit/` (teste de igualdade das cópias e de materialização): o arquivo chega ao workspace;
  - num teste unitário com upstream falso: `bigquery_engine("vendas").connect()` executa `SELECT 1` sem `Authorization` e sem chamar a Storage API.
- [x] 3.2 Descrever o uso de BigQuery pela app nas guidelines (`guidelines.py`) e na seção de conexões do AGENTS.md (`connections_agents_md_section`). Incluir: helper obrigatório, nada de `credentials_base64` ou `bigquery_storage`, e a migração de apps antigas (D8). Verificar em `portal/tests/unit/test_guidelines_connections.py` que um sistema com BigQuery ativo recebe a instrução, e que um sistema sem BigQuery não recebe.

## 4. Verificação de ponta a ponta

- [x] 4.1 Teste de integração com o `goccy/bigquery-emulator` (D7), num sistema provisionado com uma conexão BigQuery ativa:
  - a app, usando o helper, cria e consulta uma tabela pelo gateway;
  - `cat /proc/<pid da app>/environ` não contém a chave;
  - o agente confinado recebe connection refused/permission denied na porta do gateway e continua acessando o BigQuery pelo MCP.

  O emulador não valida escopo, então o `read_only` contra o Google fica coberto pelo teste da task 1.2. Registrar esse limite no teste. Resolver também a questão aberta do design.md: o DB-API não tenta a Storage API e a paginação passa.

## 5. Documentação e migração

- [x] 5.1 Atualizar `docs/seguranca.md` (a chave do BigQuery fica só no sidecar, `read_only` vale para a app, risco residual removido) e `docs/guia-de-uso.md` (como a app usa BigQuery, migração de apps antigas). Verificar com uma releitura e `rg -n credentials_base64 docs README.md`, que deve mostrar só a menção à migração.
- [x] 5.2 Rodar as suítes unitárias do portal e do `base-image` e as de integração afetadas. Depois rodar `detect_changes` do GitNexus antes do commit, sem resultado `partial` ou `truncated`. Verificar pelos resultados registrados no PR.

## Workflow follow-up

- Arquivar a change, sincronizando os specs `db-bigquery` e `db-connections`.
- Abrir o PR, fazer o merge e a release, com nota avisando que apps com BigQuery precisam migrar para o helper e recomendando rotacionar as chaves já entregues.
