# Spec Delta

## ADDED Requirements

### Requirement: Menu da engrenagem na barra superior
Para um admin, a barra superior SHALL exibir um botão de engrenagem, com nome acessível, que abre um menu com dois grupos: Administração (Usuários, Grupos, Provedores de LLM, Segredos externos, Auditoria de gestão, Guidelines e Marca) e Banco de dados (Catálogo e Conexões degradadas). O botão SHALL substituir o botão "Administração" e o menu SHALL ser operável pelo teclado.

#### Scenario: Abrir o menu
- **WHEN** um admin aciona a engrenagem
- **THEN** o menu mostra os dois grupos com todas as suas páginas

#### Scenario: Ir direto a uma página da Administração
- **WHEN** o admin escolhe "Auditoria de gestão" no menu
- **THEN** o portal abre a página Auditoria de gestão

#### Scenario: Ir a Segredos externos pelo menu
- **WHEN** o admin escolhe "Segredos externos" no menu
- **THEN** o portal abre a página Segredos externos

#### Scenario: Ir a uma página de Banco de dados
- **WHEN** o admin escolhe "Conexões degradadas" no menu
- **THEN** o portal abre Banco de dados já nessa página

#### Scenario: Botão antigo removido
- **WHEN** um admin abre qualquer página do portal
- **THEN** a barra superior mostra a engrenagem e não mostra o botão "Administração"

#### Scenario: Uso pelo teclado
- **WHEN** o admin foca a engrenagem, aciona com Enter, escolhe uma entrada com as setas e aciona com Enter
- **THEN** o portal abre a página escolhida

### Requirement: Barra lateral com os grupos de administração
As páginas de Administração e de Banco de dados SHALL ter a mesma barra lateral à esquerda, que mostra sempre os títulos dos grupos a que o usuário tem acesso, com ícone e nome de cada página e a página aberta em destaque. Cada grupo SHALL poder ser recolhido, e abrir um grupo SHALL fechar o outro. O grupo da página atual SHALL começar aberto.

#### Scenario: Páginas na barra lateral
- **WHEN** um admin abre a página Usuários
- **THEN** a barra lateral mostra o grupo Administração aberto, com suas sete páginas, e o título do grupo Banco de dados recolhido

#### Scenario: Banco de dados com a mesma barra
- **WHEN** um admin abre o Catálogo
- **THEN** a barra lateral mostra o grupo Banco de dados aberto e o título do grupo Administração recolhido

#### Scenario: Abrir o outro grupo
- **WHEN** o admin aciona o título "Banco de dados" com o grupo Administração aberto
- **THEN** o grupo Banco de dados abre com Catálogo e Conexões degradadas, e o de Administração fecha, sem trocar de página

#### Scenario: Recolher o grupo aberto
- **WHEN** o admin aciona o título do grupo que está aberto
- **THEN** o grupo fecha e os dois títulos continuam visíveis

#### Scenario: Trocar de página
- **WHEN** o admin escolhe "Grupos" na barra lateral
- **THEN** o conteúdo de Grupos é exibido e a entrada "Grupos" fica destacada

#### Scenario: Uso pelo teclado
- **WHEN** o usuário foca o título de um grupo e aciona com Enter ou Espaço
- **THEN** o grupo abre ou fecha, e o estado é anunciado a tecnologias assistivas

### Requirement: Barra lateral de administração retrátil
A barra superior das páginas de Administração e de Banco de dados SHALL ter um botão de hambúrguer que recolhe a barra lateral numa coluna só de ícones, com o nome numa dica ao passar o mouse ou focar, e a expande de volta. Só com ícones, a barra SHALL mostrar as páginas de todos os grupos do usuário, separadas por grupo. Em telas estreitas, SHALL começar fechada, abrir sobre o conteúdo e fechar ao escolher uma página. O estado recolhido SHALL ser lembrado no navegador.

#### Scenario: Recolher pelo hambúrguer
- **WHEN** o admin aciona o hambúrguer com a barra expandida
- **THEN** a barra mostra os ícones das páginas dos dois grupos e o conteúdo se alarga; acionar de novo a expande

#### Scenario: Estado lembrado entre as páginas
- **WHEN** o admin recolhe a barra em Usuários e depois abre o Catálogo
- **THEN** a barra continua recolhida

#### Scenario: Tela estreita
- **WHEN** o admin abre a Administração numa tela estreita
- **THEN** a barra começa fechada, o hambúrguer a abre sobre o conteúdo e escolher uma página a fecha

## MODIFIED Requirements

### Requirement: Entradas conforme a permissão
O portal SHALL exibir na engrenagem e na barra lateral somente os grupos a que o usuário tem acesso. Um usuário com a capacidade de DB Manager que não é admin SHALL ver só o grupo Banco de dados, sem acesso à Administração. Um usuário sem nenhuma das duas permissões SHALL NOT ver a engrenagem.

#### Scenario: DB Manager sem ser admin
- **WHEN** um DB Manager que não é admin aciona a engrenagem
- **THEN** o menu mostra só o grupo Banco de dados

#### Scenario: Usuário comum
- **WHEN** um usuário sem permissão de admin nem de DB Manager abre o portal
- **THEN** a barra superior não mostra a engrenagem

### Requirement: Administração abre na página pedida
As páginas de Administração e de Banco de dados SHALL abrir na página indicada em `?tab=` no endereço, SHALL refletir no endereço a página aberta ao trocar de página, de modo que recarregar mantenha a página, e SHALL abrir a primeira página do grupo quando o endereço indicar uma página desconhecida.

#### Scenario: Endereço com a página
- **WHEN** o admin abre `/admin?tab=brand`
- **THEN** a Administração abre na página Marca

#### Scenario: Trocar de aba atualiza o endereço
- **WHEN** o admin troca para a página Grupos
- **THEN** o endereço passa a indicar a página Grupos e recarregar mantém a página

#### Scenario: Página desconhecida
- **WHEN** o admin abre `/admin?tab=naoexiste`
- **THEN** a Administração abre na página Usuários

#### Scenario: Endereço salvo de Banco de dados
- **WHEN** um DB Manager abre `/databases`
- **THEN** o portal abre a página Catálogo

### Requirement: Cabeçalho com subtítulo em cada página
Cada página da Administração e de Banco de dados e cada seção dos ajustes técnicos de um sistema SHALL começar com um cabeçalho composto por ícone, título (o nome da página, o mesmo da navegação) e um subtítulo curto que explica para que serve a página, de modo que o usuário saiba onde está sem depender do item destacado na navegação.

#### Scenario: Página Grupos
- **WHEN** um admin abre a página Grupos da Administração
- **THEN** a página começa com o ícone de grupos, o título "Grupos" e um subtítulo que diz que ali se agrupam usuários e se vinculam grupos a sistemas

#### Scenario: Todas as páginas da Administração
- **WHEN** o admin percorre Usuários, Grupos, Provedores de LLM, Auditoria de gestão, Guidelines e Marca
- **THEN** cada uma começa com seu cabeçalho com título e subtítulo, sem repetir o mesmo título logo abaixo

#### Scenario: Seção do sistema
- **WHEN** o admin abre a seção Rede e domínios de um sistema
- **THEN** a seção começa com o ícone, o título "Rede e domínios" e um subtítulo sobre os destinos externos liberados

#### Scenario: Troca de página
- **WHEN** o usuário troca de página pela barra lateral
- **THEN** o cabeçalho mostrado é o da página escolhida

## REMOVED Requirements

### Requirement: Menu de Administração na barra superior
**Reason**: O botão dividido "Administração" dá lugar à engrenagem.
**Migration**: As mesmas páginas ficam no menu da engrenagem, e os endereços não mudam. Ver "Menu da engrenagem na barra superior".

### Requirement: Administração em barra lateral
**Reason**: A barra lateral passa a reunir Administração e Banco de dados em dois grupos.
**Migration**: As páginas são as mesmas, agrupadas. Ver "Barra lateral com os grupos de administração".

### Requirement: Barra lateral da Administração retrátil
**Reason**: O estado recolhido deixa de ser compartilhado com a tela da app, que não tem mais barra lateral.
**Migration**: O estado já salvo no navegador continua valendo na Administração e em Banco de dados. Ver "Barra lateral de administração retrátil".
