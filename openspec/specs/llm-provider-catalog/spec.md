# llm-provider-catalog Specification

## Purpose

Define o catálogo de provedores de LLM do portal: cadastro pelo admin de provedores que falam o padrão OpenAI (com o OpenRouter como preset), descoberta dos modelos na própria rota do provedor e provisão do provedor escolhido ao agente de cada sistema.

## Requirements

### Requirement: Cadastro de provedor de LLM pelo admin
O portal SHALL permitir que o admin cadastre provedores de LLM OpenAI-compatible informando id, rótulo e base_url, e SHALL disponibilizar o OpenRouter como provedor preset, sem exigir alteração de código.

#### Scenario: Admin cadastra provedor OpenAI-compatible
- **WHEN** o admin cadastra um provedor com id, rótulo e base_url
- **THEN** o provedor passa a aparecer no catálogo e pode ser escolhido pelos sistemas

#### Scenario: OpenRouter disponível como preset
- **WHEN** um admin ou um editor abre a escolha de provedor de um sistema
- **THEN** o OpenRouter aparece entre as opções

### Requirement: Descoberta de modelos na rota do provedor
O portal SHALL obter a lista de modelos de um provedor a partir da rota de modelos do próprio provedor, usando a chave cadastrada, e SHALL usá-la na escolha de modelo do sistema.

#### Scenario: Admin busca os modelos de um provedor
- **WHEN** o admin aciona a busca de modelos de um provedor cadastrado
- **THEN** a lista de modelos do provedor é obtida e guardada para seleção

### Requirement: Edição e remoção de provedor
O portal SHALL permitir que o admin edite rótulo, base_url e modelos de um provedor e remova provedores cadastrados, e SHALL NOT permitir a remoção dos provedores preset.

#### Scenario: Admin remove um provedor custom
- **WHEN** o admin remove um provedor cadastrado que não é preset
- **THEN** o provedor deixa de aparecer no catálogo

#### Scenario: Preset não é removível
- **WHEN** o admin tenta remover um provedor preset
- **THEN** o portal recusa a remoção

### Requirement: Provisão do provedor ao agente do sistema
O portal SHALL provisionar ao agente do sistema o provedor escolhido, informando a configuração do provedor — para OpenAI-compatible, o endpoint compatível com a base_url e os modelos — e a credencial correspondente, com o nome da variável de onde o agente a lê.

#### Scenario: Sistema usa provedor OpenAI-compatible
- **WHEN** um sistema é provisionado com um provedor OpenAI-compatible
- **THEN** o agente do sistema recebe a configuração com a base_url e a credencial do provedor, e chama o provedor com ela

### Requirement: Gestão do catálogo restrita ao admin
O portal SHALL restringir o cadastro, a edição, a remoção e a busca de modelos dos provedores do catálogo a administradores.

#### Scenario: Não-admin tenta gerenciar o catálogo
- **WHEN** um editor ou um app_user tenta cadastrar, editar ou remover um provedor
- **THEN** o portal recusa a operação por permissão insuficiente

### Requirement: Modelos do provedor em lista pesquisável
O portal SHALL exibir os modelos de cada provedor de LLM, na administração dos provedores, como uma lista de um modelo por linha dentro de uma área de altura fixa com rolagem, com o total de modelos no título e uma caixa de busca que filtra a lista pelas palavras digitadas, todas ao mesmo tempo e sem diferenciar maiúsculas, mostrando quantos modelos correspondem do total. A área da lista SHALL ser alcançável e rolável pelo teclado.

#### Scenario: Provedor com centenas de modelos
- **WHEN** o admin abre a página Provedores de LLM e um provedor tem 400 modelos
- **THEN** o card mostra o título com o total, a busca e uma lista de altura fixa com barra de rolagem, e a página não se alonga

#### Scenario: Buscar um modelo
- **WHEN** o admin digita "gpt sol" na busca de um provedor
- **THEN** a lista mostra só os modelos que contêm as duas palavras e o contador mostra quantos são do total

#### Scenario: Busca sem resultado
- **WHEN** nenhum modelo contém o texto digitado
- **THEN** a lista informa que nada foi encontrado e o contador mostra zero

#### Scenario: Provedor sem modelos
- **WHEN** um provedor não tem modelos cadastrados
- **THEN** a lista informa que não há modelos e aponta a ação "Buscar modelos"
