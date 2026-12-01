# Spec Delta

## ADDED Requirements

### Requirement: Ações no card da lista de sistemas
O portal SHALL exibir, em cada card da lista de sistemas, o botão "Abrir app", que abre a app do sistema em nova aba, e, para o dono e admins, o botão "Editar", que leva à tela do sistema. "Abrir app" SHALL ficar indisponível, com a explicação visível, enquanto o sistema não estiver ativo. Acionar um botão SHALL executar só a ação dele, sem abrir também a tela do sistema pelo clique no card.

#### Scenario: Abrir a app pelo card
- **WHEN** o usuário clica em "Abrir app" no card de um sistema ativo
- **THEN** a app do sistema abre em nova aba e a lista continua aberta

#### Scenario: Editar pelo card
- **WHEN** o dono clica em "Editar" no card de um sistema
- **THEN** o portal abre a tela do sistema, onde nome, provedor, rede e capa podem ser alterados

#### Scenario: Sistema que ainda não está ativo
- **WHEN** o sistema está provisionando, em erro ou arquivado
- **THEN** o botão "Abrir app" aparece indisponível e informa que só funciona com o sistema ativo

#### Scenario: Usuário que só tem acesso por grupo
- **WHEN** um usuário que não é dono nem admin vê o card de um sistema do seu grupo
- **THEN** o card mostra "Abrir app" e não mostra "Editar"

#### Scenario: Clique no card continua abrindo o sistema
- **WHEN** o usuário clica numa área do card fora dos botões
- **THEN** o portal abre a tela do sistema, como antes

### Requirement: Ícones nos botões do card
Cada botão de ação do card SHALL mostrar um ícone junto ao texto: o de abrir em nova aba em "Abrir app" e o de edição em "Editar".

#### Scenario: Botões com ícone
- **WHEN** a lista de sistemas é aberta
- **THEN** "Abrir app" aparece com o ícone de abrir em nova aba e "Editar" com o ícone de edição, ambos ao lado do texto
