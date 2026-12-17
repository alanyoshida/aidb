## ADDED Requirements

### Requirement: Chart publicado como OCI a cada release

Cada release publicada SHALL enviar o chart do portal ao GHCR como artefato OCI, em
`ghcr.io/<owner>/appaiforge/charts/appaiforge-portal`, com a versão da release. O chart SHALL ser
enviado só depois das imagens da mesma release e só se a versão do chart for igual à da release.

#### Scenario: Chart da release no GHCR
- **WHEN** a release 1.17.0 é publicada e as imagens dela são enviadas
- **THEN** o chart `appaiforge-portal` na versão 1.17.0 fica disponível em
  `oci://ghcr.io/<owner>/appaiforge/charts/appaiforge-portal`

#### Scenario: Falha ao publicar as imagens
- **WHEN** a publicação de alguma imagem de uma release falha
- **THEN** o chart dessa release não é enviado ao GHCR

#### Scenario: Versão do chart diferente da release
- **WHEN** a versão no chart da tag difere da versão da tag
- **THEN** o chart não é enviado e a publicação falha explicando a diferença

### Requirement: Chart publicado usa as imagens da mesma release

No chart publicado, a imagem do portal e as imagens padrão dos sistemas (`base` e `claude-code`)
SHALL apontar para as imagens da mesma release no GHCR. Uma imagem definida pelo operador SHALL
prevalecer. O chart do repositório SHALL manter os nomes locais das imagens.

#### Scenario: Instalação a partir do GHCR
- **WHEN** o operador instala o chart do GHCR na versão 1.17.0 sem definir imagens
- **THEN** o portal sobe com `ghcr.io/<owner>/appaiforge/portal:1.17.0`, e os sistemas novos
  usam `ghcr.io/<owner>/appaiforge/base:1.17.0`, ou
  `ghcr.io/<owner>/appaiforge/claude-code:1.17.0` com o perfil de agente `claude-code`

#### Scenario: Atualização para uma versão nova
- **WHEN** o operador roda `helm upgrade` do chart do GHCR da versão 1.17.0 para a 1.18.0, com os
  mesmos valores
- **THEN** o portal e os sistemas provisionados depois da atualização passam a usar as imagens
  1.18.0

#### Scenario: Imagem definida pelo operador
- **WHEN** o operador instala o chart do GHCR definindo a imagem do portal e a imagem base dos
  sistemas com o próprio registro
- **THEN** o portal e os sistemas usam as imagens do operador

#### Scenario: Chart do repositório não muda
- **WHEN** o chart é renderizado a partir do repositório com os valores padrão
- **THEN** as imagens continuam com os nomes locais (`appaiforge/portal:<versão>` e o padrão do
  portal para os sistemas)
