## ADDED Requirements

### Requirement: API do agente exige o token de serviço do sistema
A API HTTP do agente de cada sistema SHALL atender apenas chamadas que apresentem o token de serviço daquele sistema, recusando as demais com 401 antes de executar qualquer ação. A conferência do token SHALL ser feita em tempo constante. O portal SHALL apresentar o token do sistema em toda chamada que faz ao agente.

#### Scenario: Chamada sem token é recusada
- **WHEN** um cliente chama qualquer rota da API do agente de um sistema sem apresentar token
- **THEN** a resposta é 401 e nenhuma sessão é criada, listada ou alterada

#### Scenario: Chamada com token errado é recusada
- **WHEN** um cliente chama a API do agente de um sistema apresentando um token diferente do token daquele sistema, inclusive o token de outro sistema
- **THEN** a resposta é 401

#### Scenario: Pedido de permissão não é respondido sem token
- **WHEN** um cliente sem o token do sistema tenta responder um pedido de permissão pendente do agente
- **THEN** a resposta é 401 e o pedido continua pendente, aguardando a decisão que vem pelo portal

#### Scenario: Fluxo de eventos não é lido sem token
- **WHEN** um cliente sem o token do sistema abre o fluxo de eventos do agente
- **THEN** a resposta é 401 e nenhum evento de conversa é entregue

#### Scenario: Portal conversa com o agente normalmente
- **WHEN** o portal cria uma sessão, envia um prompt, acompanha os eventos, interrompe a execução ou responde um pedido de permissão de um sistema
- **THEN** cada chamada leva o token daquele sistema e é atendida como antes, incluindo o streaming dos eventos
