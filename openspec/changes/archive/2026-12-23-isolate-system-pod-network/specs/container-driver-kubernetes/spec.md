## ADDED Requirements

### Requirement: Rede do Pod de sistema negada por padrão
O driver Kubernetes SHALL criar, para cada sistema, uma política de rede que nega toda entrada e toda saída do Pod dele, liberando só: a entrada do controlador de entrada na porta da app; a entrada do portal na porta da app e na porta do harness; a saída para o DNS do cluster; a saída para o portal; e a saída TCP nas portas que o sistema usa. O Pod de um sistema SHALL NOT aceitar conexão do Pod de outro sistema.

#### Scenario: Sistema não alcança a app de outro sistema
- **WHEN** um processo no Pod de um sistema abre conexão para a porta da app ou do harness do Pod de outro sistema
- **THEN** a conexão não é estabelecida

#### Scenario: App alcançada pelo controlador de entrada
- **WHEN** o controlador de entrada encaminha um pedido de `/apps/{slug}` ao Pod do sistema
- **THEN** a app responde

#### Scenario: Portal alcança o harness e a app
- **WHEN** o portal, rodando no cluster, chama o harness ou a porta da app de um sistema
- **THEN** o Pod do sistema responde

#### Scenario: Controlador de entrada não alcança o harness
- **WHEN** o controlador de entrada abre conexão para a porta do harness do Pod de um sistema
- **THEN** a conexão não é estabelecida

### Requirement: Saída do Pod de sistema limitada às portas do sistema
A política de rede de cada sistema SHALL liberar a saída TCP só nas portas dos destinos do proxy de saída do sistema, de cada conexão de banco ativa e do broker de inferência quando ligado, e SHALL negar as faixas de endereço configuradas na instalação. Um sistema com o acesso à internet desligado e sem conexão de banco SHALL NOT ter saída além do DNS do cluster e do portal.

#### Scenario: Banco ativo alcançável na porta dele
- **WHEN** um sistema tem uma conexão de banco ativa
- **THEN** o Pod dele abre conexão TCP para a porta desse banco

#### Scenario: Porta que o sistema não usa
- **WHEN** um processo no Pod de um sistema abre conexão TCP para uma porta que não é de nenhum destino do sistema
- **THEN** a conexão não é estabelecida

#### Scenario: Sem internet e sem banco
- **WHEN** um sistema está com o acesso à internet desligado e não tem conexão de banco ativa
- **THEN** a política dele não libera nenhuma saída além do DNS do cluster e do portal

#### Scenario: Faixa negada
- **WHEN** um processo no Pod de um sistema abre conexão TCP para um endereço numa faixa negada na instalação, numa porta liberada
- **THEN** a conexão não é estabelecida

### Requirement: Saída UDP do Pod de sistema só para o DNS do cluster
A política de rede de cada sistema SHALL NOT liberar saída UDP para nenhum destino além do DNS do cluster.

#### Scenario: Datagrama para fora do cluster
- **WHEN** um processo no Pod de um sistema, inclusive o agente confinado, envia um datagrama UDP para um endereço fora do cluster
- **THEN** o datagrama não é entregue

#### Scenario: Resolução de nomes continua funcionando
- **WHEN** um processo no Pod de um sistema resolve um nome pelo DNS do cluster
- **THEN** a resolução responde

### Requirement: Pod de sistema nunca roda sem política de rede
O driver Kubernetes SHALL aplicar a política de rede do sistema antes de criar o Pod e SHALL reaplicá-la a cada passada da reconciliação, sem recriar o Pod. Uma falha ao aplicar a política SHALL impedir a criação do Pod. Ao remover o Pod de um sistema, o driver SHALL apagar a política dele.

#### Scenario: Política antes do Pod
- **WHEN** o driver provisiona um sistema
- **THEN** a política de rede dele existe antes de o Pod ser criado

#### Scenario: Sem permissão para criar a política
- **WHEN** a API do cluster recusa a criação da política de rede de um sistema
- **THEN** o provisionamento falha e nenhum Pod é criado para ele

#### Scenario: Pod criado antes da política existir
- **WHEN** a reconciliação encontra o Pod de um sistema ativo sem política de rede
- **THEN** o driver cria a política e o Pod continua o mesmo

#### Scenario: Conexão de banco ativada depois
- **WHEN** uma conexão de banco é ativada num sistema já provisionado
- **THEN** a política passa a liberar a porta dela, no reprovisionamento ou na passada seguinte da reconciliação

#### Scenario: Política desligada na instalação
- **WHEN** a política de rede está desligada na configuração do portal
- **THEN** o driver não cria política para os sistemas e apaga, na reconciliação, a que existir
