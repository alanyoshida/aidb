## ADDED Requirements

### Requirement: Gateway de saída no Pod do sistema
O Pod de um sistema com API externa ativa SHALL ter um container do gateway, na mesma rede da app, com a chave do gateway lida do Secret do sistema e ausente dos outros containers. Trocar valor, destino, cabeçalho ou limite, revogar ou excluir um segredo SHALL NOT recriar o Pod. O Pod com API ativa SHALL ser recriado pela reconciliação quando faltar o gateway, ou quando a chave ou a configuração dele não for a vigente.

#### Scenario: Chave só no container do gateway
- **WHEN** o spec do Pod e o ambiente dos containers são inspecionados
- **THEN** o valor da chave não aparece no spec, e só o container do gateway a recebe

#### Scenario: Troca de valor sem recriar o Pod
- **WHEN** um admin troca o valor de um segredo ativo
- **THEN** as chamadas feitas 5 segundos depois usam o novo valor, e o Pod é o mesmo

#### Scenario: Última API revogada
- **WHEN** um admin revoga a única API ativa do sistema
- **THEN** as chamadas são recusadas em até 5 segundos, e o Pod não é recriado

#### Scenario: Pod sem o gateway
- **WHEN** a reconciliação encontra um sistema com API ativa cujo Pod não tem o container do gateway
- **THEN** ela recria o Pod com o gateway

### Requirement: Saída do Pod para os destinos das APIs externas
A política de rede do sistema SHALL liberar a porta do destino de cada API externa ativa, e SHALL deixar de liberá-la quando a API for revogada ou a internet do sistema for desligada. Para um destino interno declarado com Pods ou faixas, SHALL liberar somente esses Pods ou faixas. A porta liberada para um destino interno SHALL ser a porta do Pod, quando declarada.

#### Scenario: Destino em porta própria
- **WHEN** a API ativa aponta para `https://api.exemplo.com:8443`
- **THEN** a política do sistema libera TCP 8443, e a remove depois da revogação

#### Scenario: Destino interno restrito aos Pods declarados
- **WHEN** a API ativa aponta para um destino interno declarado com namespace e rótulos
- **THEN** o sistema alcança esses Pods na porta declarada e não alcança outros Pods nessa porta

## MODIFIED Requirements

### Requirement: Saída do Pod de sistema limitada às portas do sistema
A política de rede de cada sistema SHALL liberar a saída TCP só para os destinos do proxy de saída do sistema, de cada conexão de banco ativa, de cada API externa ativa e do broker de inferência quando ligado, e SHALL negar as faixas de endereço configuradas na instalação, salvo para um destino interno declarado com Pods ou faixas. Um sistema com o acesso à internet desligado e sem conexão de banco SHALL NOT ter saída além do DNS do cluster e do portal.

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
