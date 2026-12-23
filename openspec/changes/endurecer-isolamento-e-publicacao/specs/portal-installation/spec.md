## ADDED Requirements

### Requirement: Socket do Docker só atrás de um filtro
Nos composes do projeto, o container do portal SHALL NOT montar o socket do Docker. Um filtro próprio, numa rede interna que os sistemas não alcançam, SHALL repassar só as operações que o portal usa, sobre a rede dos sistemas, as imagens do AIDB e os containers geridos, e SHALL recusar a criação de container privilegiado, com capacidade ou dispositivo extra, em namespace do host ou com pasta do host que não seja a de um sistema.

#### Scenario: Container com o disco do host
- **WHEN** chega ao filtro um pedido de criação de container que monta a raiz do host ou o próprio socket
- **THEN** o filtro recusa e o pedido não chega ao Docker

#### Scenario: Container de fora do AIDB
- **WHEN** chega ao filtro um pedido para inspecionar, parar ou executar comando num container sem a etiqueta de gerido
- **THEN** o filtro recusa

### Requirement: Imagens publicadas assinadas e de origem fixa
As imagens publicadas SHALL partir de uma imagem base fixada por digest, SHALL conferir por hash os binários baixados no build e SHALL ser assinadas na publicação com a identidade do workflow de release.

#### Scenario: Binário trocado na origem
- **WHEN** o arquivo baixado durante o build não corresponde ao hash registrado
- **THEN** o build falha

#### Scenario: Verificação por quem instala
- **WHEN** alguém verifica com `cosign` uma imagem publicada, informando a identidade do workflow
- **THEN** a assinatura é confirmada

### Requirement: Recursos declarados por padrão no chart
O chart SHALL declarar, por padrão, pedido de CPU e memória e limite de memória para o portal, o banco, o Traefik e a observabilidade, sem limite de CPU.

#### Scenario: Instalação sem ajuste de recursos
- **WHEN** o chart é instalado com os valores padrão
- **THEN** cada container desses componentes tem pedido de CPU e memória e limite de memória
