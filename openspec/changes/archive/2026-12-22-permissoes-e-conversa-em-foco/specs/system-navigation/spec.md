# Spec Delta

## ADDED Requirements

### Requirement: Conversa em foco na tela da app
Para o dono e para admins, a tela de uma app com agente SHALL mostrar a conversa como conteúdo principal e, ao lado, o painel "Sua app" com os bancos e APIs externas autorizados, a publicação e as versões. A tela SHALL NOT ter barra lateral. Quem não gerencia a app SHALL continuar a ver só o cabeçalho e "Abrir app".

#### Scenario: Editor abre a própria app
- **WHEN** o dono abre a tela da app em uma tela larga
- **THEN** vê a conversa e o painel com bancos, publicação e versões, sem trocar de seção

#### Scenario: App só implantação
- **WHEN** o dono abre uma app só implantação
- **THEN** o conteúdo principal são as versões do repositório e o histórico de implantações, e o painel mostra os bancos e APIs externas

#### Scenario: Usuário sem permissão de gerenciar
- **WHEN** um usuário com acesso à app só por grupo abre a tela dela
- **THEN** a conversa, o painel e os ajustes técnicos não são exibidos

### Requirement: Nome e capa pelo cabeçalho
O cabeçalho da app SHALL oferecer ao dono e a admins um botão ao lado do nome que abre a edição do nome e da capa.

#### Scenario: Mudar o nome
- **WHEN** o dono aciona o botão ao lado do nome, muda o nome e salva
- **THEN** o cabeçalho passa a mostrar o novo nome sem recarregar a página

### Requirement: Lista de conversas em gaveta
A lista de conversas da app SHALL abrir pelo botão "Conversas" em qualquer largura de tela, sobre o conteúdo, e SHALL fechar ao escolher uma conversa, ao tocar fora dela ou com Esc. O título da conversa aberta SHALL ficar sempre visível.

#### Scenario: Trocar de conversa
- **WHEN** o usuário aciona "Conversas" e escolhe outra conversa
- **THEN** a gaveta fecha e a conversa escolhida é exibida com seu título

### Requirement: Painel Sua app em telas estreitas
Em telas estreitas, o painel "Sua app" SHALL começar fechado e abrir sobre a conversa pelo botão "Sua app", que SHALL ser operável pelo teclado e ter nome acessível. Nenhuma ação do painel SHALL ficar inalcançável.

#### Scenario: Abrir o painel no celular
- **WHEN** o dono, numa tela estreita, aciona "Sua app"
- **THEN** o painel abre sobre a conversa com bancos, publicação e versões, e pode ser fechado

### Requirement: Ajustes técnicos para o admin
Para admins, e só para eles, a tela da app SHALL ter o botão "Ajustes técnicos", que abre a lista: Git e branches, Modelo de LLM, Rede e domínios, Código, Auditoria, e Arquivar e excluir. Escolher uma entrada SHALL exibir a seção no lugar da conversa, com uma ação para voltar a ela. Numa app só implantação, a lista SHALL trazer só as entradas que se aplicam.

#### Scenario: Admin abre uma seção técnica
- **WHEN** o admin aciona "Ajustes técnicos" e escolhe "Git e branches"
- **THEN** a configuração de Git ocupa o lugar da conversa, e "Voltar à conversa" a traz de volta

#### Scenario: Dono sem o botão
- **WHEN** o dono que não é admin abre a app
- **THEN** o botão "Ajustes técnicos" não existe na tela

#### Scenario: App só implantação
- **WHEN** o admin abre os ajustes técnicos de uma app só implantação
- **THEN** a lista não mostra "Modelo de LLM" e a entrada de Git inclui a implantação automática e o webhook

### Requirement: Seção na URL
O portal SHALL refletir na URL a seção técnica aberta e a conversa ativa, de modo que recarregar a página, inclusive pela troca de tema, reabra o mesmo lugar.

#### Scenario: Recarregar mantém a seção
- **WHEN** o admin está em "Auditoria", nos ajustes técnicos, e recarrega a página
- **THEN** a seção "Auditoria" é aberta de novo

#### Scenario: Seção inexistente na URL
- **WHEN** a URL pede uma seção que não existe ou à qual o usuário não tem acesso
- **THEN** o portal abre a conversa, ou as versões numa app só implantação

#### Scenario: Link antigo para o Repositório
- **WHEN** o dono que não é admin abre um link salvo da antiga aba Repositório
- **THEN** o portal abre a conversa, sem erro

## MODIFIED Requirements

### Requirement: Cabeçalho do sistema
A tela do sistema SHALL apresentar, acima do conteúdo, as migalhas de navegação, o nome, o endereço e o estado do sistema e as ações principais numa faixa só. O provedor e o modelo de LLM SHALL aparecer no cabeçalho só para admins.

#### Scenario: Cabeçalho em todas as seções
- **WHEN** o admin troca de seção pelos ajustes técnicos
- **THEN** o cabeçalho do sistema permanece e só o conteúdo muda

#### Scenario: Cabeçalho do dono
- **WHEN** o dono que não é admin abre a app
- **THEN** o cabeçalho mostra nome, endereço, estado e "Abrir app", sem provedor nem modelo

## REMOVED Requirements

### Requirement: Estado lembrado e seção na URL
**Reason**: Sem barra lateral na tela da app, não há estado recolhido a lembrar.
**Migration**: A seção continua em `?tab=` na URL. Ver "Seção na URL".

### Requirement: Navegação por barra lateral
**Reason**: A tela da app deixa de ter barra lateral: a conversa e o painel "Sua app" ficam sempre à vista.
**Migration**: Bancos, publicação e versões ficam no painel "Sua app". As seções técnicas ficam em "Ajustes técnicos", só para admins.

### Requirement: Recolher e expandir pelo hambúrguer
**Reason**: A tela da app deixa de ter barra lateral: a conversa e o painel "Sua app" ficam sempre à vista.
**Migration**: O hambúrguer continua na Administração e em Banco de dados, conforme `portal-navigation`.

### Requirement: Barra lateral em telas estreitas
**Reason**: A tela da app deixa de ter barra lateral: a conversa e o painel "Sua app" ficam sempre à vista.
**Migration**: Em telas estreitas, o painel "Sua app" abre por um botão.
