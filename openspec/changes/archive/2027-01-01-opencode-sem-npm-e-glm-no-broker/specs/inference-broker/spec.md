## ADDED Requirements

### Requirement: GLM pelo broker
O portal SHALL cadastrar o GLM no backend de LLM com o tipo próprio da Z.ai, de modo que os parâmetros que o agente envia para esse provedor sejam aceitos.

#### Scenario: OpenCode com GLM
- **WHEN** o agente pede uma resposta ao GLM com o parâmetro `thinking`, pelo broker
- **THEN** o pedido chega à Z.ai, no endereço configurado

#### Scenario: Claude Code com raciocínio ligado
- **WHEN** o agente pede ao GLM uma resposta com raciocínio, pelo dialeto da Anthropic
- **THEN** o pedido é aceito, sem o nível de raciocínio, que a Z.ai não oferece
