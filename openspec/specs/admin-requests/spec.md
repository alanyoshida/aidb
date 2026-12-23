# admin-requests Specification

## Purpose
Permite que o dono de uma app peça ao administrador o que só ele pode fazer, como ligar a app ao GitLab ou resolver um conflito, e que o administrador veja e atenda esses pedidos sem depender de e-mail.

## Requirements

### Requirement: Pedido do dono ao administrador
O portal SHALL permitir que o dono de uma app peça ao administrador a ligação da app ao repositório, quando ela não estiver configurada, e a solução de um conflito com o repositório. O portal SHALL manter no máximo um pedido aberto por app e motivo e SHALL mostrar ao dono a data do pedido no lugar do botão.

#### Scenario: Pedir a ligação ao GitLab
- **WHEN** o dono de uma app sem repositório configurado aciona "Pedir ao administrador"
- **THEN** o pedido fica registrado e a tela mostra "Pedido enviado ao administrador" com a data

#### Scenario: Pedido repetido
- **WHEN** já existe um pedido aberto da app pelo mesmo motivo
- **THEN** o portal mostra o pedido existente e não cria outro

#### Scenario: Pedido de quem não gerencia a app
- **WHEN** um usuário que não é dono nem admin tenta registrar um pedido para a app
- **THEN** o portal recusa com mensagem de permissão insuficiente

### Requirement: Pedidos visíveis ao administrador
O portal SHALL mostrar aos admins, na engrenagem da barra superior, a quantidade de pedidos abertos e, no menu dela, cada pedido com a app, o motivo, o autor e a data. Escolher um pedido SHALL abrir a configuração de Git daquela app. A quantidade SHALL ter nome acessível e SHALL NOT aparecer para quem não é admin.

#### Scenario: Contador na engrenagem
- **WHEN** há dois pedidos abertos e um admin abre o portal
- **THEN** a engrenagem mostra 2 e o menu lista os dois pedidos

#### Scenario: Abrir o pedido
- **WHEN** o admin escolhe o pedido da app "Financeiro"
- **THEN** o portal abre a seção de Git nos ajustes técnicos dessa app

#### Scenario: DB Manager que não é admin
- **WHEN** um DB Manager que não é admin abre o portal com pedidos abertos
- **THEN** a engrenagem não mostra contador nem pedidos

### Requirement: Encerramento do pedido
O portal SHALL encerrar um pedido sozinho quando o motivo deixar de existir e SHALL permitir que um admin o dispense. Um pedido encerrado SHALL sair do contador, e o dono SHALL poder pedir de novo se o motivo persistir.

#### Scenario: Ligação concluída
- **WHEN** um admin ativa o repositório de uma app com pedido de ligação aberto
- **THEN** o pedido é encerrado e o dono passa a ver o botão "Enviar para aprovação"

#### Scenario: Conflito resolvido
- **WHEN** a app com pedido de conflito aberto deixa de estar divergente
- **THEN** o pedido é encerrado

#### Scenario: Pedido dispensado
- **WHEN** um admin dispensa um pedido cujo motivo ainda existe
- **THEN** o pedido sai do contador e o dono volta a ver o botão de pedir

### Requirement: Pedidos auditados
O portal SHALL registrar na auditoria da app a criação, o encerramento e a dispensa de cada pedido, com autor quando houver e data.

#### Scenario: Trilha do pedido
- **WHEN** o dono faz um pedido e um admin o dispensa
- **THEN** a auditoria da app mostra as duas ações, cada uma com seu autor
