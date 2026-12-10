# Proposal

## Why

Ao reabrir uma conversa já concluída (recarregar a página, trocar de sessão ou voltar ao chat), o chat mostra só a árvore de spans da execução (`• agent.run (…ms)`, `• tool.bash …`) no lugar das respostas do agente, e essa árvore aparece mesmo com a chave Debug desligada. O editor perde a resposta e vê detalhe técnico que deveria ficar escondido. Isso aparece com qualquer provedor sempre que há spans persistidos, que é o caso padrão desde que a telemetria passou a gravar no Postgres.

## What Changes

- Ao reabrir uma conversa, o chat SEMPRE exibe as mensagens do agente e os marcadores de transição de cada execução concluída, haja ou não spans persistidos.
- A árvore de spans passa a fazer parte do Debug log: fica oculta com a chave Debug desligada e aparece quando o editor a liga, sem recarregar a página.
- Quando há spans persistidos, um comando ou arquivo alterado que já aparece como span de ferramenta na árvore não é repetido como linha de evento no Debug log. Os demais (sem span correspondente) continuam aparecendo, como hoje.

Fora de escopo: o conteúdo e o formato de cada linha da árvore de spans, a retenção dos spans e a exibição durante a execução ao vivo (que já respeita a chave Debug).

## Capabilities

### New Capabilities

### Modified Capabilities
- `agent-telemetry`: o requisito "Debug log do chat reflete o rastreamento quando disponível" passa a dizer que a árvore de spans fica atrás da chave Debug e não substitui a conversa.
- `agent-harness`: o requisito "Detalhe técnico da execução atrás do modo debug" ganha o cenário de uma conversa reaberta.

## Impact

- `portal/appaiforge/ui/chat.py`: `_load_run_trace_or_events` e `_load_run_events` (montagem do histórico de uma execução concluída).
- Testes: um E2E em `portal/tests/e2e/test_chat.py` que reabre a conversa e verifica a resposta visível e a árvore só com Debug ligado.
- Sem mudança de dados, rotas, permissões ou do que é gravado na telemetria.
