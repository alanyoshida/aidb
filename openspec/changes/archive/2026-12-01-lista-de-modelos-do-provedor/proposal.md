# Proposal

## Why

Na página Provedores de LLM, os modelos de cada provedor aparecem como um único parágrafo com os ids separados por vírgula; um provedor como o OpenRouter tem centenas, e o card vira um paredão de texto impossível de ler ou de pesquisar.

## What Changes

- Os modelos de cada provedor passam a ser exibidos como **uma lista**, um modelo por linha, numa **área de altura fixa com rolagem**.
- Uma **caixa de busca** filtra a lista pelas palavras digitadas (todas ao mesmo tempo, sem diferenciar maiúsculas), com o contador "N de M"; o título mostra o total de modelos.
- Sem modelos cadastrados, a lista informa isso e aponta a ação "Buscar modelos".

Fora de escopo: escolher, ordenar ou remover modelos pela lista, e a seleção de modelo na criação do sistema.

## Capabilities

### New Capabilities

### Modified Capabilities
- `llm-provider-catalog`: a listagem dos modelos de um provedor passa a ser uma lista pesquisável e rolável.

## Impact

- Novo componente `portal/appaiforge/ui/searchable_list.py`, usado por `ui/admin.py` (painel de provedores), e estilo `af-list` em `ui/theme.py`.
- Sem mudança de dados, rotas ou permissões; nenhum teste E2E depende do texto antigo "modelos: …".
