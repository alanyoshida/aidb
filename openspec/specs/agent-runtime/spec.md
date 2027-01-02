# agent-runtime Specification

## Purpose

Define qual agente de código roda no container de um sistema e como esse runtime é descrito de forma declarativa — comando, configuração, credencial e caminhos — para que a plataforma suporte mais de um agente sem alterar o provisionamento, a supervisão do container ou as camadas de confinamento construídas sobre ele.

## Requirements

### Requirement: Perfil de runtime por sistema
Cada sistema SHALL ter exatamente um perfil de runtime de agente, determinado no provisionamento, que identifica qual agente roda no seu container. O perfil SHALL ser a fonte única consultada para montar e supervisionar esse runtime.

#### Scenario: Sistema provisionado tem perfil definido
- **WHEN** um sistema é provisionado
- **THEN** o perfil de runtime do seu agente está determinado e é consultável, e o container sobe com o agente que o perfil identifica

#### Scenario: Perfil padrão da plataforma
- **WHEN** um sistema é criado sem que um perfil seja informado
- **THEN** o sistema recebe o perfil padrão da plataforma

### Requirement: Conteúdo declarativo do perfil
O perfil SHALL declarar tudo que a plataforma precisa saber para executar o agente: o comando e o diretório de trabalho, a imagem de container em que o agente roda, o caminho e o formato do arquivo de configuração do agente, o nome da variável de ambiente pela qual o agente recebe sua credencial de LLM, a porta em que o agente atende o portal, e os caminhos que o agente precisa ler e escrever.

#### Scenario: Provisionamento monta o container a partir do perfil
- **WHEN** o portal provisiona o container de um sistema
- **THEN** a imagem do container, o arquivo de configuração do agente, a variável de credencial e a porta esperada do agente vêm do perfil, e não de valores fixados para um agente específico

#### Scenario: Caminhos de leitura e escrita declarados
- **WHEN** o perfil de um agente é consultado
- **THEN** ele informa quais caminhos aquele agente precisa ler e quais precisa escrever, de modo que camadas de confinamento posteriores possam derivar política a partir dele sem conhecer o agente

#### Scenario: Imagem de container declarada no perfil
- **WHEN** dois sistemas usam perfis de agente diferentes
- **THEN** cada um sobe com a imagem de container que o seu próprio perfil declara, mesmo que as duas imagens sejam diferentes

### Requirement: Perfil entregue ao container sem segredo
O portal SHALL entregar o perfil ao container pelo diretório de configuração do agente, montado somente-leitura e fora do workspace. O perfil entregue SHALL conter apenas o nome da variável de credencial, nunca o valor de nenhum segredo.

#### Scenario: Perfil não carrega segredo
- **WHEN** o perfil entregue ao container é inspecionado
- **THEN** ele não contém chave de provedor, senha de conexão nem qualquer outro segredo, apenas o nome da variável onde a credencial é esperada

#### Scenario: Perfil não é gravável pelo agente
- **WHEN** o agente tenta alterar o perfil entregue
- **THEN** a alteração é recusada, porque o diretório de configuração é montado somente-leitura

### Requirement: Supervisão dirigida pelo perfil
O supervisor do container SHALL subir e manter o agente conforme o perfil entregue, e SHALL NOT embutir o comando, o diretório de trabalho ou a porta de nenhum agente específico.

#### Scenario: Agente sobe conforme o perfil
- **WHEN** o container de um sistema inicia
- **THEN** o supervisor executa o agente com o comando, o diretório de trabalho e a porta declarados no perfil

#### Scenario: Perfil ausente ou ilegível é falha explícita
- **WHEN** o container inicia sem perfil legível
- **THEN** o supervisor não sobe nenhum agente e a falha fica registrada, em vez de recorrer silenciosamente a um agente padrão embutido

### Requirement: Conjunto de perfis extensível
O conjunto de perfis da plataforma SHALL ser extensível: registrar um perfil novo SHALL habilitar o agente correspondente sem exigir alteração no provisionamento do container, no supervisor ou nas camadas de confinamento.

#### Scenario: Perfil novo habilita agente novo
- **WHEN** um perfil de agente novo é registrado na plataforma
- **THEN** um sistema pode ser provisionado com esse perfil e seu container sobe o agente correspondente, sem que o provisionamento ou o supervisor sejam alterados para conhecê-lo

### Requirement: Driver do portal dirigido pelo perfil
O componente do portal que executa e acompanha uma sessão do agente de um sistema SHALL se conectar ao endereço e usar o protocolo que o perfil daquele sistema declara, e não um endereço ou protocolo fixado para toda a plataforma.

#### Scenario: Dois sistemas com perfis diferentes executam concorrentemente
- **WHEN** dois sistemas com perfis de agente diferentes têm execuções em andamento ao mesmo tempo
- **THEN** cada execução se conecta ao endereço e usa o protocolo que o perfil do seu próprio sistema declara, sem que um sistema afete a conexão usada pelo outro

#### Scenario: Porta de conexão do agente vem do perfil
- **WHEN** o portal precisa se conectar ao agente de um sistema para iniciar ou acompanhar uma execução
- **THEN** a porta usada é a que o perfil daquele sistema declara, e não um valor único fixado para toda a plataforma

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

### Requirement: Conversa não dispara instalação de pacotes
Abrir uma conversa SHALL NOT fazer o agente instalar pacotes por conta própria. O agente SHALL continuar podendo instalar pacotes para a app.

#### Scenario: Primeira conversa no OpenCode
- **WHEN** a primeira conversa de um sistema com OpenCode é aberta, com o npm alcançável
- **THEN** nenhum pacote é instalado na configuração do agente, e o processador volta ao repouso

#### Scenario: Comandos do OpenSpec continuam disponíveis
- **WHEN** o container inicia ou reinicia
- **THEN** os comandos do OpenSpec do workspace estão expostos ao agente
