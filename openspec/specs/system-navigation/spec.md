# system-navigation Specification

## Purpose
Define a navegação dentro de um sistema: uma barra lateral retrátil com as seções do sistema, para que se chegue a qualquer seção de qualquer largura de tela sem abas fora de vista.

## Requirements

### Requirement: Navegação por barra lateral
A tela de um sistema SHALL exibir à esquerda uma barra lateral com uma entrada por seção a que o usuário tem acesso, cada uma com ícone e nome, e SHALL destacar a seção aberta. Para um sistema com agente as seções são Chat, Editor, Conexões, Domínios, Checkpoints, Repositório, Configurações e Auditoria; para um sistema só implantação, as que ele já oferece. Usuários sem permissão de gerenciar o sistema SHALL continuar sem acesso às seções, como hoje.

#### Scenario: Abrir uma seção
- **WHEN** o dono clica em "Conexões" na barra lateral
- **THEN** o conteúdo de Conexões é exibido e a entrada "Conexões" aparece destacada

#### Scenario: Sistema só implantação
- **WHEN** o dono abre um sistema só implantação
- **THEN** a barra lateral mostra apenas as seções desse tipo de sistema

#### Scenario: Usuário sem permissão de gerenciar
- **WHEN** um usuário com acesso ao sistema só por grupo abre a tela do sistema
- **THEN** a barra lateral e as seções de gestão não são exibidas, como antes

### Requirement: Recolher e expandir pelo hambúrguer
A barra superior da tela do sistema SHALL ter um botão hambúrguer que recolhe e expande a barra lateral. Recolhida em tela larga, a barra lateral SHALL mostrar só os ícones, com o nome da seção numa dica ao passar o mouse ou focar, e o conteúdo SHALL ocupar o espaço liberado. O botão e as entradas SHALL ser operáveis pelo teclado e ter nomes acessíveis.

#### Scenario: Recolher a barra
- **WHEN** o usuário clica no hambúrguer com a barra expandida
- **THEN** a barra mostra só os ícones e o conteúdo se alarga

#### Scenario: Expandir a barra
- **WHEN** o usuário clica no hambúrguer com a barra recolhida
- **THEN** a barra volta a mostrar ícone e nome de cada seção

#### Scenario: Dica no modo recolhido
- **WHEN** a barra está recolhida e o usuário passa o mouse ou foca um ícone
- **THEN** o nome da seção é exibido

#### Scenario: Uso pelo teclado
- **WHEN** o usuário foca o hambúrguer e aciona com Enter ou Espaço
- **THEN** a barra recolhe ou expande, como pelo clique

### Requirement: Estado lembrado e seção na URL
O portal SHALL lembrar, para o navegador do usuário, se a barra lateral estava recolhida ou expandida, e SHALL refletir a seção aberta na URL, de modo que recarregar a página, inclusive pela troca de tema, reabra a mesma seção.

#### Scenario: Estado recolhido lembrado
- **WHEN** o usuário recolhe a barra e abre outro sistema, ou recarrega a página
- **THEN** a barra continua recolhida

#### Scenario: Recarregar mantém a seção
- **WHEN** o usuário está em "Auditoria" e recarrega a página
- **THEN** a seção "Auditoria" é aberta de novo

#### Scenario: Seção inexistente na URL
- **WHEN** a URL pede uma seção que não existe ou à qual o usuário não tem acesso
- **THEN** o portal abre a seção inicial (Chat, ou a primeira do sistema só implantação)

### Requirement: Barra lateral em telas estreitas
Em telas estreitas, a barra lateral SHALL começar fechada e, aberta pelo hambúrguer, SHALL aparecer sobre o conteúdo e fechar ao escolher uma seção ou ao tocar fora dela, sem deixar seção inalcançável.

#### Scenario: Abrir no celular
- **WHEN** o usuário numa tela estreita toca no hambúrguer
- **THEN** a barra lateral abre sobre o conteúdo com todas as seções

#### Scenario: Escolher uma seção no celular
- **WHEN** o usuário numa tela estreita toca numa seção da barra aberta
- **THEN** a barra fecha e a seção escolhida é exibida

### Requirement: Cabeçalho do sistema
A tela do sistema SHALL apresentar, acima do conteúdo da seção, as migalhas de navegação, o nome, o endereço e o estado do sistema e as ações principais numa faixa só, e o conteúdo das seções SHALL ter largura máxima e espaçamento consistentes entre as seções.

#### Scenario: Cabeçalho em todas as seções
- **WHEN** o usuário troca de seção pela barra lateral
- **THEN** o cabeçalho do sistema permanece e só o conteúdo da seção muda
