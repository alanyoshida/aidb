# Tasks

## 1. Menu na barra

- [x] 1.1 `ADMIN_PAGES` em `ui/common.py` e, em `render_header`, o botão dividido "Administração" com o menu (páginas e "Bancos de dados", `aria-label` na seta, `data-testid=nav-databases` na entrada) para admin; botão "Bancos de dados" só para DB Manager não admin. Verificar: teste unitário das entradas por permissão e, no navegador, o menu abre e navega.

## 2. Barra lateral compartilhada e Administração

- [x] 2.1 Extrair `_render_sidebar`, `_render_panels` e `_resolve_section` de `ui/system_detail.py` para `ui/sidebar.py` (`render_sidebar`, `render_panels`, `resolve_section`), com o sistema passando a usá-lo. Verificar: `tests/unit/test_system_sections.py` (apontado ao novo módulo) e `test_sidebar_contrast.py` verdes e, no navegador, a barra do sistema se comporta como antes.
- [x] 2.2 Em `ui/admin.py`, trocar as abas por `render_sidebar`/`render_panels` com as seções de `ADMIN_PAGES`, hambúrguer na barra (`on_menu`), abertura por `?tab=` (desconhecido cai em `users`) e URL atualizada ao trocar. Verificar: teste unitário da resolução e, no navegador, `/admin?tab=brand` abre Marca, recolher/expandir funciona, recarregar mantém, e recolher na Administração vale também no sistema.

- [x] 2.3 `render_section_header` e o parâmetro `descriptions` em `ui/sidebar.py`; estilo do cabeçalho em `ui/theme.py`; subtítulos das 6 páginas da Administração e das seções do sistema (incluindo Implantação), e remoção dos títulos duplicados (Guidelines, Marca, título do log da Administração). Verificar: teste unitário (toda seção tem subtítulo; contraste do subtítulo e do ícone nos 12 temas) e, no navegador, cada página mostra seu cabeçalho sem título repetido.

## 3. Testes e verificação

- [x] 3.1 Ajustar os E2E que usam `nav-databases` como admin (`test_databases.py`, `test_oidc_flows.py`) para abrir o menu antes; novo E2E do menu e da barra lateral da Administração (entradas, ir a uma página, ir a Bancos de dados, DB Manager sem menu, recolher e recarregar mantendo a página). Rodar os E2E que abrem abas da Administração. Verificar: `uv run pytest tests/e2e -k "databases or menu"` no stack E2E.
- [x] 3.2 `uv run pytest tests/unit tests/bdd` e `openspec validate menu-de-administracao-no-topo`. Verificar: ambos sem falhas.

## Workflow follow-up

- Arquivar a change na mesma branch antes da PR.
- Atualizar `docs/guia-de-uso.md` com o menu de Administração.
