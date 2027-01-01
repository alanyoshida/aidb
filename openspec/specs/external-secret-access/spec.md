# external-secret-access Specification

## Purpose
Define quem pode usar cada segredo do catálogo: a autorização por sistema dada pelo admin, com limite de chamadas, a ativação pelo dono do sistema com alias próprio, a revogação em até 5 segundos e os avisos ao dono.

## Requirements

### Requirement: Autorização de segredo por sistema
O portal SHALL permitir que um admin autorize um segredo do catálogo para um sistema, definindo um alias e um limite de chamadas por minuto, e SHALL manter no máximo uma autorização por par segredo e sistema. Um sistema SHALL NOT usar um segredo sem autorização.

#### Scenario: Admin autoriza um segredo para um sistema
- **WHEN** um admin autoriza o segredo "OpenAI" para o sistema X com o alias `openai` e limite de 60 chamadas por minuto
- **THEN** o segredo passa a aparecer como disponível para o sistema X, ainda inativo

#### Scenario: Mesmo segredo em dois sistemas
- **WHEN** um admin autoriza o mesmo segredo para os sistemas X e Y
- **THEN** cada sistema tem a própria autorização, com alias, limite e estado independentes

#### Scenario: Autorização duplicada é recusada
- **WHEN** um admin tenta autorizar para o sistema X um segredo já autorizado para X
- **THEN** o portal recusa informando que a autorização já existe

#### Scenario: Limite inválido é recusado
- **WHEN** um admin informa um limite menor que 1 ou acima do máximo permitido pelo portal
- **THEN** o portal recusa e informa a faixa aceita

#### Scenario: Alias em conflito é recusado
- **WHEN** um admin informa um alias que gera a mesma variável de ambiente de outra autorização do sistema
- **THEN** o portal recusa e informa o conflito

#### Scenario: Alias não muda com a API ligada
- **WHEN** um admin tenta alterar o alias de uma API ligada no sistema
- **THEN** o portal não oferece nem aceita a alteração

#### Scenario: Autorização antiga sem alias
- **WHEN** um segredo autorizado e desligado passa a esta versão do portal
- **THEN** recebe um alias sugerido pelo nome no catálogo, sem repetir outro do sistema

### Requirement: Ativação restrita a sistemas que isolam o agente
O portal SHALL permitir a ativação somente em sistemas cujo agente roda confinado por porta ou em sistemas só implantação, que não têm agente, e SHALL recusar a ativação nos demais informando o motivo, de modo que o gateway nunca fique ao alcance direto do agente.

#### Scenario: Sistema confinado
- **WHEN** o dono ativa um segredo num sistema com agente confinado
- **THEN** a ativação é aceita

#### Scenario: Sistema sem confinamento de rede
- **WHEN** o dono tenta ativar um segredo num sistema cujo agente não é confinado por porta
- **THEN** o portal recusa e informa que o sistema não isola o agente do gateway

### Requirement: O dono não vê o valor
O portal SHALL mostrar ao dono do sistema, para cada segredo autorizado, o nome, a descrição, o destino, o limite de chamadas, o estado, o alias e o nome da variável de ambiente, e SHALL NOT mostrar o valor nem o cabeçalho com o valor.

#### Scenario: Lista de APIs externas do sistema
- **WHEN** o dono abre as APIs externas do sistema
- **THEN** vê cada segredo autorizado com nome, destino, limite e estado, sem nenhum trecho do valor

### Requirement: Revogação e mudança de limite em até 5 segundos
O portal SHALL permitir que um admin revogue a autorização de um sistema ou altere seu limite de chamadas. Com o portal ao alcance do gateway, a revogação SHALL fazer as novas chamadas daquele sistema por aquele segredo serem recusadas em até 5 segundos, e o novo limite SHALL valer no mesmo prazo, sem ação do dono e sem recriar o sistema.

#### Scenario: Revogação
- **WHEN** um admin revoga a autorização do segredo "OpenAI" para o sistema X
- **THEN** uma chamada do sistema X por aquele alias, 5 segundos depois, é recusada, e o segredo deixa de aparecer como disponível no sistema

#### Scenario: Redução do limite
- **WHEN** um admin reduz o limite de 60 para 10 chamadas por minuto
- **THEN** o gateway passa a aplicar o limite de 10 em até 5 segundos, sem que o dono precise reativar

#### Scenario: Revogação da última API
- **WHEN** um admin revoga a única autorização ativa do sistema X
- **THEN** o container da app não é recriado, e as chamadas pelo alias são recusadas

### Requirement: Aviso ao dono sobre mudanças feitas pelo admin
O portal SHALL avisar o dono do sistema, na tela do sistema, quando um admin revogar uma autorização, reduzir seu limite ou excluir um segredo que o sistema usava, e SHALL permitir ao dono dispensar o aviso.

#### Scenario: Aviso de revogação
- **WHEN** um admin revoga um segredo que estava ativo no sistema X
- **THEN** o dono do sistema X vê um aviso com o nome do segredo, o alias e o que mudou, e pode dispensá-lo

### Requirement: Ativação por chave pelo dono do sistema
O portal SHALL permitir que o dono do sistema, ou um admin, ligue e desligue por uma chave um segredo autorizado, sem informar alias. Ao ligar, a app do sistema SHALL passar a receber a variável `EXTERNAL_API_<ALIAS>` com o endereço local do gateway para aquele segredo, e nunca o valor do segredo. O alias SHALL ser preservado ao desligar.

#### Scenario: Dono liga a API
- **WHEN** o dono do sistema X liga o segredo "OpenAI", autorizado com o alias `openai`
- **THEN** a app passa a receber `EXTERNAL_API_OPENAI` com um endereço local e o segredo consta como ativo no sistema

#### Scenario: Dono desativa
- **WHEN** o dono desliga um segredo ativo
- **THEN** as chamadas por aquele alias passam a ser recusadas e a variável deixa de ser entregue à app

#### Scenario: Ligar de novo
- **WHEN** o dono desliga e volta a ligar o segredo
- **THEN** a app recebe a mesma variável de antes

#### Scenario: Quem não gerencia o sistema não ativa
- **WHEN** um usuário com acesso ao sistema só por grupo tenta ligar um segredo
- **THEN** o portal recusa com mensagem de permissão insuficiente
