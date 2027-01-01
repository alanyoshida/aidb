#!/usr/bin/env bash
# Atualiza um portal instalado pelo compose de produção (driver Docker) para uma versão nova
# (change atualizar-compose-por-script).
#
#   deploy/upgrade-compose.sh 1.20.3
#   deploy/upgrade-compose.sh 1.20.3 --dry-run        # só mostra os comandos
#
# Ordem: pré-requisitos, backup do banco, checkout da tag v<versão>, imagens dos sistemas,
# imagem do portal, migrações, subida e conferência da versão na saúde. Para no primeiro erro e
# mostra como voltar. Passo a passo e opções: docs/operacao.md, "Atualizar o portal".
#
# O código fica todo em funções e só `main` roda na última linha: o checkout troca este arquivo
# no meio da execução, e assim o bash já leu tudo antes de começar (D1).

usage() {
  cat <<'EOF'
Uso: deploy/upgrade-compose.sh <versão> [opções]

Atualiza o portal do compose de produção para <versão> (X.Y.Z, tag vX.Y.Z).

Opções:
  --env-file ARQ      arquivo de ambiente (padrão: deploy/production.env)
  --compose ARQ       arquivo compose (padrão: deploy/docker-compose.production.yml)
  --backup-dir DIR    pasta dos backups do banco (padrão: deploy/backups)
  --registro REG      registro das imagens dos sistemas (padrão: ghcr.io/alanyoshida/appaiforge)
  --build-imagens     constrói as imagens dos sistemas do checkout em vez de baixar do registro
  --timeout SEG       espera máxima pela saúde com a versão nova (padrão: 180)
  --dry-run           mostra os comandos que mudam algo, sem rodar
  --raiz DIR          raiz do repositório (padrão: a pasta acima deste script)
  -h, --help          mostra esta ajuda
EOF
}

say() { printf '==> %s\n' "$*"; }
warn() { printf 'aviso: %s\n' "$*" >&2; }

die() {
  printf 'erro: %s\n' "$*" >&2
  rollback_hint
  exit 1
}

on_error() {
  local status=$?
  trap - ERR
  printf 'erro: o passo "%s" falhou (saída %s).\n' "$STEP" "$status" >&2
  rollback_hint
  exit 1
}

# Depois do checkout, diz de onde partiu; depois do início das migrações, também como restaurar
# o banco (D5).
rollback_hint() {
  [[ "$CHECKED_OUT" == 1 ]] || return 0
  {
    printf '\nVersão de onde partiu: %s (checkout %s).\n' "${CURRENT:-desconhecida}" "$PREV_REF"
    [[ -n "$BACKUP_FILE" ]] && printf 'Backup do banco: %s\n' "$BACKUP_FILE"
    printf 'Para voltar:\n'
    printf '  git checkout %s\n' "$PREV_REF"
    if [[ "$MIGRATING" == 1 ]]; then
      printf '  %s exec -T postgres pg_restore -U appaiforge -d appaiforge --clean --if-exists < %s\n' \
        "${COMPOSE[*]}" "$BACKUP_FILE"
    fi
    printf '  %s up -d --build\n' "${COMPOSE[*]}"
    printf 'Gateway de saída para APIs externas, se a versão de onde partiu é anterior ao ADR 0039:\n'
    printf '  - antes do "up", confira que %s define APPAIFORGE_API_GATEWAY_SERVICE_TOKEN\n' "$ENV_FILE"
    printf '  - depois dele, remova os containers *-apigw desta instalação, se o portal novo chegou a subir\n'
    printf '  Passo a passo em docs/operacao.md da v%s, item "Voltar à versão anterior".\n' "$VERSION"
  } >&2
}

# Roda um comando que muda algo, ou só o mostra no ensaio (D7).
run() {
  if [[ "$DRY_RUN" == 1 ]]; then
    printf '+ %s\n' "$*"
  else
    "$@"
  fi
}

absolute() {
  case "$1" in
    /*) printf '%s' "$1" ;;
    *) printf '%s/%s' "$PWD" "$1" ;;
  esac
}

# Versão informada pelo portal no ar, lida de dentro do container (D2).
portal_version() {
  "${COMPOSE[@]}" exec -T portal python -c \
    "import json, urllib.request; print(json.load(urllib.request.urlopen('http://localhost:8080/api/health', timeout=5))['version'])" \
    2>/dev/null
}

# Verdadeiro se $1 é uma versão mais antiga que $2.
older_than() {
  [[ "$1" != "$2" ]] && [[ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | head -n1)" == "$1" ]]
}

parse_args() {
  while (($#)); do
    case "$1" in
      --env-file) ENV_FILE=$(absolute "${2:?--env-file pede um arquivo}"); shift 2 ;;
      --compose) COMPOSE_FILE=$(absolute "${2:?--compose pede um arquivo}"); shift 2 ;;
      --backup-dir) BACKUP_DIR=$(absolute "${2:?--backup-dir pede uma pasta}"); shift 2 ;;
      --registro) REGISTRY="${2:?--registro pede um registro}"; shift 2 ;;
      --build-imagens) BUILD_IMAGES=1; shift ;;
      --timeout) TIMEOUT="${2:?--timeout pede segundos}"; shift 2 ;;
      --dry-run) DRY_RUN=1; shift ;;
      --raiz) ROOT=$(absolute "${2:?--raiz pede uma pasta}"); shift 2 ;;
      -h|--help) usage; exit 0 ;;
      -*) usage >&2; die "opção desconhecida: $1" ;;
      *)
        [[ -z "$VERSION" ]] || die "versão informada duas vezes: $VERSION e $1"
        VERSION="${1#v}"; shift ;;
    esac
  done
  [[ -n "$VERSION" ]] || { usage >&2; die "informe a versão (X.Y.Z)"; }
  [[ "$TIMEOUT" =~ ^[0-9]+$ ]] || die "--timeout pede um número de segundos: $TIMEOUT"
}

# Pré-requisitos e versão atual, antes de qualquer mudança (D2, D6).
check_prerequisites() {
  STEP="pré-requisitos"
  command -v git >/dev/null || die "git não encontrado"
  command -v docker >/dev/null || die "docker não encontrado"
  docker compose version >/dev/null 2>&1 || die "docker compose não encontrado"
  [[ -f "$ENV_FILE" ]] || die "arquivo de ambiente não encontrado: $ENV_FILE (copie deploy/production.env.example)"
  [[ -f "$COMPOSE_FILE" ]] || die "arquivo compose não encontrado: $COMPOSE_FILE"

  local dirty
  dirty=$(git status --porcelain --untracked-files=no)
  [[ -z "$dirty" ]] || die "o checkout tem alterações não commitadas; commite ou descarte antes:"$'\n'"$dirty"

  [[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "versão fora do formato X.Y.Z: $VERSION"
  git fetch --tags --quiet || die "não foi possível buscar as tags do repositório"
  git rev-parse -q --verify "refs/tags/v$VERSION" >/dev/null || die "a tag v$VERSION não existe no repositório"

  PREV_REF=$(git describe --tags --exact-match 2>/dev/null || git rev-parse --short HEAD)
  CURRENT=$(portal_version || true)
  if [[ -z "$CURRENT" ]]; then
    warn "o portal não está no ar ou não respondeu na saúde; sem conferir se $VERSION é mais antiga que a atual"
  elif older_than "$VERSION" "$CURRENT"; then
    die "a versão $VERSION é mais antiga que a do portal no ar ($CURRENT); as migrações não voltam"
  fi
  say "portal no ar: ${CURRENT:-desconhecida}; checkout atual: $PREV_REF; versão pedida: $VERSION"
}

# Backup do banco do portal com pg_dump, conferido antes do checkout (D3).
backup_database() {
  STEP="backup do banco"
  if ! "${COMPOSE[@]}" exec -T postgres pg_isready -U appaiforge >/dev/null 2>&1; then
    say "Postgres fora do ar; subindo só ele para o backup"
    run "${COMPOSE[@]}" up -d --wait postgres
  fi
  local file
  file="$BACKUP_DIR/aidb-${CURRENT:-desconhecida}-$(date +%Y%m%d-%H%M%S).dump"
  say "backup do banco em $file"
  if [[ "$DRY_RUN" == 1 ]]; then
    printf '+ %s exec -T postgres pg_dump -U appaiforge -d appaiforge -Fc > %s\n' "${COMPOSE[*]}" "$file"
    return 0
  fi
  mkdir -p "$BACKUP_DIR"
  "${COMPOSE[@]}" exec -T postgres pg_dump -U appaiforge -d appaiforge -Fc > "$file"
  if [[ ! -s "$file" || "$(head -c 5 "$file")" != "PGDMP" ]]; then
    rm -f "$file"
    die "o backup do banco saiu vazio ou inválido; nada foi alterado"
  fi
  BACKUP_FILE="$file"
}

checkout_version() {
  STEP="checkout da tag v$VERSION"
  say "checkout da tag v$VERSION"
  run git checkout --quiet "v$VERSION"
  CHECKED_OUT=1
}

# Imagens dos sistemas com a tag da versão: do registro por padrão, ou do checkout (D4).
system_images() {
  STEP="imagens dos sistemas"
  if [[ "$BUILD_IMAGES" == 1 ]]; then
    say "construindo as imagens dos sistemas do checkout"
    run docker build -t "appaiforge/base:$VERSION" -f base-image/Dockerfile base-image
    run docker build -t "appaiforge/claude-code:$VERSION" -f base-image/Dockerfile.claude-code base-image
    return 0
  fi
  say "baixando as imagens dos sistemas de $REGISTRY"
  local image
  for image in base claude-code; do
    run docker pull "$REGISTRY/$image:$VERSION"
    run docker tag "$REGISTRY/$image:$VERSION" "appaiforge/$image:$VERSION"
  done
}

build_portal() {
  STEP="build do portal"
  say "construindo a imagem do portal"
  run "${COMPOSE[@]}" build portal docker-filter
}

migrate() {
  STEP="migrações"
  say "aplicando as migrações"
  MIGRATING=1
  run "${COMPOSE[@]}" run --rm --no-deps -w /app/portal portal alembic upgrade head
}

start() {
  STEP="subida do compose"
  say "subindo o compose"
  run "${COMPOSE[@]}" up -d
}

wait_health() {
  STEP="conferência da saúde"
  if [[ "$DRY_RUN" == 1 ]]; then
    printf '+ (espera a saúde do portal informar a versão %s, até %ss)\n' "$VERSION" "$TIMEOUT"
    return 0
  fi
  say "esperando a saúde do portal informar a versão $VERSION (até ${TIMEOUT}s)"
  local deadline=$((SECONDS + TIMEOUT)) got=""
  while :; do
    got=$(portal_version || true)
    [[ "$got" == "$VERSION" ]] && return 0
    ((SECONDS >= deadline)) && break
    sleep "$INTERVAL"
  done
  die "o portal não respondeu na saúde com a versão $VERSION em ${TIMEOUT}s (última resposta: ${got:-nenhuma})"
}

main() {
  set -Eeuo pipefail
  VERSION="" ENV_FILE="" COMPOSE_FILE="" BACKUP_DIR="" ROOT=""
  REGISTRY="ghcr.io/alanyoshida/appaiforge" BUILD_IMAGES=0 DRY_RUN=0
  TIMEOUT=180 INTERVAL="${UPGRADE_HEALTH_INTERVAL:-5}"
  STEP="início" CURRENT="" PREV_REF="" BACKUP_FILE="" CHECKED_OUT=0 MIGRATING=0
  COMPOSE=()

  parse_args "$@"
  ROOT="${ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
  ENV_FILE="${ENV_FILE:-$ROOT/deploy/production.env}"
  COMPOSE_FILE="${COMPOSE_FILE:-$ROOT/deploy/docker-compose.production.yml}"
  BACKUP_DIR="${BACKUP_DIR:-$ROOT/deploy/backups}"
  COMPOSE=(docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE")
  cd "$ROOT"
  trap on_error ERR

  check_prerequisites
  backup_database
  checkout_version
  system_images
  build_portal
  migrate
  start
  wait_health

  if [[ "$DRY_RUN" == 1 ]]; then
    say "ensaio concluído; nada foi alterado"
    return 0
  fi
  say "portal atualizado para $VERSION; o checkout está na tag v$VERSION"
  say "backup do banco: $BACKUP_FILE (guarde uma cópia fora deste host)"
}

main "$@"
