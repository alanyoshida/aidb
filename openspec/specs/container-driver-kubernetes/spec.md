# container-driver-kubernetes Specification

## Purpose

Define o comportamento do driver de provisionamento Kubernetes: como ele materializa, num
cluster, os mesmos sistemas que o driver Docker provisiona hoje, de forma observável pelo portal
exatamente como um sistema provisionado por Docker.

## Requirements

### Requirement: Pod único por sistema com containers compartilhando rede
O driver Kubernetes SHALL provisionar, para cada sistema, um único Pod contendo o container do
agente e os sidecars de gate de banco e de proxy HTTP(S) de saída desse sistema, compartilhando o
mesmo network namespace do Pod.

#### Scenario: Sidecar alcança o agente por loopback
- **WHEN** um sidecar do Pod de um sistema abre uma conexão de rede num endereço loopback
- **THEN** alcança o processo do container do agente do mesmo Pod

#### Scenario: Containers do Pod sobem juntos, sem depender de ordem
- **WHEN** o Pod de um sistema é criado
- **THEN** o container do agente e os dois sidecars sobem como parte do mesmo Pod, sem exigir que
  um exista primeiro para que o outro descubra seu endereço

### Requirement: Armazenamento persistente de workspace e config
O driver Kubernetes SHALL vincular o workspace e o diretório de configuração de cada sistema a
armazenamento persistente que sobrevive à recriação do Pod, com a mesma durabilidade que o bind
mount de host tem hoje no driver Docker.

#### Scenario: Workspace sobrevive à recriação do Pod
- **WHEN** o Pod de um sistema é recriado, por reprovisionamento ou por reconciliação
- **THEN** os arquivos gravados no workspace antes da recriação continuam presentes depois, sem
  perda

### Requirement: App acessível de fora do cluster sem exposição além do necessário
O driver Kubernetes SHALL rotear o acesso externo a `/apps/{slug}` de cada sistema até o Pod
correspondente, e SHALL manter as demais portas do Pod (harness do agente, sidecars) inacessíveis
de fora do cluster.

#### Scenario: App alcançável pelo caminho publicado
- **WHEN** um editor com acesso ao sistema abre `/apps/{slug}` com o sistema provisionado pelo
  driver Kubernetes
- **THEN** a app responde normalmente, como ocorre no driver Docker

#### Scenario: Harness e sidecars não alcançáveis de fora do cluster
- **WHEN** alguém de fora do cluster tenta conectar direto na porta do harness do agente ou de um
  dos sidecars de um sistema
- **THEN** a tentativa falha, porque só a porta da app é roteada para fora do cluster

### Requirement: Limites de recursos mapeados para o Pod
O driver Kubernetes SHALL mapear os limites padrão de CPU, memória e disco configurados para a
plataforma nos limites de recursos do Pod de cada sistema, com a quantidade de processos sendo
melhor-esforço, sem garantia de bloqueio rígido por container.

#### Scenario: Limite de CPU e memória aplicado
- **WHEN** um sistema é provisionado pelo driver Kubernetes
- **THEN** o Pod resultante tem limites de CPU e memória equivalentes aos limites padrão
  configurados para a plataforma

#### Scenario: Quantidade de processos sem bloqueio garantido
- **WHEN** um processo dentro do container do agente tenta abrir muito mais processos filhos do
  que o limite padrão configurado
- **THEN** o driver Kubernetes não garante bloquear essa tentativa da mesma forma rígida que o
  driver Docker bloqueia hoje — limitação conhecida e documentada, não uma falha silenciosa

### Requirement: Reconciliação do estado dos Pods
O driver Kubernetes SHALL, ao iniciar e periodicamente, reconciliar o estado real dos Pods de
sistema com o estado registrado no portal, corrigindo divergências da mesma forma que o driver
Docker já faz para containers. Um Pod que diverge da configuração vigente do portal (sem o
container auxiliar `git`, ou com imagem ou Secrets de pull diferentes dos configurados) SHALL ser
tratado como ausente e recriado, preservando o workspace e o repositório do sistema.

#### Scenario: Pod ausente é recriado
- **WHEN** a reconciliação do driver Kubernetes encontra um sistema ativo sem Pod correspondente
  no cluster
- **THEN** o driver recria o Pod daquele sistema

#### Scenario: Pod divergente da configuração é recriado
- **WHEN** a reconciliação do driver Kubernetes encontra o Pod de um sistema ativo sem o container
  `git`, ou com imagem ou Secrets de pull diferentes da configuração atual do portal
- **THEN** o driver recria o Pod daquele sistema com a configuração atual
- **AND** o workspace e o histórico de checkpoints do sistema continuam os mesmos

### Requirement: Portal alcança o harness de cada sistema pela rede interna do cluster
Quando o driver de provisionamento ativo é Kubernetes e o portal roda dentro do cluster, o
driver SHALL expor a porta do harness do agente de cada sistema com agente por um endereço
alcançável pelo portal através da rede interna do cluster. O driver SHALL NOT expor porta de
harness para sistemas só implantação, que não têm agente.

#### Scenario: Portal conversa com o harness do sistema
- **WHEN** o portal, rodando dentro do cluster, envia um pedido ao harness de um sistema
  provisionado pelo driver Kubernetes
- **THEN** o harness responde, incluindo o streaming de eventos da execução, exatamente como
  ocorre com um sistema provisionado pelo driver Docker

#### Scenario: Sistema só implantação não publica porta de harness
- **WHEN** o driver Kubernetes publica um sistema só implantação
- **THEN** o endereço interno do sistema expõe apenas a porta da app

### Requirement: Persistência dos dados operacionais do portal quando o driver é Kubernetes
Quando o driver de provisionamento ativo é Kubernetes, os dados operacionais do próprio portal
(sistemas, checkpoints, uso de tokens e demais registros da plataforma) SHALL persistir através
de recriações do processo do portal, com a mesma durabilidade que esses dados já têm hoje fora do
cluster.

#### Scenario: Dados do portal sobrevivem à recriação do processo
- **WHEN** o processo do portal é recriado, rodando dentro do cluster com o driver Kubernetes
  ativo
- **THEN** os sistemas, checkpoints e demais registros da plataforma continuam presentes depois,
  sem perda

### Requirement: Paridade observável entre drivers de provisionamento
O portal SHALL apresentar um sistema provisionado pelo driver Kubernetes com o mesmo comportamento
observável, definido pelas capabilities `container-lifecycle`, `app-serving` e `agent-harness`,
que um sistema provisionado pelo driver Docker — independentemente de qual driver está ativo.

#### Scenario: Sistema ativo e acessível igual nos dois drivers
- **WHEN** um sistema é provisionado com o driver Kubernetes ativo
- **THEN** ele fica ativo, acessível em `/apps/{slug}` e reconciliável exatamente como um sistema
  provisionado com o driver Docker ativo

#### Scenario: Troca de driver imperceptível ao editor do sistema
- **WHEN** o administrador da plataforma muda a configuração do driver de provisionamento ativo
- **THEN** editores dos sistemas já existentes não percebem diferença no comportamento do portal

#### Scenario: Chat com o agente funciona igual nos dois drivers
- **WHEN** um editor conversa com o agente de um sistema provisionado com o driver Kubernetes
  ativo
- **THEN** o chat, o streaming de eventos, a interrupção de execução e os checkpoints funcionam
  exatamente como definido pela capability `agent-harness`, igual a um sistema provisionado com o
  driver Docker ativo

### Requirement: Escrita no workspace sem caminho local acessível ao portal
O driver Kubernetes SHALL expor um mecanismo para que o portal escreva arquivos no workspace de um
sistema sem depender de um caminho local montado — já que, ao contrário do bind mount do driver
Docker, a PVC do workspace só é visível de dentro do cluster.

#### Scenario: Guidelines chegam ao workspace real do sistema
- **WHEN** o portal materializa AGENTS.md e os templates canônicos para um sistema provisionado
  pelo driver Kubernetes
- **THEN** os arquivos aparecem no workspace real que o agente do sistema vê, e não num caminho
  local do processo do portal

#### Scenario: Container do agente ainda não está pronto
- **WHEN** o portal tenta escrever no workspace de um sistema cujo Pod ou container do agente
  ainda não está em execução
- **THEN** o portal aguarda a prontidão do container ou refaz a tentativa, em vez de falhar a
  execução silenciosamente ou descartar a escrita sem registrar o problema

### Requirement: Remoção do armazenamento persistente do workspace na exclusão definitiva
O driver Kubernetes SHALL remover, via API do Kubernetes, o armazenamento persistente do workspace
de um sistema quando esse sistema é definitivamente excluído, para que a exclusão não deixe
armazenamento órfão no cluster.

#### Scenario: Exclusão definitiva remove a PVC do workspace
- **WHEN** um administrador exclui definitivamente um sistema provisionado pelo driver Kubernetes
- **THEN** a PVC do workspace desse sistema deixa de existir no cluster

#### Scenario: Arquivamento e reprovisionamento preservam a PVC
- **WHEN** um sistema provisionado pelo driver Kubernetes é arquivado, removido por
  `driver.remove()`, ou reprovisionado
- **THEN** a PVC do seu workspace continua existindo, sem perda de conteúdo

### Requirement: Modo de roteamento escolhido pela instalação
O driver Kubernetes SHALL publicar a rota `/apps/{slug}` de cada sistema no modo de roteamento
configurado para a instalação: `ingressroute`, o padrão, com os objetos de rota do Traefik usados
até esta versão, ou `gateway`, pela Gateway API. Um modo desconhecido SHALL impedir o portal de
subir, com mensagem que nomeie os modos aceitos.

#### Scenario: Modo padrão publica como antes
- **GIVEN** uma instalação sem modo de roteamento configurado
- **WHEN** um sistema é provisionado pelo driver Kubernetes
- **THEN** a rota do sistema é publicada com os mesmos objetos de rota do Traefik da versão
  anterior, e a app responde em `/apps/{slug}`

#### Scenario: Modo gateway publica pela Gateway API
- **GIVEN** uma instalação com o modo de roteamento `gateway`
- **WHEN** um sistema é provisionado pelo driver Kubernetes
- **THEN** a rota do sistema é publicada pela Gateway API, e a app responde em `/apps/{slug}`

#### Scenario: Modo desconhecido
- **WHEN** o portal sobe com um modo de roteamento que não é `ingressroute` nem `gateway`
- **THEN** o portal não sobe, e a mensagem diz quais modos são aceitos

### Requirement: Rota de sistema publicada pela Gateway API da instalação
No modo de roteamento `gateway`, o driver Kubernetes SHALL publicar a rota `/apps/{slug}` de cada
sistema como rota padrão da Gateway API, ligada ao `Gateway` configurado para a instalação, sem
usar objetos de rota próprios de um controlador de entrada. Só a etapa de autenticação da rota
SHALL poder referenciar uma extensão do controlador.

#### Scenario: Rota ligada ao Gateway da instalação
- **GIVEN** uma instalação com o modo de roteamento `gateway`
- **WHEN** um sistema é provisionado pelo driver Kubernetes
- **THEN** existe uma rota da Gateway API para `/apps/{slug}` ligada ao `Gateway` da instalação, e
  nenhum objeto de rota próprio do controlador de entrada é criado para o sistema

#### Scenario: Gateway existente informado na instalação
- **GIVEN** uma instalação com o modo de roteamento `gateway`, configurada para usar um `Gateway`
  que já existia no cluster
- **WHEN** um sistema é provisionado pelo driver Kubernetes
- **THEN** a rota do sistema fica ligada a esse `Gateway`, e a app responde em `/apps/{slug}`

### Requirement: Rota da app não capturada pela rota do portal
Em qualquer modo de roteamento, quando a rota do próprio portal estiver publicada num host, o
driver Kubernetes SHALL publicar a rota de cada sistema de modo que as requisições a
`/apps/{slug}` nesse host cheguem à app do sistema, e não ao portal.

#### Scenario: App e portal no mesmo host
- **GIVEN** a rota do portal publicada no host `aidb.exemplo.com`, em qualquer um dos dois modos
- **WHEN** um usuário com acesso ao sistema abre `aidb.exemplo.com/apps/{slug}`
- **THEN** quem responde é a app do sistema, e as demais páginas desse host continuam chegando ao
  portal

### Requirement: Autenticação da app preservada nos dois modos de roteamento
Em qualquer modo de roteamento, a rota de cada sistema SHALL manter o comportamento de acesso
definido pela capability `app-serving`: verificação da sessão em cada requisição, inclusive
WebSocket, retorno ao endereço pedido depois do login, e identidade injetada pelo portal, nunca a
enviada pelo cliente.

#### Scenario: Sem sessão, volta ao caminho pedido depois do login
- **WHEN** um usuário sem sessão abre `/apps/{slug}/relatorios` de um sistema provisionado pelo
  driver Kubernetes, em qualquer um dos dois modos
- **THEN** é levado ao login e, depois de entrar com acesso ao sistema, chega a
  `/apps/{slug}/relatorios`

#### Scenario: WebSocket da app passa pela verificação
- **WHEN** a app de um sistema provisionado pelo driver Kubernetes abre uma conexão WebSocket a
  partir de uma sessão com acesso ao sistema, em qualquer um dos dois modos
- **THEN** a conexão é estabelecida, e sem sessão válida ela é recusada

#### Scenario: Identidade forjada descartada
- **WHEN** um cliente envia a `/apps/{slug}` uma identidade forjada junto da requisição, em
  qualquer um dos dois modos
- **THEN** a app recebe só a identidade emitida pelo portal para aquela sessão

### Requirement: Troca de modo de roteamento sem reprovisionamento
Ao subir com um modo de roteamento diferente do usado na publicação anterior, o portal SHALL
republicar a rota de cada sistema ativo no modo novo e remover os objetos de rota do outro modo,
nos dois sentidos, sem exigir que o sistema seja reprovisionado nem reiniciar o Pod dele.

#### Scenario: De ingressroute para gateway
- **GIVEN** um sistema ativo publicado no modo `ingressroute`
- **WHEN** o portal sobe com o modo `gateway`
- **THEN** a app do sistema responde em `/apps/{slug}` pela rota da Gateway API, o Pod do sistema
  não é recriado, e os objetos do modo `ingressroute` deixam de existir

#### Scenario: De gateway de volta para ingressroute
- **GIVEN** um sistema ativo publicado no modo `gateway`
- **WHEN** o portal sobe com o modo `ingressroute`
- **THEN** a app do sistema responde em `/apps/{slug}` pelos objetos de rota do Traefik, o Pod do
  sistema não é recriado, e a rota da Gateway API do sistema deixa de existir

### Requirement: Remoção da rota apaga os objetos dos dois modos
Ao remover a rota de um sistema, o driver Kubernetes SHALL apagar os objetos de rota do sistema
dos dois modos de roteamento, tratando como sucesso a ausência de qualquer um deles.

#### Scenario: Sistema publicado num modo só é removido
- **GIVEN** um sistema cuja rota existe só no modo `ingressroute`
- **WHEN** a rota do sistema é removida, com qualquer modo configurado
- **THEN** os objetos de rota do sistema deixam de existir, e a ausência dos objetos do modo
  `gateway` não causa erro

### Requirement: Pod de sistema sem credencial do cluster
O Pod de cada sistema SHALL ser criado sem o token da ServiceAccount montado.

#### Scenario: Criação do Pod
- **WHEN** o driver cria o Pod de um sistema
- **THEN** a especificação do Pod traz `automountServiceAccountToken: false`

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

### Requirement: Credenciais do Pod de sistema guardadas em Secret
O driver Kubernetes SHALL guardar num Secret por sistema as credenciais que os containers do Pod recebem por variável de ambiente (conexões de banco, credencial do provedor de LLM, segredo de identidade, tokens internos), referenciando-o no Pod, sem o valor no spec. O portal SHALL escrever esse Secret sem precisar de permissão para ler Secrets, e SHALL apagá-lo junto com o Pod no arquivamento.

#### Scenario: Leitura do spec do Pod
- **WHEN** alguém com permissão só de ler Pods consulta o Pod de um sistema com conexão de banco
- **THEN** nenhuma credencial aparece no spec, só a referência ao Secret

#### Scenario: Sistema arquivado
- **WHEN** um sistema é arquivado
- **THEN** o Secret dele é apagado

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

### Requirement: Lista de destinos do proxy fora do spec do Pod
O driver Kubernetes SHALL entregar ao proxy de saída a lista de destinos por um objeto do cluster montado, só para leitura, apenas no container do proxy, e SHALL atualizá-lo sem recriar o Pod. Ao retirar destinos, a política de rede SHALL ser aplicada antes da lista. Um Pod cujo proxy ainda recebe a lista pelo ambiente SHALL ser recriado pela reconciliação.

#### Scenario: Troca mantém o Pod
- **WHEN** um admin muda a lista de domínios, o modo restrito ou o acesso à internet
- **THEN** o Pod e todos os containers dele continuam os mesmos

#### Scenario: Agente não alcança a lista
- **WHEN** o spec do Pod de um sistema é inspecionado
- **THEN** só o container do proxy tem a lista montada

#### Scenario: Falha no meio da troca
- **WHEN** a API do cluster falha ao gravar a lista nova
- **THEN** a passada seguinte da reconciliação grava a lista atual, sem recriar o Pod

#### Scenario: Pod de versão anterior
- **WHEN** a reconciliação encontra um Pod criado por uma versão que passava a lista pelo ambiente
- **THEN** ela o recria com a lista montada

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
