# db-connection-access Specification

## Purpose
Define quem pode usar cada conexão do catálogo de bancos: a autorização por sistema dada por quem gere o catálogo, com o modo de acesso e o alias, a ativação pelo dono do sistema, a revogação imediata e os avisos ao dono.

## Requirements

### Requirement: Autorização de conexão por sistema
O portal SHALL permitir que quem gere o catálogo (DB Manager ou admin) autorize uma conexão do catálogo para um sistema, definindo o alias e o modo de acesso, e SHALL manter no máximo uma autorização por par conexão e sistema. Um sistema SHALL NOT usar uma conexão sem autorização vigente.

#### Scenario: DB Manager autoriza conexão para um sistema
- **WHEN** um DB Manager autoriza a conexão `Vendas prod` para o sistema X com o alias `vendas` em `read_only`
- **THEN** a conexão passa a aparecer como disponível na tela do sistema X, ainda desligada

#### Scenario: Mesma conexão autorizada para dois sistemas
- **WHEN** um DB Manager autoriza a mesma conexão para os sistemas X e Y
- **THEN** cada sistema tem a própria autorização, com alias, modo e estado independentes

#### Scenario: Autorização duplicada é recusada
- **WHEN** um DB Manager tenta autorizar para o sistema X uma conexão que já está autorizada para X
- **THEN** o portal recusa informando que a autorização já existe

#### Scenario: Quem não gere o catálogo não autoriza
- **WHEN** um editor que não é DB Manager nem admin tenta autorizar uma conexão para o próprio sistema
- **THEN** o portal recusa com mensagem de permissão insuficiente

#### Scenario: DB Manager autoriza para sistema próprio
- **WHEN** um usuário que é editor e DB Manager autoriza uma conexão para um sistema do qual é dono
- **THEN** o portal permite a autorização

### Requirement: Sistemas visíveis ao autorizar
Ao autorizar, o portal SHALL oferecer a quem gere o catálogo a lista de todos os sistemas com nome, slug e dono, e SHALL NOT conceder por isso acesso ao chat, ao código, à app nem à auditoria de sistemas que essa pessoa não acessaria de outra forma.

#### Scenario: DB Manager escolhe um sistema alheio
- **WHEN** um DB Manager abre a autorização de uma conexão
- **THEN** vê todos os sistemas com nome, slug e dono, inclusive os que não são dele

#### Scenario: DB Manager não entra no sistema alheio
- **WHEN** um DB Manager que não é dono, admin nem membro de grupo vinculado tenta abrir a página do sistema X
- **THEN** o portal recusa o acesso, mesmo havendo conexões autorizadas por ele para X

### Requirement: Ativação pelo dono do sistema
O portal SHALL permitir que quem gerencia o sistema (dono ou admin) ligue e desligue cada conexão autorizada para ele por uma chave, sem informar alias nem modo. Antes de aplicar, o portal SHALL avisar que a app e o agente reiniciam. Somente conexões ligadas SHALL ser entregues ao agente e à app gerada do sistema.

#### Scenario: Conexão autorizada e inativa não chega ao agente
- **WHEN** uma conexão está autorizada para o sistema X mas o dono não a ligou
- **THEN** o agente de X não tem ferramenta para esse banco e a app de X não recebe variável de ambiente para ele

#### Scenario: Dono ativa a conexão
- **WHEN** o dono do sistema X liga uma conexão autorizada e confirma o aviso
- **THEN** o agente e a app de X passam a receber essa conexão com o alias e o modo da autorização

#### Scenario: Dono desiste
- **WHEN** o dono aciona a chave e cancela o aviso
- **THEN** a chave volta à posição anterior e nada muda no sistema

#### Scenario: Dono desativa a conexão
- **WHEN** o dono do sistema X desliga uma conexão ativa e confirma o aviso
- **THEN** o agente e a app de X deixam de recebê-la, e a autorização continua disponível para ser ligada de novo

#### Scenario: Quem não gerencia o sistema não ativa
- **WHEN** um membro de grupo vinculado ao sistema X, que não é dono nem admin, tenta ligar uma conexão
- **THEN** o portal recusa com mensagem de permissão insuficiente

### Requirement: Indicação de DDL liberada
O portal SHALL destacar toda conexão ativa em modo `schema_admin` com a data desde a qual esse modo está em vigor, no painel de bancos do sistema e na lista de autorizações vista por quem gere o catálogo.

#### Scenario: Selo na página do sistema
- **WHEN** uma conexão do sistema X está ativa em `schema_admin` desde o dia 24
- **THEN** o painel de bancos de X mostra que a DDL está liberada desde o dia 24

#### Scenario: Selo para o DB Manager
- **WHEN** um DB Manager abre as autorizações de uma conexão ativa em `schema_admin` no sistema X
- **THEN** a autorização de X aparece destacada com a data desde a qual a DDL está liberada

#### Scenario: Selo some ao rebaixar
- **WHEN** o modo vigente deixa de ser `schema_admin`
- **THEN** o destaque deixa de aparecer nos dois lugares

### Requirement: Confirmação ao conceder schema_admin em conexão compartilhada
Quando quem gere o catálogo define o modo `schema_admin` para um sistema numa conexão que também está autorizada para outros sistemas, o portal SHALL listar esses outros sistemas e exigir confirmação antes de aplicar.

#### Scenario: Conexão compartilhada pede confirmação
- **WHEN** um DB Manager define o modo `schema_admin` para o sistema X numa conexão também autorizada para Y e Z
- **THEN** o portal mostra Y e Z como sistemas que usam o mesmo banco e só aplica após confirmação

#### Scenario: Conexão de um único sistema não pede confirmação
- **WHEN** um DB Manager define o modo `schema_admin` numa conexão autorizada apenas para o sistema X
- **THEN** o portal aplica o modo sem a confirmação de compartilhamento

### Requirement: Revogação imediata
O portal SHALL permitir que quem gere o catálogo revogue a autorização de um sistema a qualquer momento, e a revogação SHALL cessar na hora a entrega da conexão ao agente e à app daquele sistema, sem depender de ação do dono.

#### Scenario: Revogação de conexão ativa
- **WHEN** um DB Manager revoga a autorização de uma conexão ativa no sistema X
- **THEN** o agente e a app de X deixam de receber essa conexão imediatamente, e ela some das conexões disponíveis de X

#### Scenario: Revogação não afeta outros sistemas
- **WHEN** um DB Manager revoga a autorização do sistema X numa conexão também ativa no sistema Y
- **THEN** o sistema Y continua recebendo a conexão sem interrupção

#### Scenario: Revogação de conexão inativa
- **WHEN** um DB Manager revoga uma autorização que o dono nunca ativou
- **THEN** a conexão deixa de aparecer como disponível no sistema

### Requirement: Aviso ao dono sobre revogação e rebaixamento
Quando a revogação, a redução do modo ou a exclusão da conexão do catálogo alterar o que um sistema recebe, o portal SHALL exibir no painel de bancos desse sistema um aviso com o que mudou, a data e o autor, até que quem gerencia o sistema o dispense.

#### Scenario: Aviso de revogação
- **WHEN** um DB Manager revoga uma conexão que estava ativa no sistema X com o alias `vendas`
- **THEN** o painel de bancos de X mostra que a conexão `vendas` foi revogada, com data e autor

#### Scenario: Aviso de rebaixamento
- **WHEN** um DB Manager muda de `schema_admin` para `read_write` o modo de uma conexão ativa no sistema X
- **THEN** o painel de bancos de X mostra a redução, com data e autor

#### Scenario: Dono dispensa o aviso
- **WHEN** quem gerencia o sistema dispensa um aviso
- **THEN** o aviso deixa de aparecer

#### Scenario: Mudança sem efeito não gera aviso
- **WHEN** um DB Manager revoga ou reduz o modo de uma autorização desligada
- **THEN** nenhum aviso é exibido ao dono

### Requirement: Modo de acesso por autorização
Cada autorização SHALL ter um único modo de acesso, definido por quem gere o catálogo, entre `read_only`, `read_write` e `schema_admin`, com `read_write` como padrão. Quem gere o catálogo SHALL poder alterar o modo a qualquer momento. O dono do sistema SHALL ver o modo e SHALL NOT alterá-lo.

#### Scenario: Modo padrão
- **WHEN** um DB Manager autoriza uma conexão sem escolher o modo
- **THEN** a autorização fica em `read_write`

#### Scenario: Modos diferentes para a mesma conexão
- **WHEN** um DB Manager autoriza a mesma conexão em `read_only` para o sistema X e em `read_write` para o sistema Y
- **THEN** cada sistema fica limitado ao próprio modo

#### Scenario: Dono não altera o modo
- **WHEN** um pedido para mudar o modo chega em nome do dono, que não gere o catálogo
- **THEN** o portal recusa com mensagem de permissão insuficiente

#### Scenario: Modo em vigor preservado na atualização
- **WHEN** uma conexão ativa em `read_only` com teto `read_write` passa a esta versão do portal
- **THEN** a autorização fica em `read_only`, e o agente e a app continuam com o mesmo acesso

### Requirement: Alias definido na autorização
Ao autorizar uma conexão, quem gere o catálogo SHALL informar um alias, que identifica a conexão para o agente e para a app daquele sistema. O alias SHALL ser único entre as autorizações do sistema, ativas ou não, SHALL poder ser alterado por quem gere o catálogo enquanto a conexão estiver desligada e SHALL NOT mudar enquanto ela estiver ligada.

#### Scenario: Alias pré-preenchido
- **WHEN** um DB Manager escolhe o sistema ao autorizar a conexão `Estoque legado`
- **THEN** o campo de alias vem preenchido com `estoque-legado` e pode ser alterado

#### Scenario: Alias em uso é recusado
- **WHEN** um DB Manager informa um alias que outra autorização do mesmo sistema já usa, ou que geraria a mesma variável de ambiente
- **THEN** o portal recusa informando o conflito

#### Scenario: Alias inválido é recusado
- **WHEN** um DB Manager informa um alias vazio ou com caracteres além de letras, dígitos, hífen e sublinhado
- **THEN** o portal recusa informando o formato aceito

#### Scenario: Alias não muda com a conexão ativa
- **WHEN** um DB Manager tenta alterar o alias de uma conexão ligada
- **THEN** o portal não oferece nem aceita a alteração

#### Scenario: Alias preservado ao desligar
- **WHEN** o dono desliga e volta a ligar uma conexão
- **THEN** o alias e a variável de ambiente são os mesmos

#### Scenario: Autorização antiga sem alias
- **WHEN** uma conexão autorizada e nunca ativada passa a esta versão do portal
- **THEN** recebe um alias sugerido pelo nome no catálogo, sem repetir outro do sistema, e o dono pode ligá-la

#### Scenario: Alias repetido herdado
- **WHEN** duas autorizações antigas do mesmo sistema têm o mesmo alias e o dono tenta ligar a segunda com a primeira ligada
- **THEN** o portal recusa e orienta a falar com quem gere os bancos, e o catálogo aponta a repetição

#### Scenario: Renomear no catálogo não afeta o alias
- **WHEN** um DB Manager renomeia no catálogo uma conexão ativa no sistema X
- **THEN** o alias em X permanece o mesmo e a app de X continua recebendo a mesma variável de ambiente

### Requirement: Mudança de modo com efeito imediato
Quando quem gere o catálogo muda o modo de uma autorização ativa, o portal SHALL aplicar o novo modo na hora ao agente e à app do sistema, sem depender do dono.

#### Scenario: Modo reduzido
- **WHEN** uma conexão está ativa em `schema_admin` no sistema X e um DB Manager muda o modo para `read_write`
- **THEN** a conexão passa imediatamente a valer em `read_write` para o agente de X

#### Scenario: Modo elevado
- **WHEN** uma conexão está ativa em `read_only` no sistema X e um DB Manager muda o modo para `read_write`
- **THEN** o agente e a app de X passam a poder escrever, sem ação do dono

#### Scenario: Conexão desligada
- **WHEN** um DB Manager muda o modo de uma conexão desligada no sistema X
- **THEN** nada reinicia, e o novo modo vale quando o dono a ligar
