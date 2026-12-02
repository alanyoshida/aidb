# external-secret-access Specification

## Purpose
Define quem pode usar cada segredo do catálogo: a autorização por sistema dada pelo admin, com limite de chamadas, a ativação pelo dono do sistema com alias próprio, a revogação imediata e os avisos ao dono.

## Requirements

### Requirement: Autorização de segredo por sistema
O portal SHALL permitir que um admin autorize um segredo do catálogo para um sistema, definindo um limite de chamadas por minuto, e SHALL manter no máximo uma autorização por par segredo e sistema. Um sistema SHALL NOT usar um segredo sem autorização.

#### Scenario: Admin autoriza um segredo para um sistema
- **WHEN** um admin autoriza o segredo "OpenAI" para o sistema X com limite de 60 chamadas por minuto
- **THEN** o segredo passa a aparecer como disponível para o sistema X, ainda inativo

#### Scenario: Mesmo segredo em dois sistemas
- **WHEN** um admin autoriza o mesmo segredo para os sistemas X e Y
- **THEN** cada sistema tem a própria autorização, com limite e estado independentes

#### Scenario: Autorização duplicada é recusada
- **WHEN** um admin tenta autorizar para o sistema X um segredo já autorizado para X
- **THEN** o portal recusa informando que a autorização já existe

#### Scenario: Limite inválido é recusado
- **WHEN** um admin informa um limite menor que 1 ou acima do máximo permitido pelo portal
- **THEN** o portal recusa e informa a faixa aceita

### Requirement: Ativação pelo dono do sistema
O portal SHALL permitir que o dono do sistema, ou um admin, ative um segredo autorizado informando um alias, e o desative depois. O alias SHALL ser único entre as APIs externas ativas do sistema, mesmo depois de normalizado para nome de variável de ambiente. Ao ativar, a app do sistema SHALL passar a receber a variável `EXTERNAL_API_<ALIAS>` com o endereço local do gateway para aquele segredo, e nunca o valor do segredo.

#### Scenario: Dono ativa com alias
- **WHEN** o dono do sistema X ativa o segredo "OpenAI" com o alias `openai`
- **THEN** a app passa a receber `EXTERNAL_API_OPENAI` com um endereço local e o segredo consta como ativo no sistema

#### Scenario: Alias em conflito é recusado
- **WHEN** o dono tenta ativar um segundo segredo com um alias que gera a mesma variável de ambiente de outro já ativo
- **THEN** o portal recusa e informa o conflito

#### Scenario: Dono desativa
- **WHEN** o dono desativa um segredo ativo
- **THEN** as chamadas por aquele alias passam a ser recusadas e a variável deixa de ser entregue à app

#### Scenario: Quem não gerencia o sistema não ativa
- **WHEN** um usuário com acesso ao sistema só por grupo tenta ativar um segredo
- **THEN** o portal recusa com mensagem de permissão insuficiente

### Requirement: Ativação restrita a sistemas que isolam o agente
O portal SHALL permitir a ativação somente em sistemas cujo agente roda confinado por porta ou em sistemas só implantação, que não têm agente, e SHALL recusar a ativação nos demais informando o motivo, de modo que o gateway nunca fique ao alcance direto do agente.

#### Scenario: Sistema confinado
- **WHEN** o dono ativa um segredo num sistema com agente confinado
- **THEN** a ativação é aceita

#### Scenario: Sistema sem confinamento de rede
- **WHEN** o dono tenta ativar um segredo num sistema cujo agente não é confinado por porta
- **THEN** o portal recusa e informa que o sistema não isola o agente do gateway

### Requirement: O dono não vê o valor
O portal SHALL mostrar ao dono do sistema, para cada segredo autorizado, o nome, a descrição, o destino, o limite de chamadas, o estado e, quando ativo, o alias e o nome da variável de ambiente, e SHALL NOT mostrar o valor nem o cabeçalho com o valor.

#### Scenario: Lista de APIs externas do sistema
- **WHEN** o dono abre as APIs externas do sistema
- **THEN** vê cada segredo autorizado com nome, destino, limite e estado, sem nenhum trecho do valor

### Requirement: Revogação e mudança de limite com efeito imediato
O portal SHALL permitir que um admin revogue a autorização de um sistema ou altere seu limite de chamadas. A revogação SHALL fazer as chamadas daquele sistema por aquele segredo serem recusadas imediatamente, e o novo limite SHALL valer imediatamente, sem ação do dono.

#### Scenario: Revogação
- **WHEN** um admin revoga a autorização do segredo "OpenAI" para o sistema X
- **THEN** a próxima chamada do sistema X por aquele alias é recusada e o segredo deixa de aparecer como disponível no sistema

#### Scenario: Redução do limite
- **WHEN** um admin reduz o limite de 60 para 10 chamadas por minuto
- **THEN** o gateway passa a aplicar o limite de 10 sem que o dono precise reativar

### Requirement: Aviso ao dono sobre mudanças feitas pelo admin
O portal SHALL avisar o dono do sistema, na tela do sistema, quando um admin revogar uma autorização, reduzir seu limite ou excluir um segredo que o sistema usava, e SHALL permitir ao dono dispensar o aviso.

#### Scenario: Aviso de revogação
- **WHEN** um admin revoga um segredo que estava ativo no sistema X
- **THEN** o dono do sistema X vê um aviso com o nome do segredo, o alias e o que mudou, e pode dispensá-lo
