## MODIFIED Requirements

### Requirement: Token de serviço do harness por sistema
O portal SHALL gerar um token de serviço aleatório para cada sistema com agente e guardá-lo cifrado. O token SHALL NOT ser entregue ao container do sistema por nenhum caminho: o container SHALL receber, fora do arquivo de perfil, apenas o resumo SHA-256 do token, com o qual o supervisor confere o token apresentado. O resumo SHALL NOT ser aceito como token. O resumo SHALL NOT estar no ambiente da app gerada nem no ambiente do agente servido pelo proxy do supervisor.

#### Scenario: Cada sistema tem o próprio token
- **WHEN** dois sistemas com agente são provisionados
- **THEN** cada container recebe o resumo de um token diferente, e o token de um não é aceito pelo agente do outro

#### Scenario: Token estável entre reprovisionamentos
- **WHEN** um sistema é reprovisionado
- **THEN** o container novo recebe o resumo do mesmo token que o portal já guardava para aquele sistema

#### Scenario: Token não aparece no perfil entregue
- **WHEN** o perfil entregue ao container é inspecionado
- **THEN** ele não contém o token nem o resumo, apenas a forma de autenticação declarada

#### Scenario: Token não está no ambiente entregue ao container
- **WHEN** o portal provisiona um sistema com agente
- **THEN** o ambiente entregue ao driver de container não contém o token, apenas o resumo SHA-256 dele

#### Scenario: Processo criado por exec não obtém o token
- **WHEN** um processo é criado no container do sistema por exec do runtime de containers e lista o próprio ambiente
- **THEN** o token do harness não aparece nele

#### Scenario: Resumo não abre a API do agente
- **WHEN** um cliente chama a API do agente apresentando como token o resumo que o container recebeu
- **THEN** a chamada é recusada com 401

#### Scenario: Container reiniciado volta a autenticar
- **WHEN** o container de um sistema com agente reinicia sem ser reprovisionado
- **THEN** o supervisor volta a conferir o token do sistema sem nenhuma ação do portal

#### Scenario: App gerada não herda o token
- **WHEN** o supervisor sobe a app gerada
- **THEN** o ambiente da app não contém o token do harness nem o resumo dele

#### Scenario: Ambiente do supervisor não é legível por outro processo
- **WHEN** um processo do mesmo usuário, dentro do container, tenta ler o ambiente do supervisor pelo `/proc`
- **THEN** a leitura é negada

### Requirement: Perfil declara como o agente é autenticado
O perfil SHALL declarar a forma de autenticação da API do agente: conferida pelo próprio agente, que recebe do supervisor o resumo do token, ou conferida por um proxy do supervisor à frente do agente, caso em que o perfil declara também a porta interna do agente e o nome da variável pela qual o agente recebe a credencial interna.

#### Scenario: Agente que confere o próprio token
- **WHEN** o perfil declara que o agente confere o token
- **THEN** o supervisor entrega o resumo do token ao processo do agente, e a nenhum outro processo, e o agente confere o token apresentado contra o resumo

#### Scenario: Agente atrás do proxy do supervisor
- **WHEN** o perfil declara que a autenticação é feita pelo proxy do supervisor
- **THEN** o supervisor atende a porta do harness, confere o token contra o resumo e repassa a chamada ao agente, que escuta apenas em loopback, na porta interna declarada

#### Scenario: Credencial interna muda a cada boot
- **WHEN** o container de um sistema com agente atrás do proxy reinicia
- **THEN** a credencial entre o proxy e o agente é diferente da do boot anterior, e nunca é igual ao token do sistema nem ao resumo dele

### Requirement: Agente não sobe sem autenticação
O supervisor SHALL NOT subir o agente quando o resumo do token do harness não foi entregue ao container, quando o resumo entregue é malformado ou quando o perfil não declara a forma de autenticação, registrando a falha.

#### Scenario: Container sem token
- **WHEN** o container de um sistema com agente inicia sem o resumo do token do harness
- **THEN** o supervisor não sobe o agente, registra a falha e a app do sistema sobe normalmente

#### Scenario: Resumo malformado
- **WHEN** o container de um sistema com agente inicia com um valor que não é um resumo SHA-256 no lugar do resumo do token
- **THEN** o supervisor não sobe o agente, registra a falha e a app do sistema sobe normalmente

#### Scenario: Token em claro na variável antiga é ignorado
- **WHEN** o container inicia com o token em claro na variável de ambiente usada antes desta mudança e sem o resumo
- **THEN** o supervisor não lê essa variável e não sobe o agente

#### Scenario: Perfil sem forma de autenticação
- **WHEN** o perfil entregue ao container não declara a forma de autenticação da API do agente
- **THEN** o supervisor não sobe o agente e registra a falha
