# Spec Delta

## MODIFIED Requirements

### Requirement: Debug log do chat reflete o rastreamento quando disponível
O Debug log de uma sessão de chat SHALL exibir a árvore de spans da execução correspondente sempre que houver spans persistidos para aquela execução, independente de qualquer backend de observabilidade externo estar configurado ou não. Quando não houver spans persistidos para aquela execução, o Debug log SHALL continuar exibindo o comportamento atual baseado em eventos em memória, sem regressão.

#### Scenario: Debug log com stack habilitado
- **WHEN** o usuário abre o Debug log de uma sessão cuja execução já aconteceu e produziu spans persistidos
- **THEN** o Debug log exibe a árvore de spans daquela execução, incluindo consultas ao banco, chamadas de ferramenta e chamadas de LLM associadas, lendo da tabela de spans em Postgres, sem consultar nenhum backend de observabilidade externo

#### Scenario: Debug log sem stack habilitado
- **WHEN** o usuário abre o Debug log de uma sessão cuja execução não produziu nenhum span persistido
- **THEN** o Debug log exibe os eventos em memória da execução, como hoje

#### Scenario: Árvore de spans oculta com o modo debug desligado
- **WHEN** o usuário reabre uma sessão cuja execução concluída produziu spans persistidos, com o modo debug desligado
- **THEN** o chat exibe as mensagens do agente daquela execução e não exibe nenhuma linha da árvore de spans

#### Scenario: Árvore de spans sem duplicar o detalhe técnico
- **WHEN** o usuário liga o modo debug numa sessão reaberta cuja execução produziu spans persistidos
- **THEN** o chat exibe a árvore de spans daquela execução, não repete como linha de evento um comando ou arquivo alterado que já aparece como span de ferramenta na árvore, continua exibindo os que não têm span correspondente, e as mensagens do agente continuam visíveis
