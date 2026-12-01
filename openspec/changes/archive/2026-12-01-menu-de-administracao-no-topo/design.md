# Design

## Context

- `ui/common.py:render_header` mostra os botões "Bancos de dados" (`can_manage_catalog`, `data-testid=nav-databases`) e "Administração" (`user.is_admin`), ao lado do menu de tema e do menu do usuário. `render_header` serve todas as páginas autenticadas (4 chamadores).
- `ui/admin.py` monta as páginas da Administração como `ui.tabs` horizontais com nomes iguais aos rótulos, abrindo sempre em Usuários.
- A barra lateral do sistema (change `sidebar-lateral-do-sistema`) vive em `ui/system_detail.py` (`_render_sidebar`, `_render_panels`, `_resolve_section`): drawer com abas verticais, modo mini, estado em `localStorage` (`af-sidebar-mini`) e `?tab=`.
- Dezenas de testes E2E clicam em `get_by_role("button", name="Administração")` para chegar à Administração; `/databases` é protegida por `can_manage_catalog`, que o admin sempre satisfaz.

## Goals / Non-Goals

**Goals:**
- Menu suspenso de Administração sem quebrar o clique no rótulo.
- Abertura direta e estável (URL) em cada página da Administração.

**Non-Goals:**
- Mudar permissões, o conteúdo de cada página da Administração e a página de Bancos de dados em si.

## Decisions

**D1 — Botão dividido (`ui.dropdown_button(..., split)`).** O rótulo "Administração" conserva a ação de navegar a `/admin` e a seta abre o menu. Assim os testes e hábitos que clicam em "Administração" continuam funcionando; um menu simples (sem `split`) transformaria o clique em abrir menu. *Alternativa:* dropdown sem divisão — descartada por quebrar esse fluxo.

**D2 — Lista única das páginas da Administração** (`ADMIN_PAGES` em `ui/common.py`: id, rótulo, ícone), usada pelo menu e pelas abas de `ui/admin.py`, para os dois nunca divergirem. Ids estáveis e curtos: `users`, `groups`, `keys`, `audit`, `guidelines`, `brand`.

**D3 — Entradas por permissão.** Admin: menu com as páginas e "Bancos de dados" (`data-testid=nav-databases` passa a estar na entrada do menu). Não admin com `can_manage_catalog`: o botão "Bancos de dados" de hoje, sem menu. Os outros: nada. O guard da própria `/admin` e `/databases` não muda.

**D4 — Barra lateral compartilhada em `ui/sidebar.py`.** `_render_sidebar`, `_render_panels` e `_resolve_section` saem de `ui/system_detail.py` para um módulo comum (`render_sidebar`, `render_panels`, `resolve_section`), com a chave `af-sidebar-mini` única, de modo que o estado recolhido vale nas duas telas. O sistema e a Administração passam só a lista de seções `(id, rótulo, ícone, data-testid, construtor)`. Comportamento do sistema inalterado (mesmos testes unitários, apontando ao novo módulo). *Alternativa:* copiar o código na Administração — descartada: duplicaria a lógica de mini, overlay, preferência e URL.

**D5 — Administração por `?tab=`.** Seções com os ids de `ADMIN_PAGES`; id inválido cai em `users`; a troca de seção atualiza `?tab=` sem recarregar. As entradas do menu da barra navegam a `/admin?tab=<id>`. O hambúrguer entra em `render_header` do mesmo modo que no sistema (parâmetro `on_menu`).

**D6 — Cabeçalho de página no `render_panels`.** `render_panels` recebe um dicionário opcional `descriptions` (id → subtítulo) e desenha, antes do conteúdo de cada painel, `render_section_header(rótulo, ícone, subtítulo)`: ícone no destaque do tema, título como cabeçalho (`role="heading"`, `aria-level=2`) e subtítulo em `--ap-muted`. O rótulo e o ícone vêm da própria seção, então título e barra lateral nunca divergem. Os subtítulos moram em dicionários ao lado de cada lista de seções (`ui/admin.py` e `ui/system_detail.py`). Os títulos e frases introdutórias duplicados dentro dos painéis (Guidelines, Marca, título do log da auditoria de gestão) saem; as introduções mais longas de Conexões, Domínios, Checkpoints e Repositório ficam, por trazerem informação além do subtítulo.

## Risks / Trade-offs

- [Dois botões no botão dividido confundem o leitor de tela] → o rótulo é o botão "Administração" e a seta tem `aria-label="Abrir menu de páginas"` (sem a palavra "Administração", para não duplicar o nome do botão principal e manter o seletor por nome dos testes único).
- [Testes E2E que usam `nav-databases` como admin] → abrir o menu antes; ajustados e executados.
- [Refatorar a barra lateral do sistema] → extração mecânica; os testes unitários de seções e contraste e o E2E da barra lateral cobrem o sistema antes e depois.
- [Textos E2E que procuram títulos dos painéis] → só títulos duplicados dos painéis de Guidelines, Marca e do log da Administração saem; "Gate de destrutivas" e "Ações de gestão" (seção Auditoria do sistema) ficam.
- [Header de 4 chamadores] → só muda o bloco de navegação; verificado em Administração, lista, sistema e criação.

## Migration Plan

Só interface; reverter é desfazer o commit.
