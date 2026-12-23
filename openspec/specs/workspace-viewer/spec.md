# workspace-viewer Specification

## Purpose

Permite que o administrador navegue pelos arquivos que o agente gerou no workspace e leia seu conteúdo com destaque de sintaxe, sem sair do portal e sem risco de alterar o que foi gerado.

## Requirements

### Requirement: Árvore de arquivos do projeto gerado
Ao abrir a seção Código, o portal SHALL listar em uma árvore, à esquerda, os arquivos da pasta onde o agente gera o projeto do sistema, refletindo o estado atual do workspace — não um checkpoint específico — e SHALL omitir artefatos técnicos (ambiente virtual, cache de bytecode, caches de execução da app) que não fazem parte do código gerado.

#### Scenario: Árvore reflete os arquivos gerados
- **WHEN** o agente já gerou a app do sistema
- **THEN** a árvore mostra os arquivos e diretórios da pasta do projeto, em estrutura hierárquica

#### Scenario: Diretórios técnicos ficam de fora
- **WHEN** a pasta do projeto contém ambiente virtual ou cache de bytecode
- **THEN** esses diretórios não aparecem na árvore

#### Scenario: Planejamento do OpenSpec na árvore
- **WHEN** o agente já criou changes ou specs do OpenSpec no workspace do sistema (por exemplo, `proposal.md`, `design.md` e `tasks.md` de uma change)
- **THEN** a árvore mostra também uma pasta `openspec` só com as changes e as specs, que o editor abre e lê como os demais arquivos

#### Scenario: OpenSpec recém-iniciado não conta como arquivo
- **WHEN** o workspace só tem o que o `openspec init` cria (configuração e pastas vazias)
- **THEN** a pasta `openspec` não aparece na árvore

#### Scenario: Projeto ainda não gerado
- **WHEN** o agente ainda não gerou nenhum arquivo para o sistema
- **THEN** a seção Código informa que não há arquivos ainda, em vez de mostrar uma árvore vazia sem explicação

### Requirement: Leitura de arquivo com destaque de sintaxe
Ao selecionar um arquivo na árvore, o portal SHALL exibir seu conteúdo no painel à direita com destaque de sintaxe apropriado à linguagem do arquivo, inferida pela extensão.

#### Scenario: Arquivo Python destacado
- **WHEN** o admin seleciona um arquivo `.py` na árvore
- **THEN** o conteúdo aparece no painel à direita com destaque de sintaxe Python

#### Scenario: Troca de arquivo atualiza o painel
- **WHEN** o admin seleciona um arquivo diferente do atualmente aberto
- **THEN** o painel à direita passa a mostrar o conteúdo e o destaque de sintaxe do novo arquivo selecionado

#### Scenario: Extensão desconhecida não quebra a visualização
- **WHEN** o admin seleciona um arquivo cuja extensão não tem linguagem mapeada
- **THEN** o conteúdo é exibido sem destaque de sintaxe, sem erro

#### Scenario: Arquivo binário ou ilegível como texto
- **WHEN** o admin seleciona um arquivo que não pode ser decodificado como texto
- **THEN** o portal exibe um aviso de que a pré-visualização não está disponível para esse arquivo, em vez de exibir conteúdo corrompido ou falhar

### Requirement: Conteúdo somente leitura
O painel de conteúdo SHALL impedir qualquer edição do texto exibido, e nenhuma ação da seção Código SHALL gravar no workspace do sistema.

#### Scenario: Tentativa de digitar no painel é ignorada
- **WHEN** o admin clica no painel de conteúdo e tenta digitar
- **THEN** o conteúdo exibido permanece inalterado

#### Scenario: Nenhuma escrita no workspace
- **WHEN** o admin navega e abre arquivos na seção Código
- **THEN** nenhum arquivo do workspace do sistema é criado, alterado ou removido como efeito dessa navegação

### Requirement: Atualização após execução do agente
Enquanto a seção Código estiver aberta, o portal SHALL atualizar a árvore de arquivos quando uma execução do agente for concluída, sem exigir que o admin saia e volte à seção.

#### Scenario: Novo arquivo aparece após a geração
- **WHEN** o agente conclui uma execução que cria um arquivo novo, com a seção Código aberta
- **THEN** o arquivo novo passa a aparecer na árvore sem o admin precisar recarregar a página

### Requirement: Seção Código nos ajustes técnicos
A página do sistema SHALL ter, nos ajustes técnicos, uma seção "Código", visível somente para admins, em sistemas com agente e só implantação.

#### Scenario: Código visível para o admin
- **WHEN** um admin abre os ajustes técnicos de um sistema
- **THEN** a seção Código aparece na lista

#### Scenario: Código ausente para o dono
- **WHEN** o dono que não é admin abre a página do sistema
- **THEN** a tela não mostra a seção Código nem os arquivos do projeto

### Requirement: Leitura conferida pelo arquivo aberto
Ao ler um arquivo do workspace, o portal MUST conferir que o arquivo de fato aberto fica dentro do projeto, e MUST recusar o que não for arquivo regular. A conferência MUST valer mesmo que um componente do caminho seja trocado por um link simbólico depois de resolvido.

#### Scenario: Link para fora do projeto
- **WHEN** o caminho pedido é um link simbólico para um arquivo fora do projeto
- **THEN** a leitura é recusada
