# system-cover Specification

## Purpose
Define a capa de um sistema na lista do portal: a imagem que o dono pode cadastrar e a capa padrão exibida enquanto não há imagem, para que cada sistema seja reconhecível de relance.

## Requirements

### Requirement: Imagem de capa por sistema
O portal SHALL permitir que o dono do sistema, ou um admin, envie uma imagem de capa nos formatos PNG, JPEG ou WebP, com até 2 MB, e a remova depois. O formato SHALL ser verificado pelo conteúdo do arquivo, não pelo nome nem pelo tipo declarado no envio. Um novo envio substitui a capa anterior.

#### Scenario: Dono envia uma capa válida
- **WHEN** o dono envia uma imagem PNG de 500 KB na configuração do sistema
- **THEN** a imagem passa a ser a capa do sistema e a ação é registrada na auditoria, sem o conteúdo da imagem

#### Scenario: Novo envio substitui a capa
- **WHEN** o dono envia uma segunda imagem para um sistema que já tem capa
- **THEN** a nova imagem substitui a anterior e só ela é exibida

#### Scenario: Arquivo maior que o limite é recusado
- **WHEN** o dono envia uma imagem de 3 MB
- **THEN** o portal recusa o envio, informa o limite de 2 MB e mantém a capa anterior

#### Scenario: Arquivo que não é uma imagem aceita é recusado
- **WHEN** o dono envia um arquivo SVG, ou um arquivo de outro tipo renomeado para `.png`
- **THEN** o portal recusa o envio, informa os formatos aceitos e mantém a capa anterior

#### Scenario: Dono remove a capa
- **WHEN** o dono remove a capa do sistema
- **THEN** o sistema volta a exibir a capa padrão e a remoção é registrada na auditoria

#### Scenario: Quem não gerencia o sistema não altera a capa
- **WHEN** um usuário que não é dono nem admin tenta enviar ou remover a capa
- **THEN** o portal recusa a operação e a capa permanece como estava

### Requirement: Acesso à imagem de capa
O portal SHALL entregar a imagem de capa somente a usuários autenticados com acesso ao sistema, com o mesmo critério de visibilidade da lista de sistemas, e SHALL responder como não encontrada quando o sistema não tem capa.

#### Scenario: Usuário com acesso vê a capa
- **WHEN** um usuário que enxerga o sistema na lista pede a imagem de capa
- **THEN** o portal entrega a imagem com o tipo de conteúdo correto

#### Scenario: Usuário sem sessão não recebe a imagem
- **WHEN** um pedido sem sessão válida pede a imagem de capa
- **THEN** o portal recusa o pedido e não entrega a imagem

#### Scenario: Usuário sem acesso ao sistema não recebe a imagem
- **WHEN** um usuário que não enxerga o sistema pede a imagem de capa
- **THEN** o portal recusa o pedido e não entrega a imagem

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
