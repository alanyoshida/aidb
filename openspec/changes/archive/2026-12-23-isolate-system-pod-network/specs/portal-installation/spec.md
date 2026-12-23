## ADDED Requirements

### Requirement: Chart concede ao portal a gestão da política de rede dos sistemas
O chart SHALL conceder ao portal, no namespace dos sistemas, só `create`, `update` e `delete` em `networkpolicies`, e SHALL informar ao portal os Pods do próprio portal, o controlador de entrada, o DNS do cluster e as faixas de endereço negadas na saída.

#### Scenario: Permissão mínima
- **WHEN** o chart é renderizado com os valores padrão
- **THEN** a `Role` do portal tem `create`, `update` e `delete` em `networkpolicies`, e nenhum outro verbo nesse recurso

#### Scenario: Controlador de entrada do subchart
- **WHEN** o chart é renderizado com o Traefik do subchart
- **THEN** o portal recebe o namespace da release e os rótulos do Traefik como controlador de entrada

#### Scenario: Controlador de entrada de fora do chart
- **WHEN** o chart é renderizado com `traefik.enabled=false` e o namespace do controlador informado
- **THEN** o portal recebe esse namespace como o do controlador de entrada

### Requirement: Pod de sistema sem política própria fica sem rede
O chart SHALL criar, no namespace dos sistemas, uma política de rede que nega toda entrada e toda saída aos Pods de sistema, selecionados pelo rótulo `appaiforge.managed`, sem selecionar o portal, o Postgres nem o controlador de entrada.

#### Scenario: Namespace dos sistemas separado
- **WHEN** o chart é renderizado com um namespace de sistemas diferente do da release
- **THEN** a política que nega tudo é criada no namespace dos sistemas

#### Scenario: Portal e sistemas no mesmo namespace
- **WHEN** o chart é instalado com os sistemas no namespace da release
- **THEN** o portal, o Postgres e o controlador de entrada não são selecionados pela política que nega tudo

### Requirement: Postgres do portal acessível só ao portal
O chart SHALL criar uma política de rede que libera a entrada no Postgres do portal só aos Pods do portal, na porta 5432.

#### Scenario: Portal conecta ao banco
- **WHEN** o portal, ou o initContainer das migrações, abre conexão com o Postgres do portal
- **THEN** a conexão é estabelecida

#### Scenario: Pod de sistema não conecta ao banco do portal
- **WHEN** um processo no Pod de um sistema abre conexão para a 5432 do Postgres do portal
- **THEN** a conexão não é estabelecida

### Requirement: Isolamento de rede desligável só fora de produção
O chart SHALL permitir desligar o isolamento de rede, deixando de criar as políticas dele e avisando o portal para não criar as dos sistemas. Com papel de produção, o chart SHALL recusar renderizar com o isolamento desligado, explicando o motivo.

#### Scenario: Desligado em desenvolvimento
- **WHEN** o chart é renderizado com `networkPolicy.enabled=false` e papel de desenvolvimento
- **THEN** nenhuma política de rede é criada e o portal recebe a política desligada

#### Scenario: Produção com o isolamento desligado é recusada
- **WHEN** o chart é renderizado com papel de produção e `networkPolicy.enabled=false`
- **THEN** a renderização falha explicando que produção exige o isolamento de rede
