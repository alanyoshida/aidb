# agent-sandbox Specification

## Purpose

Confina o processo do agente e toda a árvore de processos que ele gerar a um conjunto de caminhos e syscalls declarados no perfil do agente, auto-imposto pelo supervisor do container antes de executar o agente, sem depender de nenhum componente externo ou privilégio no host.

## Requirements

### Requirement: Confinamento auto-imposto antes de executar o agente
O supervisor do container SHALL instalar um filtro de syscalls e um conjunto de regras de acesso a caminhos antes de dar `exec` no comando do agente declarado pelo perfil, de modo que o confinamento esteja em vigor antes de qualquer código do agente correr.

#### Scenario: Confinamento em vigor antes do primeiro código do agente
- **WHEN** o container de um sistema inicia e o supervisor sobe o agente
- **THEN** o filtro de syscalls e as regras de caminho já estão instalados no momento em que o comando do agente começa a executar

#### Scenario: Confinamento herdado por toda a árvore de processos
- **WHEN** o agente, já confinado, inicia um processo filho (como o próprio opencode, um shell ou um script escrito por ele)
- **THEN** o processo filho herda o mesmo filtro de syscalls e as mesmas regras de caminho, sem exceção

#### Scenario: Confinamento é irrevogável
- **WHEN** o agente ou qualquer processo filho tenta remover ou afrouxar o confinamento em vigor
- **THEN** a tentativa falha, porque nenhum processo confinado tem permissão de kernel para reverter as regras já instaladas

### Requirement: Política de acesso a caminhos derivada do perfil do agente
O supervisor SHALL derivar as regras de acesso a caminhos exclusivamente dos `readable_paths` e `writable_paths` declarados no perfil do agente em uso, liberando leitura e escrita apenas sob os caminhos graváveis do perfil, leitura e execução apenas sob os caminhos legíveis do perfil, e negando por padrão qualquer caminho fora dessa lista.

#### Scenario: Escrita fora dos caminhos graváveis é negada
- **WHEN** o agente confinado tenta escrever em um caminho que não está entre os `writable_paths` do seu perfil
- **THEN** a escrita é recusada pelo kernel, independentemente da identidade de execução do processo

#### Scenario: Leitura dentro dos caminhos declarados funciona normalmente
- **WHEN** o agente confinado lê ou executa um arquivo sob um caminho declarado em `readable_paths` ou `writable_paths` do seu perfil
- **THEN** a operação é permitida e se comporta como antes do confinamento

#### Scenario: Trabalho essencial do agente continua funcionando
- **WHEN** o agente confinado gera uma app, grava checkpoints git no workspace e o supervisor sobe a app gerada
- **THEN** o workspace permanece gravável, os checkpoints continuam sendo criados e a app atende na porta esperada, sem exigir ajuste manual às regras de caminho

### Requirement: Política de syscalls nega chamadas que desarmariam o confinamento
O supervisor SHALL negar por padrão, para o agente confinado e toda sua árvore de processos, o conjunto de syscalls que não servem ao trabalho de gerar e servir uma app e que, se permitidas, dariam ao agente meios de escapar do confinamento ou de obter visibilidade sobre o host além do seu workspace.

#### Scenario: Syscall de fuga do confinamento é negada
- **WHEN** o agente confinado ou um processo filho seu chama uma syscall do conjunto negado (como `ptrace`, `bpf`, `mount`, `setns`, `perf_event_open`, `process_vm_readv`, `process_vm_writev`, `unshare` com `CLONE_NEWUSER`, `pivot_root` ou `io_uring_setup`)
- **THEN** a chamada falha, e o processo que a fez não trava nem perde o restante da sua capacidade de operar

#### Scenario: Syscalls necessárias ao runtime do agente permanecem disponíveis
- **WHEN** o runtime do agente usa uma syscall necessária ao seu próprio funcionamento que não está no conjunto negado (como a usada para memória executável compatível com W^X)
- **THEN** a chamada é permitida e o agente continua operando normalmente

### Requirement: Resposta explícita quando o host não suporta o confinamento
O portal SHALL determinar, por host, se o confinamento de caminhos é suportado pelo kernel, e SHALL aplicar um comportamento explícito e documentado quando não é suportado, em vez de subir o agente silenciosamente sem o confinamento esperado.

#### Scenario: Host sem suporte em ambiente de produção
- **WHEN** um sistema é provisionado em um host de produção sem suporte ao confinamento de caminhos
- **THEN** o provisionamento falha de forma explícita e registrada, em vez de subir o container sem o confinamento

#### Scenario: Host sem suporte em ambiente de desenvolvimento
- **WHEN** um sistema é provisionado em um host de desenvolvimento sem suporte ao confinamento de caminhos
- **THEN** o container sobe sem o confinamento de caminhos, e essa degradação fica visível para quem provisionou, em vez de passar despercebida

#### Scenario: Confinamento de syscalls independe do suporte a caminhos
- **WHEN** o host não suporta o confinamento de caminhos mas suporta o filtro de syscalls
- **THEN** o filtro de syscalls é instalado mesmo assim, já que as duas camadas são independentes

### Requirement: Confinamento é transparente ao chat e ao gate de destrutivas
O confinamento do agente SHALL operar inteiramente dentro do container do sistema, sob o supervisor, sem alterar o comportamento observável do chat, da geração de apps ou do gate de operações destrutivas.

#### Scenario: Fluxo de geração e aprovação não muda
- **WHEN** um usuário interage com o chat de um sistema cujo container tem o confinamento instalado
- **THEN** o fluxo de geração de apps e os pedidos de aprovação do gate se comportam exatamente como em um sistema sem o confinamento

### Requirement: App gerada não alcança a API do agente no modo sandboxed
No modo `sandboxed`, o supervisor SHALL subir a app gerada com uma regra de rede que nega conexão TCP às portas da API do agente do sistema, sem restringir as demais portas nem o acesso da app a arquivos. Quando a regra não pode ser instalada por erro, a app SHALL NOT subir sem ela.

#### Scenario: App não conecta à porta do harness
- **WHEN** a app gerada de um sistema `sandboxed`, ou um processo filho dela, tenta abrir conexão TCP para a porta do harness ou para a porta interna do agente, em loopback ou em qualquer outro endereço
- **THEN** a tentativa falha por permissão negada

#### Scenario: Demais conexões da app seguem funcionando
- **WHEN** a app gerada de um sistema `sandboxed` abre conexão TCP para qualquer outra porta, como a do proxy de banco
- **THEN** a conexão é estabelecida normalmente

#### Scenario: App não lê o ambiente dos outros processos do container
- **WHEN** a app gerada de um sistema `sandboxed` tenta ler pelo `/proc` o ambiente do supervisor ou do agente
- **THEN** a leitura é negada

#### Scenario: Falha ao instalar a regra não sobe a app desprotegida
- **WHEN** a instalação da regra de rede da app falha por erro num sistema `sandboxed`
- **THEN** a app não sobe e a tentativa é repetida, com a falha registrada

#### Scenario: Host sem direitos de rede no Landlock
- **WHEN** o kernel do host suporta Landlock sem direitos de rede
- **THEN** a app sobe sem a regra e o supervisor registra o aviso, como já ocorre com o confinamento de rede do agente

#### Scenario: Outros modos de execução não mudam
- **WHEN** o sistema está em modo `legacy` ou `reduced`
- **THEN** a app gerada sobe como antes, sem regra de rede

### Requirement: Regra de portas vale para todo protocolo de fluxo
No modo `sandboxed`, o supervisor SHALL negar, ao agente e à app gerada, a criação de socket IP de fluxo com protocolo diferente de TCP, para que a regra de portas não seja contornada por MPTCP ou SCTP. O erro devolvido SHALL ser o de protocolo não suportado, para que programas que tentam MPTCP por padrão voltem ao TCP comum.

#### Scenario: MPTCP para uma porta negada
- **WHEN** o agente confinado, a app gerada ou um processo filho deles tenta abrir um socket MPTCP
- **THEN** a criação do socket falha com protocolo não suportado, e nenhuma conexão é aberta

#### Scenario: TCP comum segue funcionando
- **WHEN** o mesmo processo abre um socket TCP comum, em IPv4 ou IPv6
- **THEN** o socket é criado normalmente, e a conexão segue a regra de portas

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
