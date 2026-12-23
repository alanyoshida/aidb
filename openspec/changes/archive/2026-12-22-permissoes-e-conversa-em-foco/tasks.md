# Tasks

Antes de editar cada função ou classe, rodar o `impact` do GitNexus nela e avisar se o risco for HIGH ou CRITICAL. Atualizar o índice antes de começar (está 42 commits atrás). Os testes de integração e E2E seguem as regras de limpeza de containers do `AGENTS.md`.

## 1. Dados

- [x] 1.1 Migração Alembic encadeada a `e3f4a5b6c7d8` e modelos: tabela `admin_requests` com índice único parcial (app e motivo, enquanto aberto) e colunas `mr_iid`, `mr_state`, `mr_sha`, `mr_sent_at` e `mr_checked_at` em `SystemGitRemote`. Verificar: `uv run alembic heads` lista um só, e subir, descer e subir de novo funciona num Postgres efêmero.
- [x] 1.2 Na mesma migração, preencher o alias das autorizações de banco e de API externa sem alias (com sufixo em caso de conflito) e igualar `max_mode` a `mode`. Verificar: teste de integração com autorização nunca ativada, nomes que geram o mesmo alias, conexão ativa abaixo do teto e aliases repetidos herdados; nenhuma conexão ativa muda de alias ou modo.

## 2. Permissão nos serviços

- [x] 2.1 `rbac.can_configure_system` e teste unitário para admin, dono, dono DB Manager, membro de grupo e terceiro. Verificar: `uv run pytest tests/unit/test_rbac.py`.
- [x] 2.2 Aplicar a regra a `services/git_remote.py` e às ações técnicas de `git_sync.py`, separando o envio interno usado pela fila (design D2). Verificar: teste unitário de recusa para o dono em cada ação, e um checkpoint de execução pedida pelo dono continua a ser enviado ao remoto (`tests/integration` de sincronização).
- [x] 2.3 Aplicar a regra a `network_policy`, `set_provider`, provedor em `create_system`, revogações de inferência, `delete_checkpoint`, `archive_system`, `delete_system`, `deploy.update_settings` e `deploy.rotate_webhook_secret`. Verificar: teste unitário de recusa sem efeito para o dono e de sucesso para o admin.
- [x] 2.4 Conferir `can_manage_system` em checkpoint manual, restauração, `save_unsaved` e `discard_unsaved`, com recusa quando falta o autor da ação. `deploy_by_user` continua aberto ao dono. Verificar: teste unitário, incluindo a implantação pelo dono num portal de produção e a recusa a membro de grupo.
- [x] 2.5 Teste que percorre a tabela de D2 inteira, por perfil, e atualização de `docs/seguranca.md` com ela. Verificar: o teste falha se uma ação da tabela deixar de conferir a permissão.

## 3. Bancos e APIs externas

- [x] 3.1 `services/connections.py`: alias e modo em `grant_connection`, alteração do alias só com a conexão desligada, unicidade entre todas as autorizações do sistema, mudança de modo por quem gere o catálogo (gravando `max_mode` igual) e `activate` sem alias nem modo. Verificar: testes unitários e BDD de `db-connection-access`.
- [x] 3.2 `services/external_secrets.py`: alias em `grant_secret`, `activate` sem alias e `deactivate` preservando o alias. Verificar: testes unitários de conflito, desligar e ligar com a mesma variável.
- [x] 3.3 Telas `ui/databases.py` e `ui/external_secrets_admin.py`: campo de alias preenchido com a sugestão, modo único, aviso de alias repetido herdado e textos sem "teto". Verificar: `tests/e2e/test_databases.py` e `test_segredos_externos.py`.

## 4. Aprovação e pedidos ao administrador

- [x] 4.1 `request_promotion` tenta o envio pendente antes de abrir o merge request e grava `mr_iid`, `mr_sha`, `mr_state` e `mr_sent_at`. Verificar: `tests/e2e_gitlab/test_repository_promotion.py` com e sem token, com envio pendente e com o remoto fora do ar.
- [x] 4.2 Consulta do estado do merge request, com intervalo mínimo por app e sem bloquear a página, e cálculo das versões novas a partir de `mr_sha`. Verificar: testes unitários de aberto, aceito, aceito com squash, fechado, versão nova com aprovação pendente e GitLab fora do ar.
- [x] 4.3 Serviço de pedidos: criar, listar abertos, dispensar e encerrar sozinho ao ativar o vínculo, confirmar a conexão de uma app só implantação ou acabar a divergência, tudo com auditoria. Verificar: testes unitários de pedido repetido, de cada encerramento e de permissão.

## 5. Engrenagem e barra lateral

- [x] 5.1 Grupos de páginas em `ui/common.py` e engrenagem com menu por permissão, contador e pedidos no lugar do botão "Administração". Verificar: `tests/e2e/test_menu_admin_e_log.py` para admin, DB Manager e editor, incluindo o uso pelo teclado.
- [x] 5.2 `render_sidebar` com grupos em acordeão, modo só de ícones com os dois grupos e tela estreita, usada em `/admin` e `/databases?tab=`. Verificar: E2E de abrir um grupo e fechar o outro, trocar de página entre os grupos, recolher e recarregar; `/databases` e `/admin?tab=` abrem as páginas certas.

## 6. Tela da app

- [x] 6.1 Estrutura nova em `ui/system_detail.py`: conversa como conteúdo principal, painel "Sua app" (gaveta abaixo de 1024 px) e lista de conversas em gaveta, sem barra lateral. Verificar: E2E de chat existente verde e inspeção no navegador em 1280, 1024, 768 e 360 px, sem ação inalcançável.
- [x] 6.2 Cartão "Bancos de dados", com chave para bancos e APIs externas, aviso de reinício com cancelar, estado de saúde e avisos dispensáveis. Verificar: E2E de ligar, cancelar e desligar.
- [x] 6.3 Cartão "Publicação" com os sete estados da spec, sem termos de git. Verificar: teste unitário da escolha do estado e E2E de pedir ao administrador e de enviar para aprovação.
- [x] 6.4 Cartão "Versões" (criar e restaurar; excluir só para admin) e edição de nome e capa pelo cabeçalho. Verificar: `tests/e2e/test_checkpoints.py` e `test_capa_marca_sidebar.py`.
- [x] 6.5 "Ajustes técnicos" só para admin, com as seis seções movidas sem reescrita, `?tab=` conforme D4 e confirmação ao arquivar e excluir. Verificar: `tests/unit/test_system_sections.py` com link antigo aberto por dono e por admin, e E2E de que o dono não recebe as seções no HTML.
- [x] 6.6 App só implantação: versões e histórico para o dono; repositório, modo automático e webhook nos ajustes técnicos. Verificar: `tests/e2e_gitlab/test_deploy_only.py` com um editor implantando e voltando versão, sem ver o segredo do webhook.
- [x] 6.7 Aviso "Guardar" ou "Descartar" na conversa, desenhado a partir de `unsaved_blocked`, com o pedido devolvido ao campo. Verificar: `tests/e2e_gitlab/test_repository_sync.py` nos dois caminhos e depois de recarregar.
- [x] 6.8 Criação de sistema sem provedor de LLM para o editor. Verificar: `tests/e2e/test_systems.py` para editor e admin.
- [x] 6.9 Estilos em `ui/theme.py` só com tokens `--ap-*` e `--ch-*`. Verificar: o teste de contraste das 12 combinações de tema e inspeção visual em dois temas claros e dois escuros.

## 7. Documentação

- [x] 7.1 ADR 0038 (dono e admin; fim do teto), notas nas ADRs 0014 e 0036, índice de ADRs e o próximo número no `AGENTS.md`. Verificar: links do índice abrem.
- [x] 7.2 Atualizar `docs/guia-de-uso.md`, `docs/gitlab.md` (com a recomendação de token de projeto) e `docs/operacao.md` (o que muda para editores ao atualizar). Verificar: nenhuma menção a "aba Repositório", "Solicitar promoção" ou "teto" nesses arquivos.

## 8. Verificação final

- [x] 8.1 Jornada completa no stack E2E: editor cria a app, pede a ligação, admin configura e o pedido se encerra, editor envia para aprovação e o estado muda. Verificar: E2E novo verde.
- [x] 8.2 `uv run pytest tests/unit tests/bdd`, `tests/e2e` e `tests/e2e_gitlab`, e `openspec validate permissoes-e-conversa-em-foco --strict`. Verificar: todos sem falhas, e containers de teste removidos em dois passos, pela lista revisada.

## Workflow follow-up

- Rodar `detect_changes` do GitNexus antes de cada commit.
- Ao arquivar, atualizar o Purpose das specs `system-navigation`, `workspace-viewer` e `db-connection-access`, que ainda descrevem a barra lateral da app, o acesso de editores ao código e o teto.
- Ordem: arquivar, PR, merge, release. Cada passo só com o pedido do usuário.
