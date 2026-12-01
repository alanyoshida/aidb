# Tasks

## 1. Modelo e migração

- [x] 1.1 Adicionar o modelo `SystemCover` (`system_id` PK/FK, `content_type`, `data`, `updated_at`) em `portal/appaiforge/models.py`. Verificar: `uv run pytest tests/unit` continua verde e o modelo é criado pelo `create_all` em teste.
- [x] 1.2 Criar a migração Alembic `system_covers` encadeada ao head atual (conferir com `alembic heads`, que deve listar um só). Verificar: `alembic upgrade head` e `downgrade -1` rodam limpos no Postgres do compose.

## 2. Serviço da capa

- [x] 2.1 Criar `services/images.py` (detecção de PNG/JPEG/WebP pela assinatura, reaproveitada por `logo-e-nome-do-portal`) e, em `services/systems.py`, `set_system_cover`, que valida tamanho (≤ 2 MB) e formato pelos bytes (PNG/JPEG/WebP; recusa SVG e arquivo renomeado), exige `can_manage_system` e grava a auditoria `system.cover.set` sem os bytes. Verificar: testes unitários para válido, 3 MB, SVG, `.png` falso, não-dono, e substituição.
- [x] 2.2 `remove_system_cover` com a mesma permissão e auditoria `system.cover.remove`; `list_cover_versions(system_ids)` devolve `{system_id: updated_at}` numa consulta só, sem carregar os bytes. Verificar: testes unitários, incluindo remover sistema sem capa.

## 3. Rota da imagem

- [x] 3.1 `GET /systems/{system_id}/cover` (novo router registrado em `main.py`): 401 sem sessão, 404 sem acesso ou sem capa, 200 com `Content-Type` detectado, `Cache-Control: private` e `X-Content-Type-Options: nosniff`. Verificar: teste de integração com `TestClient` cobrindo os quatro casos e o acesso por grupo.

## 4. Interface

- [x] 4.1 Em `ui/theme.py`, a classe `.af-cover-aurora` e o estilo da área de capa (altura fixa, `object-fit: cover`, nome em até 2 linhas com reticências). Verificar: teste unitário de contraste (branco sobre `#0891b2` ≥ 3:1 para texto grande) e o teste de temas existente.
- [x] 4.2 Reescrever o card em `ui/systems.py`: capa (imagem ou Aurora com o nome), "Abrir app" com ícone `open_in_new` (`/entry/{slug}`, nova aba, desabilitado e com tooltip se o sistema não está `active`), "Editar" com ícone `edit`, só para dono/admin, `click.stop` nos botões. Verificar: no navegador, com um sistema ativo e um em erro, os botões, o clique no card e o grid estreito (mobile) funcionam.
- [x] 4.3 Na aba de configuração (`ui/system_detail.py`), a seção "Capa do sistema": pré-visualização, `ui.upload` (≤ 2 MB, PNG/JPEG/WebP) e "Remover capa", com erros por `notify()`. Verificar: no navegador, enviar, trocar, enviar arquivo inválido e remover; a lista reflete a mudança.

## 5. Verificação final

- [x] 5.1 Teste E2E (Playwright, stack E2E na 8081): enviar capa, ver na lista, clicar "Abrir app" e "Editar". Verificar: `uv run pytest tests/e2e -k capa`.
- [x] 5.2 Rodar `uv run pytest tests/unit tests/bdd` e `openspec validate capa-e-acoes-no-card-de-sistema`. Verificar: ambos sem falhas.

## Workflow follow-up

- Arquivar a change (sincronizando as specs `system-cover` e `system-management`) na mesma branch, antes de abrir a PR.
- Atualizar `docs/guia-de-uso.md` com a capa e os botões do card.
