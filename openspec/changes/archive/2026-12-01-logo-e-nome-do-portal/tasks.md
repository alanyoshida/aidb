# Tasks

## 1. Modelo e migração

- [x] 1.1 Adicionar `PortalBranding` (linha única, `logo_data` deferred) em `portal/appaiforge/models.py`. Verificar: teste unitário cria e lê a linha sem carregar `logo_data` (consulta só pelos outros campos).
- [x] 1.2 Migração Alembic `portal_branding` encadeada ao head atual (depois da migração da outra change; `alembic heads` lista um só). Verificar: `upgrade head` e `downgrade -1` limpos no Postgres do compose.

## 2. Serviço

- [x] 2.1 `services/branding.py` com `get_branding`, `set_brand_name` (1–40 caracteres), `set_logo` (≤ 1 MB, validador de `services/images.py`) e `remove_logo`, só para admin, com auditoria sem bytes. Verificar: testes unitários para padrão sem linha, nome vazio/longo, SVG, `.png` falso, 2 MB, não-admin, substituição e remoção.

## 3. Rota do logo

- [x] 3.1 `GET /branding/logo` público (router novo em `main.py`): 200 com tipo detectado, `nosniff` e cache público; 404 sem logo. Verificar: teste de integração com `TestClient`, sem cookie.

## 4. Interface

- [x] 4.1 Helper `render_brand` em `ui/common.py`, usado pela barra (`render_header`) e pelas duas variantes do login em `ui/login.py`; sem logo, o texto e as classes atuais ficam iguais. Verificar: teste unitário/DOM da barra com e sem logo e no navegador com o login aberto.
- [x] 4.2 Aba "Marca" em `ui/admin.py`: nome, pré-visualização nos temas, `ui.upload` (≤ 1 MB, PNG/JPEG/WebP) e "Remover logo", com erros por `notify()`. Verificar: no navegador, trocar nome, enviar, enviar arquivo inválido e remover; a barra reflete a mudança.

## 5. Verificação final

- [x] 5.1 Teste E2E (stack na 8081): admin envia logo, a barra e o login o mostram, remove e volta a "AIDB". Verificar: `uv run pytest tests/e2e -k marca`.
- [x] 5.2 `uv run pytest tests/unit tests/bdd` e `openspec validate logo-e-nome-do-portal`. Verificar: ambos sem falhas.

## Workflow follow-up

- Arquivar esta change e a `capa-e-acoes-no-card-de-sistema` na mesma branch, antes da PR.
- Atualizar `docs/guia-de-uso.md` com a aba "Marca".
