#!/usr/bin/env bash
# Empacota o chart do portal para publicação no GHCR (change helm-chart-oci, design D2).
# Numa cópia do chart, troca os padrões de imagem pelas imagens publicadas da mesma release:
#   image.repository        -> <registro>/portal
#   portal.baseImage        -> <registro>/base:<versão>
#   portal.claudeCodeImage  -> <registro>/claude-code:<versão>
# Depois empacota e confere as imagens que o pacote renderiza, com os valores padrão e com o
# values-production.yaml do pacote. Qualquer diferença falha sem deixar pacote. O chart de origem
# não é alterado.
# Uso: package-chart.sh <versão> <registro> [<diretório do chart>]
#   ex.: package-chart.sh 1.17.0 ghcr.io/alanyoshida/appaiforge
# O pacote vai para $OUT_DIR (padrão: diretório atual); o caminho dele é a última linha da saída.
set -euo pipefail

VERSION="${1:?uso: package-chart.sh <versão> <registro> [<diretório do chart>]}"
REGISTRY="${2:?uso: package-chart.sh <versão> <registro> [<diretório do chart>]}"
CHART_SRC="${3:-deploy/helm/appaiforge-portal}"
OUT_DIR="${OUT_DIR:-$PWD}"

[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "versão inválida: $VERSION" >&2; exit 1; }
[[ "$REGISTRY" =~ ^[a-z0-9.:-]+(/[a-z0-9._-]+)+$ ]] || { echo "registro inválido: $REGISTRY" >&2; exit 1; }
[ -f "$CHART_SRC/Chart.yaml" ] || { echo "chart não encontrado em $CHART_SRC" >&2; exit 1; }

PORTAL="$REGISTRY/portal"
BASE="$REGISTRY/base:$VERSION"
CLAUDE_CODE="$REGISTRY/claude-code:$VERSION"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
NAME="$(basename "$CHART_SRC")"
CHART="$WORK/$NAME"
cp -a "$CHART_SRC" "$CHART"

# Troca linha a linha, ancorada no texto exato de cada campo; a conferência por render abaixo é a
# guarda contra um campo que mudou de forma.
replace() {  # <arquivo> <linha atual> <linha nova>
  local file="$1" from="$2" to="$3"
  [ "$(grep -cxF -- "$from" "$file")" = 1 ] || { echo "esperava uma linha '$from' em $file" >&2; exit 1; }
  FROM="$from" TO="$to" awk '$0 == ENVIRON["FROM"] { print ENVIRON["TO"]; next } { print }' \
    "$file" > "$file.new"
  mv "$file.new" "$file"
}
replace "$CHART/values.yaml" '  repository: appaiforge/portal' "  repository: $PORTAL"
replace "$CHART/values.yaml" '  baseImage: ""' "  baseImage: \"$BASE\""
replace "$CHART/values.yaml" '  claudeCodeImage: ""' "  claudeCodeImage: \"$CLAUDE_CODE\""
replace "$CHART/values-production.yaml" '  repository: appaiforge/portal' "  repository: $PORTAL"
replace "$CHART/values-production.yaml" '  baseImage: ""' "  baseImage: \"$BASE\""

CHART_VERSION="$(awk -F': *' '$1 == "version" { print $2 }' "$CHART/Chart.yaml")"
[ "$CHART_VERSION" = "$VERSION" ] || { echo "Chart.yaml diz $CHART_VERSION, esperado $VERSION" >&2; exit 1; }

helm package "$CHART" --destination "$WORK/out" >&2
PACKAGE="$WORK/out/$NAME-$VERSION.tgz"

# Confere o que o pacote renderiza: o portal (e o initContainer de migração, quando ligado) com a
# imagem publicada, e as imagens dos sistemas passadas ao portal.
check() {  # <descrição> [args do helm template...]
  local what="$1"; shift
  local out
  out="$(helm template aidb "$PACKAGE" -n aidb "$@")"
  local images
  images="$(grep -oE 'image: "[^"]*/portal:[^"]*"|image: "appaiforge/portal:[^"]*"' <<<"$out" | sort -u)"
  [ "$images" = "image: \"$PORTAL:$VERSION\"" ] || {
    echo "$what: imagem do portal inesperada:" >&2; echo "$images" >&2; exit 1; }
  grep -A1 -- '- name: APPAIFORGE_BASE_IMAGE' <<<"$out" | grep -qxF "              value: \"$BASE\"" || {
    echo "$what: APPAIFORGE_BASE_IMAGE não é $BASE" >&2; exit 1; }
  grep -A1 -- '- name: APPAIFORGE_CLAUDE_CODE_IMAGE' <<<"$out" | grep -qxF "              value: \"$CLAUDE_CODE\"" || {
    echo "$what: APPAIFORGE_CLAUDE_CODE_IMAGE não é $CLAUDE_CODE" >&2; exit 1; }
  echo "ok: $what" >&2
}
check "valores padrão"
check "values-production.yaml" -f "$CHART/values-production.yaml"

mkdir -p "$OUT_DIR"
cp "$PACKAGE" "$OUT_DIR/"
echo "$OUT_DIR/$NAME-$VERSION.tgz"
