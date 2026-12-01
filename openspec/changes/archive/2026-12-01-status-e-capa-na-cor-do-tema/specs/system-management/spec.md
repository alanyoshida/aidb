# Spec Delta

## ADDED Requirements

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
