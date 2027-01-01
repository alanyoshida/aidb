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
