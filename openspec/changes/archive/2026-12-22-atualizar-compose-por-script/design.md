# Design

## Context

- O compose de produção (`deploy/docker-compose.production.yml`, projeto `aidb-prod`) tem três
  serviços: `postgres`, `traefik` e `portal`. O `portal` é construído do checkout
  (`build: deploy/portal.Dockerfile`), não tem `image:` e tem healthcheck em `/api/health`.
- O endpoint `/api/health` responde `{"status":"ok","version":"<versão>"}`.
- O portal usa por padrão as imagens de sistema `appaiforge/base:<versão>` e
  `appaiforge/claude-code:<versão>` (`portal/appaiforge/config.py`). O GHCR publica as mesmas como
  `ghcr.io/alanyoshida/appaiforge/{base,claude-code}:<versão>` em cada release.
- As tags de release são `v<versão>` (por exemplo `v1.17.1`).
- O passo a passo manual está em `docs/operacao.md`, seção 5. O teste de script que já existe
  (`test_chart_package.py`) roda o script com `subprocess`.

## Goals / Non-Goals

**Goals:**
- uma atualização do compose de produção com um comando, na ordem segura;
- parar no primeiro erro e dizer como voltar;
- testar o script sem Docker, na CI.

**Non-Goals:**
- rollback automático;
- trocar o `build:` do compose por imagem do GHCR;
- primeira instalação (o script supõe um banco que já existe).

## Decisions

### D1. Script inteiro dentro de `main`, chamado na última linha

O passo 3 faz checkout de outra versão, o que troca o próprio arquivo do script. O bash lê o script
aos poucos enquanto executa, e um arquivo trocado no meio pode rodar linhas da versão nova misturadas
com a antiga. Com todo o código em funções e só `main "$@"` na última linha, o bash lê o arquivo
inteiro antes de executar qualquer passo.

Alternativa: copiar o script para um arquivo temporário e reexecutar de lá. Funciona, mas é mais
código e deixa sobra em `/tmp` quando falha.

### D2. Versão atual lida do portal no ar, por `docker compose exec`

O script lê a versão atual chamando `/api/health` com o Python do container do portal
(`docker compose exec -T portal python -c ...`). Isso não depende do Traefik, da porta pública nem de
TLS. A conferência final usa o mesmo caminho, repetindo até um tempo limite (padrão 180 s) até a
versão bater.

Se o portal não estiver rodando, a versão atual fica desconhecida. Nesse caso o script segue com um
aviso e não confere downgrade. Comparar com a tag do checkout atual seria enganoso, porque o checkout
pode estar à frente do que roda.

A comparação de versões usa `sort -V`. A versão pedida precisa ser `X.Y.Z`, e a tag `vX.Y.Z` precisa
existir depois de `git fetch --tags`.

### D3. Backup com `pg_dump -Fc` pelo container do Postgres

O script roda `docker compose exec -T postgres pg_dump -U appaiforge -d appaiforge -Fc` e grava em
`<pasta>/aidb-<versão atual>-<AAAAMMDD-HHMMSS>.dump`. A pasta padrão é `deploy/backups/`, que entra no
`.gitignore`, e pode ser trocada com `--backup-dir`. Se o Postgres não estiver de pé, o script sobe só
ele (`up -d --wait postgres`). Depois confere que o arquivo não está vazio e começa com `PGDMP`. Um
backup inválido para tudo antes do checkout.

Alternativa: copiar o volume do Postgres. Exige parar o banco e depende do driver do volume.

### D4. Imagens dos sistemas: GHCR por padrão, `--build-imagens` constrói

Por padrão o script roda `docker pull ghcr.io/alanyoshida/appaiforge/<img>:<versão>` e depois
`docker tag` para `appaiforge/<img>:<versão>`. É o mesmo binário que a CI publicou, e é mais rápido.
O registro pode ser trocado com `--registro` (padrão `ghcr.io/alanyoshida/appaiforge`), para forks.
Com `--build-imagens`, o script roda os dois `docker build` de `base-image/` que a documentação já
mostra.

### D5. Ordem e parada

O script roda com `set -euo pipefail`. Um `trap` em `ERR` mostra o passo que falhou. Depois do
checkout, o trap também mostra a ref de onde partiu. Depois do início das migrações, mostra ainda o
arquivo de backup e os comandos para voltar: `git checkout <ref anterior>`, `pg_restore --clean` do
backup e `up -d --build`.

A ordem é: pré-requisitos, versão atual, backup, checkout, imagens dos sistemas,
`compose build portal`, `compose run --rm --no-deps -w /app/portal portal alembic upgrade head`,
`compose up -d`, conferência.

As migrações rodam com o portal antigo ainda no ar, como na documentação de hoje: o portal só é
recriado no `up -d`.

### D6. Pré-requisitos conferidos antes de mudar qualquer coisa

O script confere, nesta ordem:
- `docker compose` e `git` disponíveis;
- o arquivo de ambiente existe (padrão `deploy/production.env`, `--env-file`);
- o compose existe (padrão `deploy/docker-compose.production.yml`, `--compose`);
- o `git status --porcelain --untracked-files=no` está vazio;
- a versão tem formato válido;
- a tag existe;
- a versão pedida não é mais antiga que a atual.

O `production.env` está no `.gitignore` e não conta como alteração. O script roda a partir da raiz do
repositório, descoberta pelo caminho do próprio script, então funciona chamado de qualquer pasta.

### D7. `--dry-run`

No ensaio, os comandos que mudam algo (`pg_dump`, `checkout`, `pull`, `tag`, `build`, `run`, `up`)
são impressos com o prefixo `+` em vez de executados. As leituras rodam normalmente: `git status`,
`git fetch --tags`, `git rev-parse` e a versão atual. Assim o ensaio já mostra as recusas.

### D8. Teste com `docker` e `git` falsos

`portal/tests/unit/test_upgrade_compose.py` cria num diretório temporário dois executáveis falsos,
`docker` e `git`. Eles registram cada chamada num arquivo e respondem conforme variáveis de ambiente:
versão atual, tag existente, árvore suja, migração que falha. O teste põe esse diretório na frente do
`PATH` e confere:
- a ordem das chamadas;
- as recusas: downgrade, árvore suja, versão inválida e ambiente ausente;
- que nada roda depois de uma migração que falha;
- o modo `--build-imagens`;
- que o `--dry-run` não chama nenhum comando que muda algo.

O script recebe a raiz do repositório e os caminhos por opção, então o teste não toca no checkout real.

## Risks / Trade-offs

- [O checkout fica na tag (detached HEAD)] → é o esperado para uma instalação. O script avisa no fim
  qual tag está no checkout.
- [Portal fora do ar impede checar downgrade] → aviso explícito. O operador pode conferir a versão
  antes.
- [Migração incompatível com o portal antigo durante a janela entre `run` e `up`] → é o mesmo
  comportamento do procedimento manual de hoje. As notas de release avisam quando uma migração exige
  parar o portal antes.
- [Backup grande em disco local] → o caminho é mostrado no fim. Guardar fora do host continua sendo
  responsabilidade do operador, e a documentação diz isso.
- [O nome do registro GHCR fica fixo no script] → a opção `--registro` cobre forks.

## Migration Plan

Nada a migrar: o script é novo e opcional. O procedimento manual continua documentado como
referência. Para voltar de uma atualização com falha, o script mostra os passos (D5).
