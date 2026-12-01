# Tasks

## 1. Componente de log

- [x] 1.1 Criar `portal/appaiforge/ui/audit_log.py` com `LogLine`, a montagem do HTML escapado por linha e a busca por termos (todos, sem diferenciar maiúsculas). Verificar: testes unitários da busca e do escape (`<script>`, aspas, `&`, SQL com `<`), e da assinatura que evita re-renderizar sem mudança.
- [x] 1.2 `render_log(...)` com título/subtítulo, caixa de busca (debounce, limpar), contador "N de M", contêiner rolável estável (`tabindex`, `aria-label`), rodapé de limite e `refresh()` por timer. Verificar: no navegador, com 300 linhas a página não cresce, a rolagem sobrevive à atualização e a busca continua aplicada.
- [x] 1.3 Estilo do log em `ui/theme.py` (fonte monoespaçada, barra lateral por gravidade, etiqueta em `--ap-text`). Verificar: teste de contraste do texto sobre `--ap-surface-2` nas 12 combinações de tema.

## 2. Aplicação nas telas

- [x] 2.1 Gate de destrutivas (`_render_gate_history`) usando o componente: 200 decisões, gravidade por decisão (bloqueada, recusada, aprovada, liberada), `data-testid="gate-decision:<decisão>"` por linha e o título preservado. Verificar: E2E `test_gate.py` e `test_db_gate_e2e.py` seguem verdes.
- [x] 2.2 Ações de gestão (`_render_management_audit`) usando o componente com até 500 registros e o título preservado. Verificar: E2E `test_gate.py` (procura "Ações de gestão") segue verde e o navegador mostra o log com busca.
- [x] 2.3 Auditoria de gestão da Administração (`ui/admin.py:_audit_panel`) com o componente, mantendo os filtros de autor, recurso e ação (`data-testid` preservados) que recarregam a lista antes da busca. Verificar: E2E `test_admin_users.py` e o navegador com filtro e busca juntos.

## 3. Verificação final

- [x] 3.1 Teste E2E novo: gerar registros, ver o log, buscar um termo, conferir o contador, rolar e limpar a busca. Verificar: `uv run pytest tests/e2e -k log` no stack E2E.
- [x] 3.2 `uv run pytest tests/unit tests/bdd` e `openspec validate auditoria-em-formato-de-log`. Verificar: ambos sem falhas.

## Workflow follow-up

- Arquivar a change na mesma branch antes da PR.
- Atualizar `docs/guia-de-uso.md` com a busca e a rolagem da Auditoria.
