## ADDED Requirements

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
