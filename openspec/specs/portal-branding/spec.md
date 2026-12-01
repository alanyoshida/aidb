# portal-branding Specification

## Purpose
Define a marca do portal: o logo e o nome exibidos na barra superior e na tela de login, configuráveis por um admin, para que cada instalação mostre a própria identidade em vez do texto fixo "AIDB".

## Requirements

### Requirement: Marca configurável por admin
O portal SHALL permitir que somente admins definam o nome da marca (de 1 a 40 caracteres, padrão "AIDB") e enviem ou removam o logo. O logo SHALL ser PNG, JPEG ou WebP, com até 1 MB, verificado pelo conteúdo do arquivo e não pelo nome nem pelo tipo declarado. Um novo envio substitui o logo anterior, e cada alteração SHALL ser registrada na auditoria, sem o conteúdo da imagem.

#### Scenario: Admin envia um logo válido
- **WHEN** um admin envia um PNG de 200 KB como logo
- **THEN** o logo passa a ser o da marca e o envio é registrado na auditoria

#### Scenario: Admin troca o nome da marca
- **WHEN** um admin salva o nome "Minha Empresa"
- **THEN** o portal passa a usar esse nome onde exibe a marca

#### Scenario: Nome vazio ou longo demais é recusado
- **WHEN** um admin salva o nome em branco ou com mais de 40 caracteres
- **THEN** o portal recusa a alteração, informa o limite e mantém o nome anterior

#### Scenario: Logo inválido é recusado
- **WHEN** um admin envia um arquivo SVG, maior que 1 MB, ou de outro tipo renomeado para `.png`
- **THEN** o portal recusa o envio, informa os formatos e o limite aceitos e mantém o logo anterior

#### Scenario: Admin remove o logo
- **WHEN** um admin remove o logo
- **THEN** o portal volta a exibir o nome da marca em texto

#### Scenario: Quem não é admin não altera a marca
- **WHEN** um usuário que não é admin tenta alterar o nome ou o logo
- **THEN** o portal recusa a operação e a marca permanece como estava

### Requirement: Marca exibida na barra superior e no login
O portal SHALL exibir o logo, quando há um, no lugar do texto da marca na barra superior das páginas autenticadas e na tela de login, e SHALL exibir o nome da marca em texto quando não há logo. O logo SHALL ter o nome da marca como texto alternativo e levar à página inicial ao ser clicado na barra superior. Sem nenhuma configuração, o portal SHALL exibir "AIDB" como hoje.

#### Scenario: Instalação sem marca configurada
- **WHEN** nenhum admin configurou nome nem logo
- **THEN** a barra superior e o login mostram o texto "AIDB"

#### Scenario: Marca com logo
- **WHEN** há um logo configurado
- **THEN** a barra superior e o login mostram a imagem no lugar do texto, com o nome da marca como texto alternativo

#### Scenario: Marca só com nome
- **WHEN** há um nome configurado e nenhum logo
- **THEN** a barra superior e o login mostram o nome configurado em texto

#### Scenario: Clique no logo
- **WHEN** o usuário clica na marca na barra superior
- **THEN** o portal abre a lista de sistemas

### Requirement: Logo acessível antes do login
O portal SHALL entregar a imagem do logo sem exigir sessão, porque a tela de login a exibe, e SHALL responder como não encontrada quando não há logo. A resposta SHALL declarar o tipo detectado da imagem e impedir que o navegador o reinterprete.

#### Scenario: Pedido sem sessão
- **WHEN** um pedido sem sessão pede a imagem do logo e há um logo configurado
- **THEN** o portal entrega a imagem com o tipo de conteúdo correto

#### Scenario: Sem logo configurado
- **WHEN** alguém pede a imagem do logo e não há logo
- **THEN** o portal responde que não encontrou
