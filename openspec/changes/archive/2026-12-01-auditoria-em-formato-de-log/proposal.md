# Proposal

## Why

A seção Auditoria do sistema lista as decisões do gate e as ações de gestão como linhas soltas de texto, sem alinhamento, sem busca e sem limite de altura: com muitos registros a página cresce sem fim e achar um evento exige rolar e ler tudo. Um registro de auditoria deve ser lido como um log: denso, alinhado, pesquisável e rolável.

## What Changes

- As linhas de auditoria passam a ter **aspecto de log**: fonte monoespaçada, uma linha por registro com horário, etiqueta do tipo (ação ou decisão), descrição e autor/origem, e uma marca lateral por gravidade.
- A lista fica numa **área com altura limitada que rola**, mantendo título e busca sempre visíveis; a página deixa de crescer com o número de registros.
- Uma **caixa de busca** filtra as linhas pelo texto (todos os termos, sem diferenciar maiúsculas), com contador "N de M".
- O limite de registros carregados sobe (500 de gestão, 200 do gate) e a lista informa quando há mais.
- As atualizações automáticas deixam de mandar a rolagem de volta ao topo.
- Vale para o Gate de destrutivas e as Ações de gestão da seção Auditoria do sistema e para a Auditoria de gestão da Administração (que mantém seus filtros de autor, recurso e ação).

Fora de escopo: o bloco Uso de tokens, exportação, filtro por data, paginação no servidor e atualização por push.

## Capabilities

### New Capabilities
- `audit-log-view`: como os registros de auditoria são exibidos no portal — formato de log, rolagem, busca e atualização sem perder a posição.

### Modified Capabilities

## Impact

- Novo componente de interface `portal/appaiforge/ui/audit_log.py`, usado por `ui/system_detail.py` (gate e gestão) e `ui/admin.py` (auditoria de gestão), e estilo do log em `ui/theme.py`.
- Sem mudança de dados, rotas, permissões ou do que é gravado na auditoria.
- Os testes E2E que procuram os títulos "Gate de destrutivas" e "Ações de gestão" e o `data-testid` das decisões do gate precisam continuar valendo.
