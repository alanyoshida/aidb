## MODIFIED Requirements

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

## ADDED Requirements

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
