# system-management Specification

## Purpose

Cobrim o cadastro e o acompanhamento de sistemas no portal: quem pode criá-los, o que define um sistema (slug, dono, provedor LLM) e como cada usuário enxerga os sistemas existentes.

## Requirements

### Requirement: Criação de sistema por editor
O portal SHALL permitir que usuários do tipo `editor` cadastrem sistemas com nome e slug único, tornando o criador o dono do sistema.

#### Scenario: Editor cadastra sistema com slug único
- **WHEN** um editor cadastra um sistema informando nome e slug ainda não utilizado
- **THEN** o sistema é criado no estado inicial de provisionamento e o criador consta como dono

#### Scenario: Slug duplicado é rejeitado
- **WHEN** um editor cadastra sistema com slug já existente
- **THEN** o portal recusa o cadastro e informa o conflito

### Requirement: Visibilidade de sistemas conforme permissão
O portal SHALL listar para cada usuário somente os sistemas dos quais ele é dono ou admin, e, para os demais, apenas os vinculados a grupos dos quais é membro.

#### Scenario: Dono vê seus sistemas
- **WHEN** um editor abre a lista de sistemas
- **THEN** aparecem os sistemas que criou e os de grupos aos quais pertence

#### Scenario: app_user vê apenas sistemas de seus grupos
- **WHEN** um `app_user` abre a lista de sistemas
- **THEN** aparecem somente os sistemas vinculados a grupos seus

### Requirement: Estado do sistema visível
O portal SHALL exibir para usuários com acesso o estado atual de cada sistema (por exemplo: provisionando, ativo, erro), incluindo o motivo quando em erro.

#### Scenario: Sistema em provisionamento
- **WHEN** o container de um sistema recém-criado ainda está sendo preparado
- **THEN** o sistema aparece como "provisionando" até ficar ativo

#### Scenario: Sistema com falha
- **WHEN** o provisionamento ou a execução de um sistema falha
- **THEN** o sistema aparece como "erro" com mensagem do motivo visível ao dono e a admins

### Requirement: Renomeação de sistema pelo dono
O portal SHALL permitir que o dono (ou um admin) altere o nome de exibição de um sistema existente, mantendo o slug imutável.

#### Scenario: Dono renomeia o sistema
- **WHEN** o dono altera o nome de um sistema existente
- **THEN** o novo nome passa a ser exibido em todo o portal e o slug (URL `/apps/<slug>`) permanece o mesmo

### Requirement: Transferência de posse ao excluir usuário
O portal SHALL transferir a posse dos sistemas de um usuário excluído para o administrador que executa a exclusão, de modo que todo sistema permaneça com um dono válido.

#### Scenario: Sistemas do usuário excluído são transferidos
- **WHEN** um admin exclui um usuário que possui sistemas
- **THEN** esses sistemas passam a ter o admin executor como dono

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

### Requirement: Ícones nos botões do card
Cada botão de ação do card SHALL mostrar um ícone junto ao texto: o de abrir em nova aba em "Abrir app" e o de edição em "Editar".

#### Scenario: Botões com ícone
- **WHEN** a lista de sistemas é aberta
- **THEN** "Abrir app" aparece com o ícone de abrir em nova aba e "Editar" com o ícone de edição, ambos ao lado do texto

### Requirement: Indicador visual do estado do sistema
O portal SHALL exibir o estado do sistema, na lista de sistemas e no cabeçalho da tela do sistema, como um indicador com o texto do estado ao lado: um círculo verde com "ativo"; um ícone amarelo com "arquivado"; um círculo âmbar com "provisionando"; um círculo vermelho com "erro". O estado SHALL ser dado também pelo texto, nunca só pela cor, e o indicador SHALL ter contraste legível nos temas do portal.

#### Scenario: Sistema ativo
- **WHEN** um sistema está ativo
- **THEN** a lista e a tela do sistema mostram um círculo verde e o texto "ativo" ao lado

#### Scenario: Sistema arquivado
- **WHEN** um sistema está arquivado
- **THEN** a lista mostra um ícone amarelo e o texto "arquivado" ao lado

#### Scenario: Sistema em erro ou provisionando
- **WHEN** um sistema está em erro ou provisionando
- **THEN** o indicador mostra um círculo vermelho com "erro" ou um círculo âmbar com "provisionando", respectivamente

#### Scenario: Estado muda com a tela aberta
- **WHEN** o estado do sistema muda enquanto a tela do sistema está aberta
- **THEN** o indicador e o texto passam ao novo estado sem recarregar a página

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

### Requirement: Exclusão definitiva apaga as conversas do sistema
A exclusão definitiva de um sistema MUST apagar do banco as sessões de chat, as execuções do agente, os eventos e a telemetria dessas execuções e os checkpoints do sistema. Decisões e pedidos do gate, auditoria de gestão e uso de tokens MUST permanecer, sem vínculo com a execução apagada. A confirmação na tela MUST dizer o que é apagado e o que fica.

#### Scenario: Sistema com conversas
- **WHEN** um admin exclui definitivamente um sistema que tem conversas e decisões do gate
- **THEN** as conversas e os checkpoints dele somem do banco, e as decisões do gate e o custo continuam consultáveis

#### Scenario: Outro sistema
- **WHEN** um sistema é excluído definitivamente
- **THEN** as conversas dos outros sistemas não são tocadas
