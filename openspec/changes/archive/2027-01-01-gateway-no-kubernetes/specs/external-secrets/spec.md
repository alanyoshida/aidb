## MODIFIED Requirements

### Requirement: Destino válido e seguro
O portal SHALL aceitar como destino somente um endereço `https://` com host e, opcionalmente, porta e prefixo de caminho, e SHALL recusar destinos sem TLS, com credenciais embutidas no endereço, ou que apontem para o próprio host local, para endereços de rede privada ou de metadados de nuvem. Os destinos internos declarados na instalação são a exceção. O nome do cabeçalho SHALL ser um nome de cabeçalho HTTP válido.

#### Scenario: Destino sem TLS é recusado
- **WHEN** um admin informa o destino `http://api.exemplo.com`, que não foi declarado como interno
- **THEN** o portal recusa e informa que o destino precisa ser HTTPS

#### Scenario: Destino interno é recusado
- **WHEN** um admin informa o destino `https://127.0.0.1`, `https://10.0.0.5` ou `https://169.254.169.254`
- **THEN** o portal recusa e informa que destinos locais e de rede privada não são aceitos

#### Scenario: Endereço com credencial embutida é recusado
- **WHEN** um admin informa o destino `https://usuario:senha@api.exemplo.com`
- **THEN** o portal recusa o cadastro

## ADDED Requirements

### Requirement: Cadastro de destino interno declarado
Um destino em `http` ou em rede privada SHALL ser aceito somente se esquema, host e porta forem os de um destino interno declarado na instalação.

#### Scenario: Destino interno declarado é aceito
- **WHEN** a instalação declara `http://litellm.ia.svc.cluster.local:4000` e um admin informa `http://litellm.ia.svc.cluster.local:4000/v1`
- **THEN** o portal aceita o cadastro, e recusa o mesmo host em outra porta
