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
O portal SHALL repetir o envio das chaves de provedor ao backend de LLM, com intervalos crescentes e sem bloquear a interface, enquanto ele não responder ou falhar. Uma recusa do backend SHALL ir para o log sem o corpo da resposta, e SHALL NOT ser repetida.

#### Scenario: Backend mais lento que o portal
- **WHEN** o portal inicia antes de o backend de LLM estar pronto
- **THEN** os modelos são cadastrados quando ele fica pronto, sem reiniciar o portal
