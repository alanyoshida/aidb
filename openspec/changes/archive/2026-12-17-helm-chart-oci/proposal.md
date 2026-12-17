# Proposal

## Why

O chart do portal (`deploy/helm/appaiforge-portal`) só existe dentro do repositório. Para instalar ou
atualizar, o operador precisa de um checkout na versão certa e roda `helm upgrade` apontando para
a pasta local. Um Argo CD também precisa ler o chart do Git. As imagens já saem no GHCR a cada
release, mas o chart não sai, e com os valores padrão ele aponta para nomes locais de imagem
(`appaiforge/portal`, `appaiforge/base`), que só existem em quem construiu as imagens. Publicar o
chart junto das imagens permite atualizar com um `helm upgrade --version <nova>` e acompanhar as
releases pelo Argo CD, sem checkout.

## What Changes

- **Chart publicado como OCI no GHCR a cada release.** A release publicada passa a enviar também o
  chart para `oci://ghcr.io/<owner>/appaiforge/charts/appaiforge-portal`, na versão da release. O
  nome continua `appaiforge`, como o das imagens. O envio acontece depois das três imagens da
  mesma release, então o chart publicado nunca aponta para uma imagem que ainda não existe.
- **O chart publicado usa as imagens publicadas.** No pacote enviado ao GHCR, os padrões da imagem
  do portal e das imagens dos sistemas (`base` e `claude-code`) apontam para
  `ghcr.io/<owner>/appaiforge/*` na versão da release. Um operador que instala o chart do GHCR
  sem definir imagem recebe as imagens da mesma release. O chart do repositório continua com os
  nomes locais, usados no kind e no desenvolvimento. Uma imagem definida pelo operador continua
  prevalecendo.
- **A CI confere o empacotamento em todo push.** O job `chart` passa a empacotar o chart do mesmo
  jeito que a release, sem enviar, e confere as imagens que o pacote renderiza. Um erro no
  empacotamento aparece no PR, e não só na release.
- **Documentação de uso.** A documentação passa a explicar:
  - instalar e atualizar com `helm upgrade --install` a partir do GHCR;
  - usar o chart no Argo CD (repositório OCI e `Application`, com a versão fixada no Git);
  - tornar público o pacote do chart no GHCR;
  - os cuidados que já valem para o `helm upgrade` (CRDs, migrações, imagens), agora também para
    quem instala pelo GHCR.

Fora do escopo:
- repositório Helm HTTP (`helm repo add`) no GitHub Pages;
- trocar o nome `appaiforge` dos artefatos ou dos identificadores;
- assinatura do chart (cosign ou provenance do Helm);
- tag `latest` para o chart (charts OCI só aceitam versão semver).

## Capabilities

### New Capabilities
<!-- nenhuma -->

### Modified Capabilities
- `portal-installation`: ganha dois requisitos.
  - O chart de cada release é publicado como OCI no GHCR.
  - O chart publicado aponta, por padrão, para as imagens da mesma release.

## Impact

- `.github/workflows/ci.yml`:
  - um job novo de publicação do chart, que depende do `publicar` das imagens;
  - o job `chart` passa a empacotar e conferir o pacote.
- Script novo de empacotamento em `.github/scripts/`, usado pelos dois jobs.
- `deploy/helm/appaiforge-portal/Chart.yaml`: `home` e `sources` apontando para o repositório. O
  Helm grava essas informações no pacote OCI, e o GHCR liga o pacote ao repositório.
- Documentação:
  - `docs/operacao.md`: seção do GHCR, atualização do portal e Argo CD;
  - `deploy/helm/appaiforge-portal/README.md`;
  - `README.md` e `docs/driver-kubernetes.md`;
  - a página de instalação do site.
- Primeira publicação: o pacote do chart nasce privado no GHCR e precisa ser tornado público uma
  vez, como já acontece com as imagens.
- Nenhuma mudança no código do portal, nas imagens ou no banco.
