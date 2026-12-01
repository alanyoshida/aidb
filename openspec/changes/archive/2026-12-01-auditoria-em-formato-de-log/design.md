# Design

## Context

- A seção Auditoria do sistema (`ui/system_detail.py`) monta o Gate de destrutivas (`_render_gate_history`, 20 decisões), as Ações de gestão (`_render_management_audit`, 30 registros) e o Uso de tokens; cada um desenha as linhas com `ui.row` e `ui.label` e se atualiza por `ui.timer` de 2 s, limpando e recriando todas as linhas.
- A Administração tem o painel "Auditoria de gestão" (`ui/admin.py:_audit_panel`) com filtros de autor, recurso e ação no servidor (até 200 registros), também com uma `ui.row` por registro.
- Recriar as linhas a cada 2 s leva a rolagem ao topo se a lista passar a ter altura fixa; centenas de `ui.label` por lista também pesam no cliente.
- Testes E2E procuram os textos "Gate de destrutivas" e "Ações de gestão" e `data-testid="gate-decision:<decisão>"`.

## Goals / Non-Goals

**Goals:**
- Um componente único de log, usado pelas três listas, com aspecto de log, rolagem e busca.
- Atualização periódica sem perder a rolagem nem a busca.

**Non-Goals:**
- Tempo real por push, exportação, filtro por data, paginação no servidor, o bloco Uso de tokens.

## Decisions

**D1 — Componente `ui/audit_log.py` com `render_log(...)`.** Recebe título, subtítulo, uma função que devolve as linhas (`LogLine`: horário, etiqueta, gravidade, texto, meta, testid opcional) e o intervalo de atualização; devolve um manipulador com `refresh()`. As três telas passam só o que muda (a fonte dos dados). *Alternativa:* ajustar cada tela no lugar — descartada, repetiria a busca, a rolagem e o estilo três vezes.

**D2 — Um `ui.html` por lista, com todo conteúdo escapado.** As linhas viram uma única string HTML (`html.escape` em horário, etiqueta, texto e meta) em vez de centenas de elementos NiceGUI: renderiza rápido com 500 linhas e a busca re-renderiza uma string. O `ui.html` recebe `sanitize=False` porque o conteúdo já foi escapado por inteiro aqui; nada vindo da auditoria entra sem escape. Os `data-testid` das decisões do gate (`gate-decision:<decisão>`) vão como atributo de cada linha.

**D3 — Aspecto de log só com tokens `--ap-*`.** Fonte monoespaçada (`ui-monospace`), 0,8125 rem, uma linha por registro com quebra permitida para comandos longos; superfície `--ap-surface-2` com borda `--ap-border`; horário em `--ap-muted`, texto em `--ap-text`. A gravidade vai numa barra lateral de 3 px colorida (`--ap-danger`, `--ap-warning`, `--ap-success`, `--ap-accent`, neutra) e **também no texto da etiqueta**, que fica em `--ap-text`: assim o contraste do texto não depende da cor semântica e a informação não depende só de cor.

**D4 — Rolagem num contêiner estável.** O contêiner da lista (`max-height` de 28 rem, `overflow-y: auto`, `tabindex=0`, `role="region"` com `aria-label`) é criado uma vez; só o `ui.html` interno é atualizado, então a posição de rolagem sobrevive. Título, busca e contador ficam fora do contêiner. (`role="log"` foi descartado: ele anuncia cada mudança a leitores de tela e a lista se atualiza a cada 2 s.)

**D5 — Atualização só quando os dados mudam.** O componente guarda uma assinatura (ids ou horário+etiqueta de cada linha) e só re-renderiza se ela mudou ou se a busca mudou, evitando trabalho e saltos a cada 2 s.

**D6 — Busca em Python sobre as linhas carregadas.** Texto de busca por linha = horário, etiqueta, texto e meta em minúsculas; os termos digitados (separados por espaço) precisam estar todos na linha. `ui.input` com `debounce` e `clearable`; contador "N de M". A busca vive no estado do componente e é reaplicada a cada atualização.

**D7 — Limites.** `list_by_system`/`list_global` já aceitam `limit`; gestão sobe para 500 (admin continua 200 com seus filtros, que agora pode ir a 500), gate para 200. Se `len(linhas) == limite`, o rodapé diz "mostrando os N mais recentes".

## Risks / Trade-offs

- [`ui.html` sem sanitização] → todo valor passa por `html.escape` antes de entrar na string; teste unitário com `<script>`, aspas e `&` na ação, no texto SQL e no e-mail.
- [Tema claro/escuro e contraste] → texto só em `--ap-text`/`--ap-muted` sobre `--ap-surface-2`; teste de contraste nas 12 combinações de tema, como o da barra lateral.
- [Busca e dados só no que está carregado] → o contador deixa explícito "N de M" e o rodapé avisa o limite; busca no servidor fica para depois, se precisar.
- [Testes E2E atuais] → títulos e `data-testid` preservados; rodar os E2E de gate e de auditoria.

## Migration Plan

Só interface: sem dados nem rotas. Reverter é desfazer o commit.
