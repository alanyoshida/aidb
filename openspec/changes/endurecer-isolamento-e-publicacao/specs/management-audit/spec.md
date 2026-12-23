## ADDED Requirements

### Requirement: Segredos mascarados em qualquer nível dos detalhes
O registro de auditoria SHALL mascarar segredos nos detalhes de um evento em qualquer nível de aninhamento, tanto pelo nome do campo quanto pelo formato do valor, como a senha dentro de um endereço de conexão.

#### Scenario: Senha dentro de um campo aninhado
- **WHEN** um evento é registrado com um endereço de conexão que contém senha, dentro de uma lista ou de um objeto
- **THEN** a senha é gravada mascarada
