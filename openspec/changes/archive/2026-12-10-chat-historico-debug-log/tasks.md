# Tasks

## 1. Histórico do chat com a árvore de spans no Debug log

- [x] 1.1 Escrever em `portal/tests/e2e/test_chat.py` um teste que roda um pedido, recarrega a página e verifica: com Debug desligado, a resposta do agente está visível e nenhuma linha `agent.run` aparece; ao ligar o Debug, a linha `agent.run` aparece sem recarregar e o comando do harness fake (sem `call_id`) continua aparecendo. Verificação: o teste falha contra o código atual no stack E2E (porta 8081).
- [x] 1.2 Em `portal/appaiforge/ui/chat.py`, fazer o histórico de uma execução concluída sempre renderizar os eventos gravados; com spans persistidos, pular as linhas de comando e arquivo alterado cujo `call_id` já tem span de ferramenta e desenhar a árvore depois dos eventos, com a mesma marcação de debug das linhas de comando. Verificação: o teste 1.1 passa no stack E2E.
- [x] 1.3 Rodar `tests/e2e/test_chat.py` inteiro e `uv run pytest tests/unit tests/bdd` sem regressão, e limpar os containers de teste criados pelo E2E (listar, conferir que nenhum é sistema real, remover pelo nome). Verificação: saída dos testes verde e `docker ps -a` sem containers do teste.

## Workflow follow-up

- Arquivar a change com `openspec archive chat-historico-debug-log` antes do PR.
- Abrir o PR contra `main`.
