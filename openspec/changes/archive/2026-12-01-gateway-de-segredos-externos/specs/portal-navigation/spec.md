# Spec Delta

## MODIFIED Requirements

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

### Requirement: Administração em barra lateral
A página de Administração SHALL exibir suas páginas (Usuários, Grupos, Provedores de LLM, Segredos externos, Auditoria de gestão, Guidelines e Marca) numa barra lateral à esquerda, com ícone e nome, destacando a página aberta, no lugar de abas horizontais.

#### Scenario: Páginas na barra lateral
- **WHEN** um admin abre a Administração
- **THEN** a barra lateral lista Usuários, Grupos, Provedores de LLM, Segredos externos, Auditoria de gestão, Guidelines e Marca, com a página aberta destacada

#### Scenario: Trocar de página
- **WHEN** o admin clica em "Grupos" na barra lateral
- **THEN** o conteúdo de Grupos é exibido e a entrada "Grupos" fica destacada
