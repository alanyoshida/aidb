# Spec Delta

## MODIFIED Requirements

### Requirement: Auditoria das decisões do gate
O portal SHALL registrar toda decisão do gate — aprovada, recusada pelo editor, bloqueada automaticamente ou liberada por a conexão estar em modo `schema_admin` — com autor (quando houver), SQL, conexão, classificação e timestamp, e SHALL exibir esse histórico na auditoria do sistema para admins.

#### Scenario: Histórico visível na página do sistema
- **WHEN** um admin abre a auditoria do sistema após uma aprovação e um bloqueio
- **THEN** o histórico do gate lista ambos os eventos com SQL, decisão, autor e data

#### Scenario: DDL liberada fica no histórico
- **WHEN** o agente executa `DROP TABLE clientes_antiga` numa conexão ativa em modo `schema_admin`
- **THEN** o histórico do gate lista a statement com a classificação `bloqueada` e a indicação de que foi liberada pelo modo `schema_admin`
