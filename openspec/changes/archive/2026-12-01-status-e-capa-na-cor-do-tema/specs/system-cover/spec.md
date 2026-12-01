# Spec Delta

## MODIFIED Requirements

### Requirement: Capa padrão sem imagem
Enquanto o sistema não tem imagem de capa, o card na lista SHALL exibir uma capa padrão em gradiente suave derivado da cor de destaque do tema ativo, com o nome do sistema centralizado no texto do tema, sem contraste forte com a página e legível em todos os temas do portal. Com imagem, o card SHALL exibir a imagem e o nome do sistema abaixo dela.

#### Scenario: Sistema sem capa
- **WHEN** a lista de sistemas é aberta e um sistema não tem imagem de capa
- **THEN** o card mostra um gradiente suave na cor de destaque do tema com o nome do sistema ao centro

#### Scenario: Troca de tema
- **WHEN** o usuário troca a cor de destaque ou o modo do tema
- **THEN** a capa padrão passa a usar a nova cor, sem texto ilegível em nenhuma combinação de tema

#### Scenario: Sistema com capa
- **WHEN** a lista de sistemas é aberta e um sistema tem imagem de capa
- **THEN** o card mostra a imagem preenchendo a área da capa e o nome do sistema abaixo dela

#### Scenario: Nome longo
- **WHEN** o nome do sistema é maior que a largura da capa padrão
- **THEN** o nome quebra em até duas linhas e termina em reticências, sem sair do card
