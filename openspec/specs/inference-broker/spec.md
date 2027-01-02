# inference-broker Specification

## Purpose
Garante que nenhuma credencial real de provedor de LLM chegue ao container do sistema: o agente carrega apenas um token opaco, e um broker compartilhado valida esse token, resolve a execução ativa e injeta a credencial somente no caminho de saída.

## Requirements

### Requirement: Token opaco no container do sistema
O provisionamento SHALL entregar ao container do sistema apenas um token opaco emitido pelo portal na variável de credencial do perfil do agente, e SHALL NOT entregar a chave real do provedor nem a virtual key do backend de LLM.

#### Scenario: Ambiente do container não contém chave utilizável
- **WHEN** o ambiente de um container de sistema é inspecionado
- **THEN** a variável de credencial de LLM contém somente o token opaco, sem chave de provedor nem virtual key que permita chamada direta

#### Scenario: Token não é a credencial do provedor
- **WHEN** o token opaco do container é usado diretamente contra o provedor de LLM, fora do broker
- **THEN** o provedor recusa a chamada por credencial inválida

### Requirement: Broker de inferência compartilhado
O portal SHALL operar um broker de inferência compartilhado que valida o token opaco recebido, identifica o sistema correspondente e encaminha a requisição ao backend de LLM com a credencial real injetada no caminho de saída.

#### Scenario: Requisição autenticada é encaminhada
- **WHEN** o agente de um sistema envia uma requisição ao broker com seu token opaco válido
- **THEN** o broker identifica o sistema e encaminha a requisição ao backend de LLM usando a credencial do provedor desse sistema

#### Scenario: Requisição sem token válido é recusada
- **WHEN** uma requisição chega ao broker sem token opaco válido
- **THEN** o broker a recusa sem encaminhar nada ao backend de LLM

### Requirement: Descarte de credencial enviada pelo cliente
O broker SHALL descartar qualquer credencial de provedor enviada pelo próprio cliente e usar somente a credencial que ele injeta.

#### Scenario: Credencial do cliente é ignorada
- **WHEN** o agente envia uma requisição com um header de credencial próprio
- **THEN** o broker o substitui pela credencial do sistema e o backend de LLM recebe apenas a credencial injetada

### Requirement: Atribuição de run e sessão
O broker SHALL resolver, junto ao portal, qual run e qual sessão de chat estão ativos para o sistema identificado pelo token, e SHALL atribuir a requisição a essa execução.

#### Scenario: Requisição é atribuída à execução ativa
- **WHEN** o broker recebe uma requisição de um sistema com execução ativa
- **THEN** a requisição é atribuída ao run e à sessão ativos daquele sistema

#### Scenario: Sistema sem execução ativa
- **WHEN** o broker recebe uma requisição de um sistema que não tem execução ativa
- **THEN** o broker recusa a requisição sem encaminhá-la ao backend de LLM

### Requirement: Streaming e cancelamento transparentes
O broker SHALL repassar respostas em streaming sem bufferizar o conteúdo, preservando a ordem dos eventos, e SHALL propagar o cancelamento da execução ao backend de LLM.

#### Scenario: Streaming chega incrementalmente
- **WHEN** o agente faz uma requisição em streaming
- **THEN** os eventos chegam ao agente incrementalmente, sem acumular a resposta inteira antes de repassar

#### Scenario: Cancelamento interrompe o provedor
- **WHEN** a execução é interrompida no portal
- **THEN** o broker encerra a requisição em andamento junto ao backend de LLM

### Requirement: Revogação centralizada e seletiva
O broker SHALL ser a autoridade única de revogação de acesso à inferência, permitindo revogar o acesso de um sistema ou de uma sessão sem afetar os demais sistemas e sessões.

#### Scenario: Revogar um sistema não afeta os outros
- **WHEN** o acesso de um sistema é revogado no broker
- **THEN** as requisições desse sistema passam a ser recusadas e os demais sistemas continuam funcionando

#### Scenario: Revogar uma sessão mantém o sistema
- **WHEN** o mapeamento de uma sessão é revogado
- **THEN** as requisições atribuídas a essa sessão são recusadas sem derrubar as demais sessões do mesmo sistema

### Requirement: Allowlist de destino do broker
O broker SHALL encaminhar requisições somente para os destinos de LLM permitidos pela configuração da plataforma, recusando qualquer outro destino.

#### Scenario: Destino fora da allowlist é recusado
- **WHEN** uma requisição tenta alcançar um destino de LLM que não está na allowlist do broker
- **THEN** o broker recusa a requisição sem encaminhá-la

### Requirement: Uso de tokens e custo normalizados
O portal SHALL registrar o uso de tokens e o custo de cada execução a partir das informações normalizadas do backend de LLM, sem contagem própria por provedor.

#### Scenario: Uso é registrado por execução
- **WHEN** uma requisição de inferência é concluída
- **THEN** o consumo de tokens e o custo são registrados para o run e a sessão correspondentes

#### Scenario: Uso em streaming também é registrado
- **WHEN** uma requisição em streaming é concluída
- **THEN** o consumo de tokens e o custo também são registrados para o run e a sessão correspondentes

### Requirement: Atribuição definida só pelo portal
O broker MUST descartar `system_id`, `run_id` e `chat_session_id` enviados pelo cliente nos metadados da requisição e MUST usar apenas os valores do contexto dado pelo portal.

#### Scenario: Agente informa outro sistema
- **WHEN** o agente envia metadados com o `system_id` de outro sistema
- **THEN** o uso é atribuído ao sistema dono do token

### Requirement: Token do callback de uso só no cabeçalho
O endpoint de uso do broker MUST aceitar o token de serviço apenas no cabeçalho `x-aidb-broker-token`.

#### Scenario: Token na query string
- **WHEN** o callback é chamado com o token na query string e sem o cabeçalho
- **THEN** o portal responde 401

### Requirement: Broker implantado pelo chart
O chart SHALL implantar o broker de inferência quando ligado, com um LiteLLM próprio ou um já existente, e SHALL mantê-lo desligado por padrão. O LiteLLM do chart SHALL usar usuário e banco próprios, sem acesso ao banco do portal. O chart SHALL recusar o broker num portal de produção.

#### Scenario: Instalação com o broker ligado
- **WHEN** o chart é instalado com o broker ligado e sem nenhum token informado
- **THEN** broker e LiteLLM ficam prontos, com tokens gerados, e o agente obtém respostas do provedor

#### Scenario: LiteLLM já existente
- **WHEN** quem instala informa o endereço de um LiteLLM
- **THEN** o chart sobe só o broker, e só esse destino entra na lista permitida dele

#### Scenario: Banco do portal fora do alcance do LiteLLM
- **WHEN** o usuário de banco do LiteLLM tenta conectar ao banco do portal
- **THEN** o Postgres recusa a conexão

### Requirement: Envio das chaves até o backend aceitar
O portal SHALL manter no backend de LLM os modelos dos provedores com chave, do catálogo e em uso pelos sistemas, e só eles, a cada mudança de chave ou de catálogo, sem bloquear a interface e sem tocar no que não mudou. Enquanto o backend não responder ou falhar, SHALL repetir o que falta, com intervalos crescentes. Um provedor com problema SHALL NOT impedir os demais. A recusa de um modelo SHALL ir para o log sem o corpo da resposta.

#### Scenario: Backend mais lento que o portal
- **WHEN** o portal inicia antes de o backend de LLM estar pronto
- **THEN** os modelos são cadastrados quando ele fica pronto, sem reiniciar o portal

#### Scenario: Chave removida com o backend fora do ar
- **WHEN** o admin remove a chave de um provedor enquanto o backend de LLM não responde
- **THEN** os modelos desse provedor são apagados do backend quando ele volta

#### Scenario: Modelos atualizados
- **WHEN** o admin busca os modelos de um provedor ou muda o endereço dele
- **THEN** o backend passa a ter a lista e o endereço novos, sem reiniciar o portal

#### Scenario: Modelo em uso fora da lista
- **WHEN** a lista buscada no provedor não traz o modelo que um sistema usa
- **THEN** o modelo continua no backend, e o sistema continua respondendo

### Requirement: Token do sistema nos dois dialetos
O broker SHALL aceitar o token do sistema em `Authorization: Bearer` ou em `x-api-key`, e a configuração de cada agente SHALL apontar para o broker no formato que o agente usa.

#### Scenario: Sistema com provedor Anthropic
- **WHEN** o Claude Code ou o OpenCode de um sistema chama o provedor Anthropic com o broker ligado
- **THEN** o broker reconhece o token e encaminha a chamada

### Requirement: Só rotas de inferência pelo broker
O broker SHALL encaminhar só as rotas de inferência do agente, de uma lista fechada, e SHALL recusar qualquer outro caminho ou método, inclusive com segmentos `..` codificados. Ele SHALL repassar só os cabeçalhos conhecidos e SHALL descartar do corpo os campos de controle do backend que trocam o modelo, a atribuição ou o registro de uso.

#### Scenario: Caminho até a API administrativa
- **WHEN** o agente, com o token dele, pede ao broker um caminho com `..` que levaria à API administrativa do backend
- **THEN** o broker recusa e nada chega ao backend

#### Scenario: Modelo fora do sistema
- **WHEN** o agente envia no corpo uma lista de modelos alternativos
- **THEN** ela é descartada, e o pedido segue só com o modelo do sistema

### Requirement: Mudança do caminho até o modelo
Ligar, desligar ou mudar o endereço do broker SHALL fazer a reconciliação recriar os containers dos sistemas com agente, nos dois drivers. Com o broker, o portal SHALL registrar só o uso informado pelo backend de LLM.

#### Scenario: Broker ligado com sistemas existentes no Docker
- **WHEN** o broker é ligado numa instalação Docker com sistemas em execução
- **THEN** a reconciliação recria os containers deles, e a chave do provedor deixa de estar no ambiente

#### Scenario: Uso registrado uma vez
- **WHEN** uma execução pelo broker termina
- **THEN** há um registro de uso por requisição, no nome de quem pediu a execução

### Requirement: GLM pelo broker
O portal SHALL cadastrar o GLM no backend de LLM com o tipo próprio da Z.ai, de modo que os parâmetros que o agente envia para esse provedor sejam aceitos.

#### Scenario: OpenCode com GLM
- **WHEN** o agente pede uma resposta ao GLM com o parâmetro `thinking`, pelo broker
- **THEN** o pedido chega à Z.ai, no endereço configurado

#### Scenario: Claude Code com raciocínio ligado
- **WHEN** o agente pede ao GLM uma resposta com raciocínio, pelo dialeto da Anthropic
- **THEN** o pedido é aceito, sem o nível de raciocínio, que a Z.ai não oferece
