# external-api-gateway Specification

## Purpose
Define o gateway de saída de cada sistema: o intermediário que recebe as chamadas da app, acrescenta a credencial do segredo e as repassa ao destino cadastrado, para que o valor do segredo nunca exista no container do sistema.

## Requirements

### Requirement: Segredo fora do container do sistema
O portal SHALL entregar o valor de um segredo externo somente ao gateway do sistema, quando ele pedir, e SHALL NOT entregá-lo ao container do sistema, em variável de ambiente, arquivo, argumento de processo ou configuração do agente. O valor SHALL NOT existir no ambiente nem nos arquivos do container do gateway.

#### Scenario: Ambiente do container não contém o segredo
- **WHEN** o ambiente, os arquivos de configuração e os processos do container de um sistema com um segredo ativo são inspecionados
- **THEN** o valor do segredo não aparece; a variável `EXTERNAL_API_<ALIAS>` traz apenas um endereço local

#### Scenario: Configuração do container do gateway
- **WHEN** a configuração do container do gateway é inspecionada
- **THEN** o valor do segredo não aparece

### Requirement: Injeção da credencial no caminho de saída
O gateway SHALL receber da app uma requisição HTTP dirigida a um alias, SHALL repassá-la por HTTPS ao destino cadastrado para aquele alias acrescentando o cabeçalho de autenticação do segredo, e SHALL devolver à app a resposta do destino, com status, cabeçalhos e corpo. O gateway SHALL descartar da requisição da app qualquer cabeçalho com o mesmo nome do cabeçalho de autenticação e SHALL NOT devolver à app nenhum cabeçalho ou corpo que contenha o valor do segredo.

#### Scenario: Chamada autenticada
- **WHEN** a app envia `POST /v1/chat/completions` ao endereço local do alias `openai`
- **THEN** o destino recebe a mesma requisição em `https://api.openai.com/v1/chat/completions` com o cabeçalho de autenticação do segredo, e a app recebe a resposta do destino

#### Scenario: Credencial enviada pela app é descartada
- **WHEN** a app envia a requisição com um cabeçalho de autenticação próprio
- **THEN** o gateway o substitui pelo do segredo e o destino recebe só a credencial injetada

#### Scenario: Alias desconhecido ou inativo
- **WHEN** a app chama um alias que não está ativo no sistema
- **THEN** o gateway responde com erro informando que a API não está disponível, sem contatar nenhum destino

### Requirement: Segredo preso ao destino cadastrado
O gateway SHALL enviar o segredo somente ao host, à porta e sob o prefixo de caminho do destino cadastrado, verificando o certificado TLS do destino, e SHALL NOT seguir redirecionamentos por conta própria nem permitir que a requisição da app altere o destino.

#### Scenario: Tentativa de mudar o destino
- **WHEN** a app envia uma requisição com um caminho ou cabeçalho que tenta dirigir a chamada a outro host
- **THEN** o gateway mantém o destino cadastrado ou recusa a requisição, e o segredo não é enviado a outro host

#### Scenario: Redirecionamento do destino
- **WHEN** o destino responde com um redirecionamento
- **THEN** o gateway devolve o redirecionamento à app sem segui-lo

#### Scenario: Certificado inválido
- **WHEN** o destino apresenta um certificado TLS inválido
- **THEN** o gateway recusa a chamada e não envia o segredo

### Requirement: Uso somente pela app
O gateway SHALL estar ao alcance da app gerada e SHALL NOT estar entre os destinos de rede liberados aos processos do agente. O gateway SHALL atender apenas dentro do sistema a que pertence.

#### Scenario: App alcança o gateway
- **WHEN** a app gerada chama o endereço local de um alias ativo
- **THEN** a chamada é atendida

#### Scenario: Agente não alcança o gateway
- **WHEN** um processo do agente tenta conectar no endereço local do gateway
- **THEN** a conexão é negada pelo confinamento do agente

### Requirement: Limite de chamadas por sistema
O gateway SHALL aplicar, por alias, o limite de chamadas por minuto definido na autorização e SHALL recusar as chamadas excedentes com uma resposta de limite atingido que informe quando tentar de novo, sem contatar o destino.

#### Scenario: Limite atingido
- **WHEN** a app faz, em um minuto, mais chamadas que o limite autorizado
- **THEN** as chamadas excedentes recebem a resposta de limite atingido e não chegam ao destino

### Requirement: Respostas em streaming
O gateway SHALL repassar à app as respostas em streaming do destino à medida que chegam, sem acumular o corpo inteiro, e SHALL encerrar a chamada ao destino quando a app encerrar a conexão.

#### Scenario: Resposta em fluxo
- **WHEN** o destino envia uma resposta em eventos ao longo de vários segundos
- **THEN** a app recebe cada trecho assim que o gateway o recebe

#### Scenario: App cancela
- **WHEN** a app fecha a conexão no meio de uma resposta em streaming
- **THEN** o gateway encerra a chamada ao destino

### Requirement: Registro das chamadas
O gateway SHALL registrar no portal cada chamada com o sistema, o alias, o nome do segredo, o método, o caminho sem a query string, o status, os tamanhos, a duração e o desfecho (atendida, recusada por limite, recusada por indisponibilidade, recusada por falta de credencial ou falha do destino), e SHALL NOT registrar corpos, cabeçalhos nem o valor do segredo. O portal SHALL exibir esse registro na Auditoria do sistema a quem o gerencia.

#### Scenario: Chamada atendida aparece na auditoria
- **WHEN** a app faz uma chamada atendida pelo alias `openai`
- **THEN** a Auditoria do sistema mostra uma linha com o horário, o alias, o método, o caminho, o status e a duração

#### Scenario: Recusa por limite aparece na auditoria
- **WHEN** uma chamada é recusada por limite
- **THEN** a Auditoria do sistema mostra a recusa com o alias e o motivo

### Requirement: Registro isolado por sistema e sem efeito na chamada
O registro SHALL ser gravado no sistema a que a chave do gateway pertence. Uma falha ao registrar SHALL NOT impedir nem atrasar a chamada. Um registro com conteúdo inválido SHALL NOT impedir a gravação dos demais.

#### Scenario: Portal indisponível para o registro
- **WHEN** o gateway não consegue falar com o portal para registrar uma chamada
- **THEN** a chamada da app é atendida normalmente

#### Scenario: Registro com conteúdo inválido no lote
- **WHEN** a app chama um caminho com um caractere que o banco não aceita
- **THEN** essa chamada e as demais do mesmo lote são registradas

### Requirement: Falhas sem vazar o segredo
O gateway SHALL responder à app com um erro próprio quando o destino estiver inalcançável ou exceder o tempo de resposta, e SHALL NOT incluir o valor do segredo em nenhuma mensagem de erro, log ou registro.

#### Scenario: Destino fora do ar
- **WHEN** o destino não responde
- **THEN** a app recebe um erro de indisponibilidade do gateway, sem o valor do segredo, e a falha é registrada

### Requirement: Acesso à internet desligado bloqueia o gateway
Quando o acesso à internet do sistema está desligado, o gateway SHALL recusar todas as novas chamadas em até 5 segundos. O modo restrito de domínios SHALL NOT afetar o gateway, cujo destino já foi aprovado pelo admin no catálogo.

#### Scenario: Internet desligada
- **WHEN** o dono desliga o acesso à internet do sistema e, 5 segundos depois, a app chama um alias ativo
- **THEN** o gateway recusa a chamada informando que o acesso à internet está desligado

#### Scenario: Modo restrito ligado
- **WHEN** o modo restrito está ligado sem o destino do segredo na lista de domínios
- **THEN** o gateway atende a chamada normalmente

### Requirement: APIs externas no contexto do agente
O portal SHALL informar ao agente do sistema quais APIs externas estão ativas, com alias, nome da variável de ambiente, destino e descrição, e SHALL NOT informar o valor do segredo, para que o agente escreva a app usando o endereço local.

#### Scenario: Agente escreve a app usando o endereço local
- **WHEN** há uma API externa ativa com o alias `openai` e o usuário pede uma tela que a use
- **THEN** o contexto do agente traz `EXTERNAL_API_OPENAI`, o destino e a descrição, sem o valor do segredo

### Requirement: Suporte por driver de provisionamento
O gateway SHALL ser provisionado e reconciliado pelos drivers Docker e Kubernetes junto com o sistema. No Docker, a reconciliação SHALL trocar só o gateway cuja chave não é a vigente, inclusive o de uma versão anterior que recebia o segredo no ambiente. Em um driver que não o suporta, o portal SHALL recusar a ativação de segredos informando o motivo, em vez de ativar sem gateway.

#### Scenario: Reconciliação recria o gateway
- **WHEN** o gateway de um sistema com segredos ativos para ou é removido
- **THEN** ele volta com as autorizações vigentes

#### Scenario: Gateway de versão anterior
- **WHEN** o portal é atualizado com um gateway do modelo antigo em execução no Docker
- **THEN** a reconciliação troca só o gateway, e uma revogação feita antes disso também o troca

#### Scenario: Ativação no Kubernetes
- **WHEN** o dono ativa uma API externa num portal com o driver Kubernetes
- **THEN** a app chama o endereço local e recebe a resposta do destino, e o agente não alcança esse endereço

#### Scenario: Driver sem suporte
- **WHEN** o dono tenta ativar um segredo num portal que usa um driver sem suporte ao gateway
- **THEN** o portal recusa a ativação e informa que o driver não oferece o gateway

### Requirement: Conexão no endereço conferido
O gateway MUST abrir a conexão no mesmo IP que passou pela checagem de destino, sem resolver o nome outra vez, e MUST validar o certificado pelo nome do destino. Conexões abertas para um nome MUST NOT ser reaproveitadas para outro nome, mesmo no mesmo IP.

#### Scenario: Certificado de outro nome no IP conferido
- **WHEN** o IP conferido apresenta um certificado que não vale para o nome do destino
- **THEN** a chamada falha e o segredo não é enviado

#### Scenario: Dois nomes no mesmo IP
- **WHEN** há uma conexão aberta para um nome e chega uma chamada para outro nome que resolve para o mesmo IP
- **THEN** o gateway abre outra conexão e valida o certificado pelo segundo nome

### Requirement: Configuração e credencial buscadas no portal
O gateway SHALL obter do portal as rotas, os limites, o estado da internet e o valor da credencial, e SHALL guardá-los somente na memória. Antes de atender uma chamada, SHALL conferir a configuração se a última conferência tiver mais de 5 segundos. SHALL usar uma credencial somente na rota cuja configuração cita a revisão dela. Trocar valor, destino, cabeçalho, limite ou acesso à internet SHALL NOT recriar o gateway nem o sistema.

#### Scenario: Troca do valor sem recriar
- **WHEN** um admin troca o valor de um segredo ativo
- **THEN** as chamadas feitas 5 segundos depois usam o novo valor, e o container do gateway é o mesmo

#### Scenario: Alias passa a outro segredo
- **WHEN** a credencial recebida é de uma revisão diferente da citada na rota em memória
- **THEN** o gateway relê a configuração antes de usá-la e não a envia ao destino antigo

#### Scenario: Credencial com validade
- **WHEN** restam 20% ou menos da validade de uma credencial
- **THEN** o gateway busca a seguinte em segundo plano, com um só pedido por alias, sem atrasar a chamada

#### Scenario: Destino recusa a credencial
- **WHEN** o destino responde 401
- **THEN** a app recebe essa resposta, e a chamada seguinte busca a credencial de novo, no máximo uma vez por minuto por alias

### Requirement: Identidade própria de cada gateway
Cada gateway SHALL ter uma chave exclusiva do seu sistema, que SHALL NOT trafegar pela rede nem existir no container do sistema. Pedidos ao portal e respostas SHALL ser selados com essa chave. O portal SHALL entregar somente a configuração e as credenciais ativas do sistema a que a chave pertence, e SHALL recusar pedidos sem selo válido ou com mais de 60 segundos. Recriar o gateway SHALL invalidar a chave anterior.

#### Scenario: Pedido em nome de outro sistema
- **WHEN** um gateway envia um pedido selado com a própria chave, informando outro sistema
- **THEN** o portal recusa e não entrega nada

#### Scenario: Tráfego observado
- **WHEN** alguém lê a conversa entre o gateway e o portal
- **THEN** não encontra a chave do sistema nem o valor da credencial

#### Scenario: Resposta antiga repetida
- **WHEN** o gateway recebe uma resposta selada que não corresponde ao pedido que fez
- **THEN** ele a descarta

#### Scenario: Troca da chave mestra
- **WHEN** a chave mestra é trocada e a anterior continua no chaveiro
- **THEN** os gateways existentes seguem atendidos

### Requirement: Tolerância a portal fora do ar
Com o portal inalcançável, o gateway SHALL seguir atendendo com a configuração e as credenciais que tem por até 15 minutos desde a última conferência bem-sucedida, sem passar da validade da credencial. Depois disso, ou sem nada em memória, SHALL responder 503. Uma recusa do portal SHALL bloquear as chamadas imediatamente.

#### Scenario: Portal reinicia
- **WHEN** o portal fica fora do ar por dois minutos durante uma atualização
- **THEN** as chamadas da app continuam atendidas

#### Scenario: Portal fora além do prazo
- **WHEN** o portal está inalcançável há mais de 15 minutos
- **THEN** o gateway responde 503 sem contatar o destino

#### Scenario: Gateway sobe sem portal
- **WHEN** o gateway inicia com o portal fora do ar e recebe uma chamada
- **THEN** responde 503, e volta a atender quando o portal responder

### Requirement: Destino interno declarado por quem instala
O gateway SHALL enviar a credencial a um endereço de rede privada, ou por `http`, somente quando a instalação declarar aquele esquema, host e porta como destino interno. Loopback e endereços de metadados de nuvem SHALL ser recusados sempre. A recusa de um destino SHALL NOT afetar as outras APIs do sistema.

#### Scenario: Serviço do cluster declarado
- **WHEN** a instalação declara `http://litellm.ia.svc.cluster.local:4000` e a app chama a API que aponta para ele
- **THEN** o gateway repassa a chamada com a credencial

#### Scenario: Destino retirado da lista
- **WHEN** um destino em `http` ou em rede privada sai da lista, sem a opção global de destinos privados, o portal volta com a configuração nova e a app chama a API 5 segundos depois
- **THEN** o gateway recusa a chamada sem enviar a credencial, e as outras APIs do sistema seguem atendidas

#### Scenario: Nome declarado que aponta para metadados
- **WHEN** um destino declarado passa a resolver para loopback ou para um endereço de metadados de nuvem
- **THEN** o gateway recusa a chamada sem enviar a credencial
