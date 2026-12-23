## ADDED Requirements

### Requirement: Rede do agente limitada a TCP comum
No modo `sandboxed`, o supervisor SHALL negar ao agente a criação de socket IP que não seja TCP comum (UDP, bruto, SCTP, MPTCP), de socket de pacote, `AF_ALG` e `AF_VSOCK`, e o envio com TCP Fast Open, que abre conexão sem passar pela regra de portas.

#### Scenario: Datagrama para fora
- **WHEN** o agente confinado, ou um processo filho dele, tenta criar um socket UDP em IPv4 ou IPv6
- **THEN** a criação falha por permissão negada

#### Scenario: Conexão dentro do envio
- **WHEN** o agente confinado envia dados com TCP Fast Open para uma porta não liberada
- **THEN** o envio falha e nenhuma conexão é aberta

#### Scenario: Comunicação local segue funcionando
- **WHEN** o agente usa socket Unix ou conexão TCP em loopback para uma porta liberada
- **THEN** a operação funciona normalmente

### Requirement: Namespace de usuário negado por qualquer chamada
No modo `sandboxed`, o supervisor SHALL negar ao agente a criação de namespace de usuário por `unshare`, `clone` ou `clone3`, sem impedir a criação de threads e processos.

#### Scenario: Namespace por clone
- **WHEN** o agente chama `clone` pedindo um namespace de usuário
- **THEN** a chamada falha por permissão negada

#### Scenario: Threads e processos comuns
- **WHEN** o agente cria threads ou processos filhos
- **THEN** a criação funciona, porque a biblioteca C volta ao `clone` quando o `clone3` não está disponível

### Requirement: App gerada não alcança o banco como se fosse o agente
No modo `sandboxed`, o supervisor SHALL negar à app gerada conexão TCP às portas de origem `agente` do proxy de banco e às dos endpoints MCP, de modo que o acesso dela ao banco passe só pela porta de origem `app`. Isso SHALL valer também para sistemas sem agente.

#### Scenario: App tenta a porta do agente
- **WHEN** a app gerada tenta conectar à porta de origem `agente` ou à do MCP de uma conexão
- **THEN** a tentativa falha por permissão negada

#### Scenario: App usa a própria porta
- **WHEN** a app gerada conecta à porta de origem `app` da conexão
- **THEN** a conexão é estabelecida normalmente

### Requirement: App gerada recebe só o ambiente de que precisa
O supervisor SHALL subir a app gerada sem a credencial do provedor de LLM e sem as variáveis internas do supervisor, mantendo o segredo de identidade, os endereços de banco e os de API externa.

#### Scenario: Credencial do provedor
- **WHEN** a app gerada lê o próprio ambiente
- **THEN** a credencial do provedor de LLM do sistema não está nele

### Requirement: Rede do agente restrita às portas de loopback do sistema
O supervisor do container SHALL instalar, para o agente confinado em modo `sandboxed`, regras de rede que permitem conexão TCP de saída apenas às portas calculadas para o sistema, negando por padrão qualquer outra porta — incluindo 443 e 80, cuja saída direta deixa de estar entre as portas calculadas por padrão. As portas calculadas SHALL incluir as dos endpoints MCP de banco do sistema e SHALL NOT incluir nenhuma porta do proxy de banco nem de banco real.

#### Scenario: Conexão a uma porta liberada funciona normalmente
- **WHEN** o agente confinado, ou um processo filho seu, abre uma conexão TCP de saída para uma porta que está na lista calculada para o sistema
- **THEN** a conexão é estabelecida normalmente, como se o confinamento de rede não existisse

#### Scenario: Conexão a uma porta não liberada é negada antes de alcançar a rede
- **WHEN** o agente confinado, ou um processo filho seu, tenta abrir uma conexão TCP de saída para uma porta que não está na lista calculada para o sistema — por exemplo, a porta real de um banco de dados, contornando o proxy de gate
- **THEN** a tentativa falha imediatamente por permissão negada, sem depender de a porta estar ou não alcançável na rede e sem travar o processo que tentou

#### Scenario: Lista de portas liberadas varia com as conexões do sistema
- **WHEN** um sistema tem mais de uma conexão de banco ativa, cada uma com o próprio endpoint MCP no sidecar de banco
- **THEN** o agente desse sistema alcança todos os endpoints MCP das suas conexões, e nenhuma porta do proxy de banco, seja de origem `agente` ou `app`

#### Scenario: Porta de origem agente do proxy não é liberada
- **WHEN** o agente confinado, ou um processo filho seu, tenta abrir conexão com a porta de origem `agente` do proxy de banco
- **THEN** a tentativa falha por permissão negada, e o acesso a dados só acontece pela ferramenta MCP

#### Scenario: Broker e DNS não entram na lista liberada
- **WHEN** a lista de portas liberadas de um sistema é calculada, com o broker de inferência ligado ou desligado
- **THEN** nem a porta do broker nem a 53 aparecem nela: a regra é por porta, em qualquer endereço, e o agente chega ao broker pelo proxy de saída, que confere o destino e resolve os nomes

#### Scenario: Confinamento de rede empilha sobre o de filesystem sem enfraquecê-lo
- **WHEN** o agente confinado já tem o confinamento de filesystem da etapa anterior em vigor e o supervisor instala, em seguida, o confinamento de rede
- **THEN** as regras de filesystem continuam valendo exatamente como antes, e as de rede passam a valer também — nenhuma das duas camadas enfraquece a outra

#### Scenario: Sistemas fora do modo sandboxed não são afetados
- **WHEN** um sistema está em modo `legacy` ou `reduced`
- **THEN** nenhuma regra de rede é instalada, e o comportamento de rede do container permanece o mesmo de antes desta mudança

#### Scenario: 443 e 80 não entram mais na lista liberada por padrão
- **WHEN** a lista de portas liberadas de um sistema em modo `sandboxed` é calculada
- **THEN** 443 e 80 não aparecem nela, a menos que coincidam com a porta calculada de algum proxy do próprio sistema (MCP de banco ou o proxy HTTP(S)) — a saída HTTP(S) direta, fora de um proxy, deixa de estar disponível

#### Scenario: Porta do proxy HTTP(S) liberada como as demais
- **WHEN** um sistema em modo `sandboxed` é provisionado com o proxy HTTP(S) de saída (capability `https-forward-proxy`)
- **THEN** a porta desse proxy entra na lista de portas liberadas do agente, calculada junto das demais

## REMOVED Requirements

### Requirement: Confinamento de rede por porta TCP
**Reason**: liberava ao agente a porta do broker e a do DNS em qualquer endereço. Substituído por "Rede do agente restrita às portas de loopback do sistema".
**Migration**: recriar os sistemas com a imagem nova. Ferramenta que ignore `HTTP_PROXY` precisa passar a usar o proxy de saída para chegar ao broker.
