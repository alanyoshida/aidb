# Spec Delta

## ADDED Requirements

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
