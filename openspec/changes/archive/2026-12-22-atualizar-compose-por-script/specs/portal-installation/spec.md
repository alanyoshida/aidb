## ADDED Requirements

### Requirement: Script de atualização do compose de produção

O projeto SHALL fornecer um script que atualiza para uma versão pedida um portal instalado pelo compose de produção. A ordem SHALL ser: backup do banco do portal, checkout da tag da versão, imagens dos sistemas, imagem do portal, migrações, subida do compose e conferência da versão no endpoint de saúde. O script SHALL parar no primeiro passo que falhar, sem rodar os seguintes, e SHALL ter um modo de ensaio que não muda nada.

#### Scenario: Atualização completa

- **GIVEN** um portal do compose de produção no ar na versão 1.17.0
- **WHEN** o operador roda o script pedindo a versão 1.17.1
- **THEN** há um backup do banco feito antes da migração, as migrações rodam antes de o portal novo subir, e o script termina com sucesso só depois de o endpoint de saúde informar a versão `1.17.1`

#### Scenario: Migração falha

- **WHEN** as migrações falham durante a atualização
- **THEN** o script para sem subir o portal novo, sai com erro e mostra o caminho do backup e a versão de onde partiu

#### Scenario: Ensaio sem mudanças

- **WHEN** o operador roda o script no modo de ensaio
- **THEN** o script mostra os comandos de cada passo, na ordem, sem alterar banco, checkout, imagens ou containers

### Requirement: Atualização recusada antes de qualquer mudança

O script de atualização SHALL recusar, antes de qualquer mudança, uma versão mais antiga que a do portal no ar, uma versão sem tag de release, e um checkout com alterações não commitadas em arquivos versionados.

#### Scenario: Versão mais antiga é recusada

- **GIVEN** um portal no ar na versão 1.17.1
- **WHEN** o operador roda o script pedindo a versão 1.17.0
- **THEN** o script recusa, sem fazer backup, checkout ou qualquer outra mudança

#### Scenario: Checkout com alterações locais é recusado

- **GIVEN** um checkout com alterações não commitadas em arquivos versionados
- **WHEN** o operador roda o script
- **THEN** o script recusa antes de qualquer mudança e diz quais arquivos estão alterados

### Requirement: Imagens dos sistemas na atualização do compose

Na atualização pelo script, as imagens dos sistemas `appaiforge/base:<versão>` e `appaiforge/claude-code:<versão>` SHALL existir no host antes de o portal novo subir. Por padrão elas SHALL vir do GHCR, da mesma release, com o nome local que o portal usa. O operador SHALL poder pedir que sejam construídas do checkout.

#### Scenario: Imagens do GHCR por padrão

- **WHEN** o operador atualiza para a versão 1.17.1 sem pedir construção
- **THEN** as imagens `appaiforge/base:1.17.1` e `appaiforge/claude-code:1.17.1` existem no host com o conteúdo das imagens da release 1.17.1 publicadas no GHCR

#### Scenario: Imagens dos sistemas construídas do checkout

- **WHEN** o operador roda o script pedindo que as imagens dos sistemas sejam construídas
- **THEN** as imagens `appaiforge/base:<versão>` e `appaiforge/claude-code:<versão>` são construídas do checkout da versão, sem baixar nada do GHCR
