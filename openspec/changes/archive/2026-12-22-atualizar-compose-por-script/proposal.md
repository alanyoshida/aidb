# Proposal

## Why

Atualizar um portal instalado por compose (driver Docker) hoje é uma sequência manual de seis passos
espalhados pela seção "Atualizar o portal" de `docs/operacao.md`: backup do banco, checkout da tag
nova, imagens dos sistemas com a tag nova, build do portal, migrações e subida. A ordem importa e
nada nela é conferido. Migrar depois de subir quebra o portal novo. Esquecer as imagens dos sistemas
deixa um sistema recriado em erro. Subir sem backup deixa a migração sem volta. O `docker compose
pull` não ajuda, porque o serviço `portal` do compose de produção é construído do checkout. Um script
que faça a sequência na ordem certa, pare no primeiro erro e confira a versão no fim torna a
atualização um comando só.

## What Changes

- **Script `deploy/upgrade-compose.sh <versão>`.** Atualiza o portal do compose de produção para a
  versão pedida, nesta ordem:
  1. confere os pré-requisitos e recusa versão mais antiga que a que está no ar;
  2. faz o backup do banco do portal (`pg_dump`) e confere o arquivo;
  3. faz o checkout da tag `v<versão>`;
  4. prepara as imagens dos sistemas `appaiforge/base:<versão>` e `appaiforge/claude-code:<versão>`.
     Por padrão baixa as do GHCR e põe nelas o nome local. Com `--build-imagens`, constrói do
     checkout;
  5. constrói a imagem do portal;
  6. aplica as migrações;
  7. sobe o compose e espera o portal responder na saúde com a versão nova.

  O script para no primeiro erro, sem seguir para o próximo passo. Quando falha depois das migrações,
  ele mostra como voltar: o caminho do backup e a tag anterior. Opções para o arquivo de ambiente, o
  arquivo compose e a pasta dos backups; `--dry-run` mostra os comandos sem rodar.
- **Documentação.** A seção "Atualizar o portal" de `docs/operacao.md` passa a usar o script no caminho
  do compose, e os passos manuais ficam como referência do que ele faz e de como voltar.
- **Pasta de backups fora do Git.** A pasta padrão dos backups entra no `.gitignore`.

Fora do escopo:
- trocar o `build:` do portal no compose por uma imagem do GHCR (atualizar só com `pull`);
- atualizar instalações por Helm ou Argo CD, que já têm o caminho próprio;
- reverter automaticamente uma atualização que falhou (o script só mostra como voltar);
- os composes de desenvolvimento e de testes (`docker-compose.yml`, `docker-compose.e2e*.yml`).

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities

- `portal-installation`: ganha o requisito de um script que atualiza o portal do compose de produção
  na ordem segura (backup, checkout, imagens, build, migrações, subida, conferência da versão).

## Impact

- Novo `deploy/upgrade-compose.sh` (bash; usa `docker compose` e `git`. A checagem de saúde roda o
  Python do próprio container do portal, sem depender do roteamento do Traefik).
- Novo teste `portal/tests/unit/test_upgrade_compose.py`, que roda o script com `docker` e `git`
  falsos no `PATH` e confere a ordem dos comandos e as recusas.
- `docs/operacao.md` (seção 5) e `.gitignore`.
- Nenhuma mudança no portal, no chart, nas imagens ou no compose.
