## ADDED Requirements

### Requirement: Execução sempre chega a um estado final
O portal SHALL encerrar toda execução iniciada, mesmo quando o agente não responde ou ocorre um erro interno, e SHALL seguir com a próxima da fila. Se o agente ainda estiver subindo, o portal SHALL esperar por ele por um tempo limitado antes de desistir.

#### Scenario: Agente ainda subindo
- **WHEN** um pedido é enviado enquanto o container do sistema está subindo, e o agente responde dentro do prazo de espera
- **THEN** a execução acontece normalmente

#### Scenario: Agente fora do ar
- **WHEN** o agente não responde dentro do prazo de espera
- **THEN** a execução termina como falha, com um aviso no chat para tentar de novo, e o sistema deixa de aparecer ocupado

#### Scenario: Erro interno antes de acionar o agente
- **WHEN** um erro inesperado interrompe a execução antes de ela chegar ao agente
- **THEN** a execução termina como falha e a próxima da fila começa
