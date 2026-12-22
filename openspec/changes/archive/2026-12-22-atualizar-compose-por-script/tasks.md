# Tasks

## 1. Teste primeiro

- [x] 1.1 Criar `portal/tests/unit/test_upgrade_compose.py` com `docker` e `git` falsos num diretório temporário na frente do `PATH` (D8). Cada falso registra suas chamadas num arquivo e responde conforme variáveis de ambiente: versão atual do portal, tags existentes, árvore suja, migração que falha, Postgres fora do ar. O teste pula sem `bash`, salvo na CI. Cenários:
  - atualização completa, conferindo a ordem: backup, checkout `v<versão>`, `pull` e `tag` das duas imagens, `build portal`, `alembic upgrade head`, `up -d`, saúde;
  - o backup é gravado na pasta pedida, começa com `PGDMP` e um backup vazio interrompe antes do checkout;
  - recusas sem nenhuma chamada que mude algo: downgrade, árvore suja, versão fora do formato `X.Y.Z`, tag inexistente, arquivo de ambiente ausente;
  - migração que falha: nenhum `up` depois dela, saída diferente de zero, e a mensagem traz o backup e a ref anterior;
  - `--build-imagens` constrói as duas imagens de `base-image/` e não faz `pull`;
  - `--dry-run` não faz nenhuma chamada que mude algo e imprime os comandos na ordem;
  - portal fora do ar: segue com aviso e não confere downgrade;
  - a saúde que nunca chega na versão nova falha depois do tempo limite (com o tempo limite curto no teste).

  Verificar que os testes falham antes de o script existir.

## 2. Script

- [x] 2.1 Criar `deploy/upgrade-compose.sh` (executável):
  - código todo em funções e só `main "$@"` na última linha (D1);
  - `set -euo pipefail`;
  - opções `--env-file`, `--compose`, `--backup-dir`, `--registro`, `--build-imagens`, `--dry-run`, `--timeout` e `--help`;
  - raiz do repositório descoberta pelo caminho do script.
- [x] 2.2 Pré-requisitos e versão atual (D2, D6):
  - formato da versão, árvore limpa, `git fetch --tags` e a tag `v<versão>` existindo;
  - versão atual por `docker compose exec -T portal python -c …`, comparada com `sort -V`;
  - aviso quando o portal não está no ar.
- [x] 2.3 Backup (D3): sobe só o Postgres se preciso, roda `pg_dump -Fc` para `aidb-<atual>-<data>.dump` e confere o arquivo.
- [x] 2.4 Passos de mudança (D4, D5):
  - checkout da tag;
  - imagens dos sistemas (`pull` e `tag`, ou `build`);
  - `build portal`, migrações e `up -d`;
  - espera pela saúde com a versão nova até o tempo limite;
  - `trap` de erro com o passo, a ref anterior e o backup.
- [x] 2.5 `--dry-run` (D7). Rodar `uv run pytest portal/tests/unit/test_upgrade_compose.py` até passar, e `bash -n` e `shellcheck` (se instalado) no script.

## 3. Documentação e repositório

- [x] 3.1 Em `docs/operacao.md`, seção 5:
  - o caminho do compose passa a ser `deploy/upgrade-compose.sh <versão>`, com as opções principais;
  - os passos manuais ficam como referência;
  - incluir como voltar pelo backup e lembrar de guardar o backup fora do host.

  Citar o script também no comentário do topo de `deploy/docker-compose.production.yml`.
- [x] 3.2 Acrescentar `deploy/backups/` ao `.gitignore`. Verificar com `git check-ignore deploy/backups/x.dump`.

## 4. Verificação

- [x] 4.1 Rodar a suíte unitária (`uv run pytest portal/tests/unit`) e conferir que nada mais quebrou.
- [x] 4.2 Ensaio real com `--dry-run` contra um compose de produção local, se houver um no ar. Se não houver, registrar que a verificação ficou com os falsos.
  Feito: não havia compose de produção no ar neste host. A verificação usou os falsos (17 testes) e um ensaio com o git e o docker de verdade, sem mudar nada:
  - num worktree limpo temporário, o ensaio mostrou os passos na ordem e terminou com sucesso;
  - com `--build-imagens`, mostrou os dois `docker build`;
  - no checkout com alterações, recusou e listou os arquivos.

## Workflow follow-up

- arquivar a change, abrir o PR, fazer o merge e incluir o script nas notas da próxima release.
