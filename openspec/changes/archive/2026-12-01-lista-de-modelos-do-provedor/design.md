# Design

## Context

- `ui/admin.py:_llm_keys_panel` mostra os modelos de cada provedor numa única `ui.label` com `', '.join(models)`; provedores descobertos têm centenas de ids.
- O log de auditoria (change `auditoria-em-formato-de-log`) já resolveu rolagem e busca com um `ui.html` escapado dentro de um contêiner estável.

## Goals / Non-Goals

**Goals:** lista legível, com rolagem de altura fixa e busca, sem custo de centenas de elementos.
**Non-Goals:** escolher, ordenar ou editar modelos pela lista.

## Decisions

**D1 — Componente `ui/searchable_list.py`.** `render_searchable_list(itens, título, testid, texto vazio)`: título com o total, busca (debounce, limpar) e contador "N de M" fora da rolagem; os itens num contêiner rolável criado uma vez. A busca exige todos os termos, sem diferenciar maiúsculas, a mesma regra do log. Componente genérico para servir a outras listas longas.

**D2 — Um `ui.html` escapado por lista**, com `html.escape` em cada id (centenas de `ui.label` pesariam no cliente). Estilo `af-list` só com tokens do tema: altura máxima de 14 rem, fonte monoespaçada, texto em `--ap-text` sobre `--ap-surface-2` (contraste testado nas 12 combinações).

**D3 — Acessibilidade.** O contêiner é `tabindex=0`, `role=region` e `aria-label` com o título, para rolar pelo teclado; o campo de busca tem `aria-label`.

## Risks / Trade-offs

- [`ui.html` sem sanitização] → todo id passa por `html.escape`; teste com `<script>`, aspas e `&`.
- [Busca só no que está carregado] → a lista já contém todos os modelos do provedor; o contador mostra o total.

## Migration Plan

Só interface; reverter é desfazer o commit.
