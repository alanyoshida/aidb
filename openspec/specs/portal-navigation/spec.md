# portal-navigation Specification

## Purpose
Define a navegação global do portal pela barra superior, em especial o menu de Administração que leva direto a cada página administrativa, por permissão do usuário.

## Requirements

### Requirement: Menu de Administração na barra superior
Para um admin, a barra superior SHALL exibir "Administração" como um botão dividido: o rótulo leva à página de Administração e a seta abre um menu suspenso com uma entrada para cada página da Administração (Usuários, Grupos, Provedores de LLM, Segredos externos, Auditoria de gestão, Guidelines e Marca) e uma entrada "Bancos de dados". O menu SHALL ser operável pelo teclado e as entradas SHALL ter nomes acessíveis.

#### Scenario: Abrir o menu
- **WHEN** um admin aciona a seta ao lado de "Administração"
- **THEN** o menu lista Usuários, Grupos, Provedores de LLM, Segredos externos, Auditoria de gestão, Guidelines, Marca e Bancos de dados

#### Scenario: Ir direto a uma página da Administração
- **WHEN** o admin escolhe "Auditoria de gestão" no menu
- **THEN** o portal abre a Administração já na página Auditoria de gestão

#### Scenario: Ir a Segredos externos pelo menu
- **WHEN** o admin escolhe "Segredos externos" no menu
- **THEN** o portal abre a Administração já na página Segredos externos

#### Scenario: Ir a Bancos de dados pelo menu
- **WHEN** o admin escolhe "Bancos de dados" no menu
- **THEN** o portal abre a página de Bancos de dados

#### Scenario: Rótulo leva à Administração
- **WHEN** o admin clica no rótulo "Administração"
- **THEN** o portal abre a Administração na página Usuários

#### Scenario: Uso pelo teclado
- **WHEN** o admin foca a seta do menu, aciona com Enter e escolhe uma entrada com as setas e Enter
- **THEN** o portal abre a página escolhida

### Requirement: Entradas conforme a permissão
O portal SHALL exibir o menu de Administração somente a admins. Um usuário com a capacidade de DB Manager que não é admin SHALL ver na barra o botão "Bancos de dados", sem o menu e sem acesso à Administração. Um usuário sem nenhuma das duas permissões SHALL ver nenhum dos dois.

#### Scenario: DB Manager sem ser admin
- **WHEN** um DB Manager que não é admin abre o portal
- **THEN** a barra mostra o botão "Bancos de dados" e não mostra "Administração"

#### Scenario: Usuário comum
- **WHEN** um usuário sem permissão de admin nem de DB Manager abre o portal
- **THEN** a barra não mostra "Administração" nem "Bancos de dados"

### Requirement: Administração abre na página pedida
A página de Administração SHALL abrir na página indicada em `?tab=` no endereço, SHALL refletir no endereço a página aberta ao trocar de aba, de modo que recarregar mantenha a página, e SHALL abrir Usuários quando o endereço indicar uma página desconhecida.

#### Scenario: Endereço com a página
- **WHEN** o admin abre `/admin?tab=brand`
- **THEN** a Administração abre na página Marca

#### Scenario: Trocar de aba atualiza o endereço
- **WHEN** o admin troca para a aba Grupos
- **THEN** o endereço passa a indicar a página Grupos e recarregar mantém a aba

#### Scenario: Página desconhecida
- **WHEN** o admin abre `/admin?tab=naoexiste`
- **THEN** a Administração abre na página Usuários

### Requirement: Administração em barra lateral
A página de Administração SHALL exibir suas páginas (Usuários, Grupos, Provedores de LLM, Segredos externos, Auditoria de gestão, Guidelines e Marca) numa barra lateral à esquerda, com ícone e nome, destacando a página aberta, no lugar de abas horizontais.

#### Scenario: Páginas na barra lateral
- **WHEN** um admin abre a Administração
- **THEN** a barra lateral lista Usuários, Grupos, Provedores de LLM, Segredos externos, Auditoria de gestão, Guidelines e Marca, com a página aberta destacada

#### Scenario: Trocar de página
- **WHEN** o admin clica em "Grupos" na barra lateral
- **THEN** o conteúdo de Grupos é exibido e a entrada "Grupos" fica destacada

### Requirement: Barra lateral da Administração retrátil
A barra superior da Administração SHALL ter um botão de hambúrguer que recolhe a barra lateral numa coluna só de ícones, com o nome numa dica ao passar o mouse ou focar, e a expande de volta. Em telas estreitas a barra SHALL começar fechada, abrir sobre o conteúdo e fechar ao escolher uma página. O estado recolhido SHALL ser lembrado no navegador e compartilhado com a barra lateral do sistema.

#### Scenario: Recolher pelo hambúrguer
- **WHEN** o admin aciona o hambúrguer com a barra expandida
- **THEN** a barra mostra só os ícones e o conteúdo se alarga; acionar de novo a expande

#### Scenario: Estado compartilhado com o sistema
- **WHEN** o admin recolhe a barra na Administração e depois abre a tela de um sistema
- **THEN** a barra lateral do sistema também aparece recolhida

#### Scenario: Tela estreita
- **WHEN** o admin abre a Administração numa tela estreita
- **THEN** a barra começa fechada, o hambúrguer a abre sobre o conteúdo e escolher uma página a fecha

### Requirement: Cabeçalho com subtítulo em cada página
Cada página da Administração e cada seção da tela do sistema SHALL começar com um cabeçalho composto por ícone, título (o nome da página, o mesmo da barra lateral) e um subtítulo curto que explica para que serve a página, de modo que o usuário saiba onde está sem depender do item destacado na barra lateral.

#### Scenario: Página Grupos
- **WHEN** um admin abre a página Grupos da Administração
- **THEN** a página começa com o ícone de grupos, o título "Grupos" e um subtítulo que diz que ali se agrupam usuários e se vinculam grupos a sistemas

#### Scenario: Todas as páginas da Administração
- **WHEN** o admin percorre Usuários, Grupos, Provedores de LLM, Auditoria de gestão, Guidelines e Marca
- **THEN** cada uma começa com seu cabeçalho com título e subtítulo, sem repetir o mesmo título logo abaixo

#### Scenario: Seção do sistema
- **WHEN** o dono abre a seção Domínios de um sistema
- **THEN** a seção começa com o ícone, o título "Domínios" e um subtítulo sobre os destinos externos liberados

#### Scenario: Troca de página
- **WHEN** o usuário troca de página pela barra lateral
- **THEN** o cabeçalho mostrado é o da página escolhida

### Requirement: Cabeçalho acessível e sem repetição
O título do cabeçalho SHALL ser marcado como cabeçalho para tecnologias assistivas e o subtítulo e o ícone SHALL ter contraste legível nos temas do portal. O cabeçalho SHALL substituir os títulos e as frases introdutórias que o conteúdo da página repetia.

#### Scenario: Cabeçalho para tecnologias assistivas
- **WHEN** um leitor de tela percorre a página Marca
- **THEN** o título "Marca" é anunciado como cabeçalho
