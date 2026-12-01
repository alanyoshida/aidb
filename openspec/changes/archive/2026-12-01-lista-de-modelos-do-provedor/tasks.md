# Tasks

## 1. Lista de modelos

- [x] 1.1 Criar `ui/searchable_list.py` e o estilo `af-list` em `ui/theme.py`. Verificar: `tests/unit/test_searchable_list.py` (busca por todos os termos, escape, uma linha por modelo, altura fixa com rolagem e contraste nas 12 combinações).
- [x] 1.2 Usar o componente em `ui/admin.py:_llm_keys_panel` no lugar do parágrafo "modelos: …". Verificar: no navegador, o OpenRouter mostra o total, a busca e uma lista de altura fixa que rola; a busca filtra e o contador acompanha.

## 2. Verificação final

- [x] 2.1 Teste E2E: provedor com muitos modelos, rolagem, busca e contador. Verificar: `uv run pytest tests/e2e -k modelos` e `tests/e2e/test_llm_keys.py` seguem verdes.
- [x] 2.2 `uv run pytest tests/unit tests/bdd` e `openspec validate lista-de-modelos-do-provedor`. Verificar: sem falhas.

## Workflow follow-up

- Arquivar a change na mesma branch antes da PR e atualizar `docs/guia-de-uso.md`.
