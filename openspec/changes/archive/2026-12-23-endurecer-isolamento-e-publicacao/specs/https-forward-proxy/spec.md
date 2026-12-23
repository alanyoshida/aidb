## MODIFIED Requirements

### Requirement: Internet habilitada ou desabilitada por sistema
O portal SHALL manter, por sistema, um controle "internet habilitada" (padrão: habilitada) editável só por admins; desabilitado, o proxy SHALL recusar qualquer destino externo, independente da allow-list padrão ou da lista do modo restrito. O broker de inferência, quando ligado, não é destino externo e SHALL continuar liberado.

#### Scenario: Internet desabilitada recusa todo destino externo
- **WHEN** o controle de internet de um sistema está desabilitado e um processo dentro do container pede ao proxy qualquer destino externo
- **THEN** o proxy recusa a conexão, mesmo que o destino estivesse na allow-list padrão ou na lista do modo restrito

#### Scenario: Broker de inferência continua funcionando com a internet desabilitada
- **WHEN** o controle de internet de um sistema está desabilitado e o broker de inferência está habilitado para aquele sistema
- **THEN** o agente continua conseguindo usar o LLM pelo broker normalmente — o broker é alcançado por este mesmo proxy, que o mantém na lista

### Requirement: Modo restrito com lista de domínios customizada por sistema
O portal SHALL manter, por sistema, um controle "modo restrito" (padrão: desligado) e uma lista de domínios cadastrados por um admin; ligado, o proxy SHALL substituir inteiramente a allow-list padrão pela lista cadastrada, liberando `CONNECT` só para os domínios dela e para o broker de inferência, quando ligado.

#### Scenario: Modo restrito libera só os domínios cadastrados
- **WHEN** o modo restrito de um sistema está ligado e um processo dentro do container pede ao proxy um destino que não está na lista de domínios cadastrada daquele sistema
- **THEN** o proxy recusa a conexão, mesmo que o destino estivesse na allow-list padrão (provedor de LLM ou registro de pacote)

#### Scenario: Lista do modo restrito vem pré-populada com os registros de pacote mais usados
- **WHEN** o modo restrito de um sistema é ligado pela primeira vez, ou o sistema é criado
- **THEN** a lista de domínios daquele sistema já contém os hosts de registro de pacote mais usados (PyPI, npm), editável por um admin a partir daí

#### Scenario: Internet desabilitada tem prioridade sobre o modo restrito
- **WHEN** o controle de internet de um sistema está desabilitado e o modo restrito está ligado
- **THEN** o proxy recusa todo destino externo, independente do que esteja cadastrado na lista do modo restrito
