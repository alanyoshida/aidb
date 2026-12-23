# Spec Delta

## ADDED Requirements

### Requirement: Provedor de LLM escolhido pelo admin
O portal SHALL permitir que um admin escolha, no cadastro do sistema ou depois, o provedor e o modelo de LLM — dentre os provedores do catálogo — a ser usado pelo seu agente. Um sistema criado sem essa escolha, inclusive todo sistema criado por um editor, SHALL usar o provedor e o modelo padrão do portal, com provedor padrão GLM.

#### Scenario: Cadastro sem escolha de provedor
- **WHEN** um sistema é criado sem provedor informado
- **THEN** o sistema usa o provedor padrão GLM e o modelo padrão associado

#### Scenario: Editor cria sem ver o provedor
- **WHEN** um editor abre a criação de sistema
- **THEN** o formulário não mostra o provedor de LLM e o sistema criado usa o padrão

#### Scenario: Admin altera provedor do sistema
- **WHEN** um admin altera o provedor/modelo de um sistema existente
- **THEN** as próximas conversas com o agente usam a nova configuração

#### Scenario: Escolha pedida pelo editor é recusada
- **WHEN** um pedido para criar um sistema com provedor escolhido, ou para mudar o provedor, chega em nome de quem não é admin
- **THEN** o portal recusa com mensagem de permissão insuficiente

#### Scenario: Provedor do catálogo disponível na escolha
- **WHEN** um admin cria um sistema ou edita o provedor de um sistema existente
- **THEN** as opções de provedor e modelo vêm do catálogo de provedores

## MODIFIED Requirements

### Requirement: Ações no card da lista de sistemas
O portal SHALL exibir, em cada card da lista de sistemas, o botão "Abrir app", que abre a app do sistema em nova aba, e, para o dono e admins, o botão "Editar", que leva à tela do sistema. "Abrir app" SHALL ficar indisponível, com a explicação visível, enquanto o sistema não estiver ativo. Acionar um botão SHALL executar só a ação dele, sem abrir também a tela do sistema pelo clique no card.

#### Scenario: Abrir a app pelo card
- **WHEN** o usuário clica em "Abrir app" no card de um sistema ativo
- **THEN** a app do sistema abre em nova aba e a lista continua aberta

#### Scenario: Editar pelo card
- **WHEN** o dono clica em "Editar" no card de um sistema
- **THEN** o portal abre a tela do sistema, onde conversa com o agente e altera nome e capa

#### Scenario: Sistema que ainda não está ativo
- **WHEN** o sistema está provisionando, em erro ou arquivado
- **THEN** o botão "Abrir app" aparece indisponível e informa que só funciona com o sistema ativo

#### Scenario: Usuário que só tem acesso por grupo
- **WHEN** um usuário que não é dono nem admin vê o card de um sistema do seu grupo
- **THEN** o card mostra "Abrir app" e não mostra "Editar"

#### Scenario: Clique no card continua abrindo o sistema
- **WHEN** o usuário clica numa área do card fora dos botões
- **THEN** o portal abre a tela do sistema, como antes

## REMOVED Requirements

### Requirement: Provedor de LLM configurável por sistema
**Reason**: A escolha do provedor passa do dono para o admin.
**Migration**: Os sistemas existentes mantêm o provedor e o modelo atuais. Ver "Provedor de LLM escolhido pelo admin".
