# Tasks

## 1. Dados

- [x] 1.1 Modelos `ExternalSecret`, `ExternalSecretGrant`, `ExternalSecretNotice` e `ExternalApiCall` em `portal/appaiforge/models.py` (índice único parcial do alias ativo por sistema, como `uq_grant_active_alias`). Verificar: teste unitário cria as linhas e o índice recusa dois alias ativos iguais no mesmo sistema.
- [x] 1.2 Migração Alembic encadeada ao head atual (`alembic heads` lista um só). Verificar: `upgrade head` e `downgrade -1` limpos num Postgres efêmero.

## 2. Catálogo (serviço)

- [x] 2.1 `services/external_secrets.py`: criar, editar, trocar o valor, excluir e listar, só para admin, com o valor cifrado por `security.encrypt_secret` e nunca devolvido. Verificar: testes unitários (nome duplicado, não-admin recusado, valor ausente das respostas e da auditoria, edição sem valor mantém o atual).
- [x] 2.2 Validação do destino e do cabeçalho: só `https://`, sem credencial embutida, recusa de loopback, redes privadas, link-local e metadados; nome de cabeçalho válido. Verificar: testes unitários com cada caso da spec e com IPv6.

## 3. Autorização e ativação (serviço)

- [x] 3.1 Autorizar, revogar e mudar limite (admin), com par segredo e sistema único e teto global `APPAIFORGE_API_GATEWAY_MAX_RPM`. Verificar: testes unitários (duplicada, limite inválido, não-admin).
- [x] 3.2 Ativar com alias e desativar (dono ou admin): `alias_key` único entre os ativos; recusa fora de `sandboxed`/`deploy_only`; recusa quando o driver não suporta o gateway. Verificar: testes unitários de cada recusa e do conflito de alias normalizado.
- [x] 3.3 Avisos ao dono em revogação, redução de limite e exclusão do segredo, com dispensa. Verificar: testes unitários e o aviso visível na tela do sistema.
- [x] 3.4 Auditoria de gestão das ações com chaves `nome`, `destino`, `alias`, `limite` (nunca o valor). Verificar: teste unitário confere que os detalhes sobrevivem ao saneador e não contêm o valor.

## 4. Gateway (imagem base)

- [x] 4.1 `base-image/apigateway/gateway.py`: roteamento por alias, montagem da URL presa ao destino (normalização do caminho, conferência de host, porta e prefixo), remoção de cabeçalhos hop-by-hop e do cabeçalho de autenticação da app, injeção da credencial, sem seguir redirecionamentos, TLS verificado. Verificar: testes ao lado do código (padrão `base-image/dbproxy/test_*.py`) contra um servidor HTTPS local: chamada autenticada, credencial da app descartada, tentativas de trocar o destino, alias desconhecido, redirecionamento devolvido.
- [x] 4.2 Checagem do IP resolvido a cada conexão (recusa privados, loopback, link-local). Verificar: teste com resolução forjada para `127.0.0.1` e `169.254.169.254`.
- [x] 4.3 Limite por balde de fichas por alias, com 429 e `Retry-After`. Verificar: teste com relógio controlado.
- [x] 4.4 Streaming nos dois sentidos, cancelamento pela app, tempos (conexão 10 s, ociosidade 300 s) e limite de 20 MB na requisição. Verificar: testes com resposta em eventos, cancelamento no meio e destino que não responde.
- [x] 4.5 Registro em lote para o portal por token de serviço, desacoplado da chamada; nenhum log com o valor. Verificar: teste com o portal fora do ar (a chamada é atendida) e busca do valor do segredo em todos os logs e respostas de erro.
- [x] 4.6 `sidecar.py` (entrada por `GATEWAY_ROUTES`, `INTERNET_ENABLED`, `LISTEN_PORT`) e inclusão no `base-image/Dockerfile`. Verificar: `docker build` da imagem base e o teste de higiene de containers (`tests/unit/test_container_hygiene.py`).

## 5. Provisionamento (portal)

- [x] 5.1 `API_GATEWAY_PORT`, `EXTERNAL_API_<ALIAS_KEY>` no ambiente da app e a porta **fora** de `connect_tcp_ports` do agente. Verificar: teste unitário do ambiente e do perfil de confinamento gerados.
- [x] 5.2 `refresh_api_gateway` e `supports_api_gateway` no protocolo `ProvisioningDriver`; implementação no driver Docker (sidecar `<slug>-apigw`, sobe só com segredo ativo, trava por sistema); driver Kubernetes devolve sem suporte. Verificar: testes unitários com Docker falso (cria, recria, remove) e a recusa no Kubernetes.
- [x] 5.3 Reconciliação recria o gateway parado; revogação, exclusão, troca de valor, mudança de limite e toggle de internet recriam só o sidecar; ativar e desativar recriam o container do sistema. Verificar: testes unitários do que cada ação recria e a suíte de reconciliação existente.
- [x] 5.4 Rota interna `POST /internal/api-gateway/calls` (token de serviço em tempo constante), gravação em `external_api_calls` e descarte após 30 dias. Verificar: testes da rota (sem token, token errado, lote válido) e da rotina de retenção.
- [x] 5.5 Teste de integração com Docker real (marker `integration`): app chama o gateway e alcança um servidor HTTPS de teste com a credencial; um processo com o perfil de confinamento do agente não conecta na porta; o valor não aparece em `docker exec <sistema> env` nem nos arquivos de configuração. Verificar: `uv run pytest tests/integration -k api_gateway`.

## 6. Agente

- [x] 6.1 Incluir as APIs externas ativas no contexto entregue ao agente e a orientação nas guidelines (URL base por `EXTERNAL_API_<ALIAS>`, sem cabeçalho de autenticação, nunca pedir chaves). Verificar: testes unitários do contexto (sem o valor) e do texto das guidelines.

## 7. Interface

- [x] 7.1 Página "Segredos externos" na Administração (`ADMIN_PAGES`, com subtítulo): catálogo, cadastro e edição com valor nunca exibido, autorizações com limite, revogar e excluir com confirmação listando os sistemas. Verificar: no navegador, o fluxo completo e o campo do valor vazio ao editar; testes unitários de navegação atualizados.
- [x] 7.2 Bloco "APIs externas" na seção Conexões do sistema: autorizados, ativar com alias, desativar, estado com o indicador padrão, variável de ambiente e exemplo; avisos do admin. Verificar: no navegador, como dono e como usuário só de grupo (que não ativa).
- [x] 7.3 Log "Chamadas a APIs externas" na Auditoria do sistema, com busca e rolagem. Verificar: no navegador, chamadas atendidas e recusadas aparecem com a gravidade certa.

## 8. Verificação final

- [x] 8.1 Teste E2E no stack dedicado: admin cadastra e autoriza, dono ativa, a app (harness fake) chama um destino de teste pelo gateway, o admin revoga e a chamada seguinte é recusada; o log mostra as duas. Verificar: `uv run pytest tests/e2e -k api_gateway`.
- [x] 8.2 Documentação: `docs/seguranca.md` (o gateway, o que ele garante e o limite aceito sobre a app), `docs/guia-de-uso.md`, `docs/configuracao.md` (variáveis novas) e ADR do gateway de saída. Verificar: revisão dos textos contra as specs desta change.
- [x] 8.3 `uv run pytest tests/unit tests/bdd`, os testes de `base-image/apigateway/` e `openspec validate gateway-de-segredos-externos`. Verificar: todos sem falhas.

## Workflow follow-up

- Aplicar depois do merge da PR alanyoshida/aidb#41, numa branch e PR próprias.
- Arquivar a change (sincronizando as specs) na mesma branch, antes de abrir a PR.
- Suporte do driver Kubernetes ao gateway fica para outra change.
