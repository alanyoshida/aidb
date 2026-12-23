## ADDED Requirements

### Requirement: Token de serviço do harness por sistema
O portal SHALL gerar um token de serviço aleatório para cada sistema com agente, guardá-lo cifrado e entregá-lo ao container do sistema fora do arquivo de perfil. O token SHALL NOT estar no ambiente da app gerada nem no ambiente do agente servido pelo proxy do supervisor.

#### Scenario: Cada sistema tem o próprio token
- **WHEN** dois sistemas com agente são provisionados
- **THEN** cada container recebe um token diferente, e o token de um não é aceito pelo agente do outro

#### Scenario: Token estável entre reprovisionamentos
- **WHEN** um sistema é reprovisionado
- **THEN** o container novo recebe o mesmo token que o portal já guardava para aquele sistema

#### Scenario: Token não aparece no perfil entregue
- **WHEN** o perfil entregue ao container é inspecionado
- **THEN** ele não contém o token, apenas a forma de autenticação declarada

#### Scenario: App gerada não herda o token
- **WHEN** o supervisor sobe a app gerada
- **THEN** o ambiente da app não contém o token do harness

#### Scenario: Ambiente do supervisor não é legível por outro processo
- **WHEN** um processo do mesmo usuário, dentro do container, tenta ler o ambiente do supervisor pelo `/proc`
- **THEN** a leitura é negada

### Requirement: Perfil declara como o agente é autenticado
O perfil SHALL declarar a forma de autenticação da API do agente: conferida pelo próprio agente, que recebe o token do supervisor, ou conferida por um proxy do supervisor à frente do agente, caso em que o perfil declara também a porta interna do agente e o nome da variável pela qual o agente recebe a credencial interna.

#### Scenario: Agente que confere o próprio token
- **WHEN** o perfil declara que o agente confere o token
- **THEN** o supervisor entrega o token ao processo do agente, e a nenhum outro processo

#### Scenario: Agente atrás do proxy do supervisor
- **WHEN** o perfil declara que a autenticação é feita pelo proxy do supervisor
- **THEN** o supervisor atende a porta do harness, confere o token e repassa a chamada ao agente, que escuta apenas em loopback, na porta interna declarada

#### Scenario: Credencial interna muda a cada boot
- **WHEN** o container de um sistema com agente atrás do proxy reinicia
- **THEN** a credencial entre o proxy e o agente é diferente da do boot anterior, e nunca é igual ao token do sistema

### Requirement: Agente não sobe sem autenticação
O supervisor SHALL NOT subir o agente quando o token do harness não foi entregue ao container ou quando o perfil não declara a forma de autenticação, registrando a falha.

#### Scenario: Container sem token
- **WHEN** o container de um sistema com agente inicia sem o token do harness
- **THEN** o supervisor não sobe o agente, registra a falha e a app do sistema sobe normalmente

#### Scenario: Perfil sem forma de autenticação
- **WHEN** o perfil entregue ao container não declara a forma de autenticação da API do agente
- **THEN** o supervisor não sobe o agente e registra a falha
