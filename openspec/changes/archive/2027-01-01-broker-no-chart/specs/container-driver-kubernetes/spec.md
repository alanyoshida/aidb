## ADDED Requirements

### Requirement: Caminho dos sistemas até o broker no cluster
Com o broker no cluster, a política de rede de cada sistema com agente SHALL liberar a saída para os Pods do broker, e só para eles na porta dele, mesmo com as faixas do cluster negadas. Ligar, desligar ou mudar o endereço do broker SHALL recriar os Pods dos sistemas com agente na reconciliação.

#### Scenario: Faixas do cluster negadas
- **WHEN** quem instala nega aos sistemas as faixas de Pods e de Services
- **THEN** o agente continua alcançando o broker, e nenhum outro Pod nessa porta

#### Scenario: Broker ligado com sistemas existentes
- **WHEN** o broker é ligado numa instalação com sistemas em execução
- **THEN** a reconciliação recria os Pods com agente, e a chave do provedor deixa de estar no ambiente deles

#### Scenario: Sistema só implantação
- **WHEN** o broker é ligado
- **THEN** os Pods dos sistemas só implantação não são recriados nem alcançam o broker

## MODIFIED Requirements

### Requirement: Saída do Pod de sistema limitada às portas do sistema
A política de rede de cada sistema SHALL liberar a saída TCP só para os destinos do proxy de saída do sistema, de cada conexão de banco ativa, de cada API externa ativa e do broker de inferência quando ligado (este, só nos Pods dele), e SHALL negar as faixas de endereço configuradas na instalação, salvo para o broker e para um destino interno declarado com Pods ou faixas. Um sistema com o acesso à internet desligado e sem conexão de banco SHALL NOT ter saída além do DNS do cluster, do portal e, com agente, do broker quando ligado.

#### Scenario: Banco ativo alcançável na porta dele
- **WHEN** um sistema tem uma conexão de banco ativa
- **THEN** o Pod dele abre conexão TCP para a porta desse banco

#### Scenario: Porta que o sistema não usa
- **WHEN** um processo no Pod de um sistema abre conexão TCP para uma porta que não é de nenhum destino do sistema
- **THEN** a conexão não é estabelecida

#### Scenario: Sem internet e sem banco
- **WHEN** um sistema está com o acesso à internet desligado e não tem conexão de banco ativa
- **THEN** a política dele não libera nenhuma saída além do DNS do cluster, do portal e, com agente, do broker quando ligado

#### Scenario: Faixa negada
- **WHEN** um processo no Pod de um sistema abre conexão TCP para um endereço numa faixa negada na instalação, numa porta liberada
- **THEN** a conexão não é estabelecida
