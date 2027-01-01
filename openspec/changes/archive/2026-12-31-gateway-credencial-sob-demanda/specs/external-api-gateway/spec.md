## ADDED Requirements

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

### Requirement: Registro isolado por sistema e sem efeito na chamada
O registro SHALL ser gravado no sistema a que a chave do gateway pertence. Uma falha ao registrar SHALL NOT impedir nem atrasar a chamada. Um registro com conteúdo inválido SHALL NOT impedir a gravação dos demais.

#### Scenario: Portal indisponível para o registro
- **WHEN** o gateway não consegue falar com o portal para registrar uma chamada
- **THEN** a chamada da app é atendida normalmente

#### Scenario: Registro com conteúdo inválido no lote
- **WHEN** a app chama um caminho com um caractere que o banco não aceita
- **THEN** essa chamada e as demais do mesmo lote são registradas

## MODIFIED Requirements

### Requirement: Segredo fora do container do sistema
O portal SHALL entregar o valor de um segredo externo somente ao gateway do sistema, quando ele pedir, e SHALL NOT entregá-lo ao container do sistema, em variável de ambiente, arquivo, argumento de processo ou configuração do agente. O valor SHALL NOT existir no ambiente nem nos arquivos do container do gateway.

#### Scenario: Ambiente do container não contém o segredo
- **WHEN** o ambiente, os arquivos de configuração e os processos do container de um sistema com um segredo ativo são inspecionados
- **THEN** o valor do segredo não aparece; a variável `EXTERNAL_API_<ALIAS>` traz apenas um endereço local

#### Scenario: Configuração do container do gateway
- **WHEN** a configuração do container do gateway é inspecionada
- **THEN** o valor do segredo não aparece

### Requirement: Registro das chamadas
O gateway SHALL registrar no portal cada chamada com o sistema, o alias, o nome do segredo, o método, o caminho sem a query string, o status, os tamanhos, a duração e o desfecho (atendida, recusada por limite, recusada por indisponibilidade, recusada por falta de credencial ou falha do destino), e SHALL NOT registrar corpos, cabeçalhos nem o valor do segredo. O portal SHALL exibir esse registro na Auditoria do sistema a quem o gerencia.

#### Scenario: Chamada atendida aparece na auditoria
- **WHEN** a app faz uma chamada atendida pelo alias `openai`
- **THEN** a Auditoria do sistema mostra uma linha com o horário, o alias, o método, o caminho, o status e a duração

#### Scenario: Recusa por limite aparece na auditoria
- **WHEN** uma chamada é recusada por limite
- **THEN** a Auditoria do sistema mostra a recusa com o alias e o motivo

### Requirement: Acesso à internet desligado bloqueia o gateway
Quando o acesso à internet do sistema está desligado, o gateway SHALL recusar todas as novas chamadas em até 5 segundos. O modo restrito de domínios SHALL NOT afetar o gateway, cujo destino já foi aprovado pelo admin no catálogo.

#### Scenario: Internet desligada
- **WHEN** o dono desliga o acesso à internet do sistema e, 5 segundos depois, a app chama um alias ativo
- **THEN** o gateway recusa a chamada informando que o acesso à internet está desligado

#### Scenario: Modo restrito ligado
- **WHEN** o modo restrito está ligado sem o destino do segredo na lista de domínios
- **THEN** o gateway atende a chamada normalmente

### Requirement: Suporte por driver de provisionamento
O gateway SHALL ser provisionado e reconciliado pelo driver Docker junto com o sistema. A reconciliação SHALL trocar o gateway cuja chave não é a vigente, inclusive o de uma versão anterior que recebia o segredo no ambiente, sem recriar o container do sistema. Em um driver que ainda não o suporta, o portal SHALL recusar a ativação de segredos informando o motivo, em vez de ativar sem gateway.

#### Scenario: Reconciliação recria o gateway
- **WHEN** o gateway de um sistema com segredos ativos para ou é removido
- **THEN** a reconciliação o recria com as autorizações vigentes

#### Scenario: Gateway de versão anterior
- **WHEN** o portal é atualizado com um gateway do modelo antigo em execução
- **THEN** a reconciliação troca só o gateway, e uma revogação feita antes disso também o troca

#### Scenario: Driver sem suporte
- **WHEN** o dono tenta ativar um segredo num portal que usa um driver sem suporte ao gateway
- **THEN** o portal recusa a ativação e informa que o driver não oferece o gateway

## REMOVED Requirements

### Requirement: Aviso de registro indisponível só onde há gateway
**Reason**: o registro passa a ser autenticado pela chave de cada gateway; não há mais token de serviço que possa faltar.
**Migration**: `APPAIFORGE_API_GATEWAY_SERVICE_TOKEN` pode ser removido depois que os gateways antigos forem trocados.
