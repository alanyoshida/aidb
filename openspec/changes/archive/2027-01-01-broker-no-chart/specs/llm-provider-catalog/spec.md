## MODIFIED Requirements

### Requirement: Provisão do provedor ao agente do sistema
O portal SHALL provisionar ao agente do sistema o provedor escolhido, informando a configuração do provedor — para OpenAI-compatible, o endpoint compatível com a base_url e os modelos — e a credencial correspondente, com o nome da variável de onde o agente a lê.

#### Scenario: Sistema usa provedor OpenAI-compatible
- **WHEN** um sistema é provisionado com um provedor OpenAI-compatible
- **THEN** o agente do sistema recebe a configuração com a base_url e a credencial do provedor, e chama o provedor com ela
