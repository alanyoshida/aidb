# Design

## Context

- `ui/system_detail.py` monta a tela com `ui.tabs` horizontal (8 abas) e `ui.tab_panels`; para sistemas só implantação, `_render_deploy_only_tabs` faz o mesmo com menos abas. O cabeçalho da página (migalhas, nome, estado, "Abrir app") vem antes das abas.
- A troca de tema recarrega a página; o chat já grava a sessão ativa na URL (`_sync_url`), mas a aba aberta não é gravada e volta para "Chat".
- O NiceGUI traz `ui.left_drawer` (Quasar `q-drawer`), que já tem modo "mini", sobreposição em tela estreita (`breakpoint`) e `ui.tabs` com `vertical`.

## Goals / Non-Goals

**Goals:**
- Mesma árvore de seções e mesmo conteúdo, com navegação lateral, hambúrguer e estado lembrado.
- Funcionar de 360 px a telas largas, sem seção inalcançável, e nos 12 temas.

**Non-Goals:**
- Barra lateral global (a barra superior fica como está), novas seções, mudar o conteúdo das seções, rotas separadas por seção.

## Decisions

**D1 — `ui.left_drawer` com `ui.tabs(...).props('vertical')` ligado ao `ui.tab_panels` existente.** O conteúdo e os painéis não mudam; só quem os controla sai da faixa horizontal para o drawer. Reaproveita os `data-testid` das abas (`tab-editor`, `tab-domains`, `tab-repository`), então os testes E2E continuam valendo. *Alternativa:* lista própria de botões + `ui.column` — descartada, perderia o foco/teclado e o estado ativo que o Quasar já dá.

**D2 — Recolher = modo mini (coluna de ícones), não esconder.** `props('mini')` com largura ~64 px; cada `ui.tab` ganha `ui.tooltip(nome)`. Em tela larga o hambúrguer alterna `mini`; abaixo do breakpoint (1024 px) o drawer vira overlay (`overlay`), começa fechado e o hambúrguer o abre/fecha. *Alternativa:* só esconder — descartada: o usuário perde a pista de onde está e de que seções existem.

**D3 — Hambúrguer na barra superior, só nas páginas com barra lateral.** `render_header` ganha um parâmetro opcional (`drawer=...`) que desenha o botão `menu` à esquerda do nome da marca; as demais páginas não mudam. O botão tem `aria-label`, e a sidebar tem `role="navigation"` e `aria-label="Seções do sistema"`.

**D4 — Estado lembrado no navegador.** A escolha recolhido/expandido vai para `localStorage` (via `ui.run_javascript`/`app.storage.browser`), sem tocar o banco: é preferência de aparelho, não de conta. Sem valor salvo: expandido em tela larga, fechado em estreita.

**D5 — Seção ativa em `?tab=<id>`**, no mesmo molde do `?session=` do chat. Id desconhecido, ou seção sem permissão, cai na inicial. Trocar de seção atualiza a URL sem recarregar (`history.replaceState`), e a troca de tema (que recarrega) deixa de derrubar o usuário no Chat.

**D6 — Cabeçalho e container.** O cabeçalho vira um bloco único (migalhas, nome, `/slug`, estado, provedor/modelo, "Abrir app" com ícone) acima do conteúdo, e o conteúdo fica num container com `max-width` e espaçamento comuns. Cores e raios só por tokens `--ap-*`; a barra lateral usa as superfícies do tema e mantém contraste AA nas 12 combinações (spec `portal-theming`).

## Risks / Trade-offs

- [Teste E2E atual clica em abas por `data-testid`] → os ids são preservados (D1); o teste só precisa esperar a barra visível.
- [`?tab=` e `?session=` na mesma URL] → o `_sync_url` do chat precisa preservar os dois parâmetros; coberto por teste.
- [Modo mini esconde os nomes] → dica em cada ícone e `aria-label`.
- [Quasar `mini` com overlay em tela estreita pode se comportar diferente entre versões] → verificar no navegador em 360, 768 e 1280 px antes de concluir.
- [Conflito de arquivos com as outras changes] → aplicar depois de `capa-e-acoes-no-card-de-sistema` e `logo-e-nome-do-portal`.

## Migration Plan

Só interface: sem dados, rotas ou containers. Um deploy do portal basta; reverter é desfazer o commit. Quem tem links antigos para `/systems/{id}` continua caindo no Chat.
