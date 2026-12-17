# Design

## Context

O chart `deploy/helm/appaiforge-portal` já sai com a versão da release (o
`test_version_alignment` exige `Chart.yaml` igual ao `pyproject.toml`). Ele traz o Traefik como
subchart, vendorizado em `charts/` com `Chart.lock`, e os CRDs da Gateway API em `crds/`. O
empacotamento, portanto, não precisa de rede.

Os padrões de imagem usam nomes locais:

- `values.yaml` e `values-production.yaml` definem `image.repository: appaiforge/portal`;
- `portal.baseImage` e `portal.claudeCodeImage` ficam vazios, e o portal cai no padrão
  `appaiforge/<nome>:<versão>`.

Hoje quem usa as imagens do GHCR passa três `--set` (`docs/operacao.md`, seção do GHCR).

A CI tem estes jobs relevantes:

- `chart`: roda `helm lint` em todo push;
- `publicar`: roda só numa release publicada ou num `workflow_dispatch` com `tag` a partir da
  `main`. É uma matriz que constrói, checa e envia as três imagens a
  `ghcr.io/<owner>/appaiforge/<nome>`, com as tags `<versão>` e `latest`;
- o Helm da CI é o v3.19.0 (`azure/setup-helm`).

## Goals / Non-Goals

**Goals:**
- Um `helm upgrade --install … oci://ghcr.io/<owner>/appaiforge/charts/appaiforge-portal --version X`
  funciona sem `--set` de imagem e sobe a release X inteira.
- O mesmo chart serve a um Argo CD, como repositório Helm OCI.
- Uma falha no empacotamento aparece no PR, antes da release.

**Non-Goals:**
- Mudar os padrões de imagem do chart do repositório, que o fluxo do kind e o compose usam.
- Publicar chart de releases antigas automaticamente. Dá para fazer à mão pelo `workflow_dispatch`
  (D6), mas não faz parte da entrega.

## Decisions

### D1. OCI no GHCR, com o nome `appaiforge`

O chart vai para `oci://ghcr.io/<owner>/appaiforge/charts`, com o nome do chart
(`appaiforge-portal`) e a versão da release como tag. O dono vem de `GITHUB_REPOSITORY_OWNER` em
minúsculas, como nas imagens.

Alternativas:

- **Repositório HTTP no GitHub Pages.** Exigiria gerar o `index.yaml` dentro do build do site,
  que substitui o Pages inteiro a cada deploy, e guardar os `.tgz` antigos em outro lugar. São mais
  peças móveis, e o único ganho seria `helm repo add` e `helm search`.
- **Nome `aidb`.** Ficaria inconsistente com as imagens. O usuário escolheu manter `appaiforge`.

### D2. O chart publicado aponta para as imagens publicadas

Um script novo, `.github/scripts/package-chart.sh <versão> <registro>`, faz o empacotamento:

1. copia o chart para um diretório temporário;
2. na cópia, troca os padrões em `values.yaml` e `values-production.yaml`:
   - `image.repository` passa a `<registro>/portal`;
   - `portal.baseImage` passa a `<registro>/base:<versão>`;
   - `portal.claudeCodeImage` passa a `<registro>/claude-code:<versão>`;
3. roda `helm package`;
4. renderiza o pacote com `helm template` e confere as três imagens. Se alguma não for a
   esperada, falha.

O chart do repositório não muda.

A troca é feita com `sed` ancorado nas linhas exatas desses campos, e a conferência por render é a
guarda: se um campo mudar de lugar ou de forma, o script falha em vez de publicar um chart errado.

Alternativas:

- **Mudar os padrões do repositório para o GHCR.** Quebraria o `kind load` com nomes locais,
  usado no desenvolvimento e nos testes, e o padrão do portal no compose.
- **Manter os nomes locais no chart publicado e documentar os três `--set`.** Toda `Application`
  do Argo CD precisaria repetir os três valores, e quem esquecesse teria `ImagePullBackOff`.
- **`yq` ou Python para editar o YAML.** Seria uma dependência a mais no runner, para três valores
  fixos que o render confere de qualquer jeito.

### D3. Job `publicar-chart`, depois das imagens

É um job novo, com a mesma condição do `publicar`, `needs: [publicar]` e permissões
`contents: read` e `packages: write`. Ele faz o seguinte:

1. faz checkout do workflow e da tag em `src/`, como o `publicar`;
2. confere se a tag é semver e se `version` e `appVersion` do `Chart.yaml` da tag são iguais à
   versão da tag;
3. roda o `package-chart.sh` do workflow sobre o chart da tag;
4. faz `helm registry login ghcr.io` com o `GITHUB_TOKEN` pela entrada padrão, `helm push` e
   `helm registry logout`.

Depender do `publicar` garante que as imagens referenciadas já existem. O `publicar` já depende
de testes, specs, chart e segredos.

### D4. O job `chart` também empacota

Em todo push, o job `chart` roda, além do `helm lint`, o `package-chart.sh` com a versão do
`Chart.yaml` e um registro fictício (`ghcr.io/exemplo/appaiforge`), sem enviar nada. Assim a
quebra do script ou do chart aparece no PR. Um teste unitário (`portal/tests/unit`) faz a mesma
conferência localmente. Ele pula sem `helm`, salvo na CI, como o `test_helm_chart.py`, e confere
também que o chart do repositório ficou com os nomes locais.

### D5. Metadados do pacote

O `Chart.yaml` ganha `home` e `sources` com a URL do repositório. O `helm push` transforma esses
campos nas anotações OCI do pacote (`org.opencontainers.image.source` entre elas), e o GHCR liga o
pacote ao repositório. Não há tag `latest`: chart OCI só aceita versão semver, e o Argo CD e o
`helm upgrade` resolvem a versão por ela.

### D6. Republicar uma release

O `workflow_dispatch` com `tag`, que já republica as imagens de uma release, passa a republicar
também o chart dela. O GHCR aceita sobrescrever a mesma tag. Releases anteriores a esta change
podem ser publicadas assim, porque o chart delas também é empacotável. O script vem do commit do
workflow, não da tag.

### D7. Documentação

- `docs/operacao.md`:
  - a seção "Imagens no GitHub Container Registry" passa a "Imagens e chart no GHCR", com o
    endereço do chart e o aviso de torná-lo público;
  - "Atualizar o portal" ganha o caminho pelo GHCR (`helm upgrade --install … --version`);
  - uma seção nova "Argo CD" traz o Secret de repositório (`type: helm`, `enableOCI: "true"`,
    URL sem `oci://`), uma `Application` de exemplo com `targetRevision` fixo e a recomendação de
    subir a versão por PR no repositório GitOps, lendo as notas da release.
- `deploy/helm/appaiforge-portal/README.md`: instalação pelo GHCR como caminho principal para quem
  não constrói as imagens, mantendo o caminho local para o kind.
- `README.md`, `docs/driver-kubernetes.md` e a página de instalação do site: um parágrafo curto
  apontando para o chart no GHCR.
- **Aviso sobre o arquivo de valores.** Um `values-production.yaml` copiado do repositório traz
  `image.repository: appaiforge/portal`, que prevalece sobre o padrão do pacote. A doc orienta a
  partir de `helm show values` do chart publicado, ou a remover essa linha.

## Risks / Trade-offs

- **O pacote do chart nasce privado no GHCR.** Isso faria o primeiro `helm pull` anônimo falhar →
  a doc e as notas da release que estrear o chart mandam torná-lo público uma vez, como já é feito
  com as imagens.
- **Um valor de imagem trocado errado no pacote** → a conferência por render no script (D2) e o
  job `chart` em todo push (D4).
- **O `values-production.yaml` do repositório, se usado com o chart publicado, volta para os nomes
  locais** → o pacote leva a versão reescrita, e a doc avisa sobre cópias antigas (D7).
- **Charts publicados são imutáveis na prática para quem já instalou.** Uma correção sai numa
  versão nova, nunca sobrescrevendo a tag. A republicação do D6 é só para releases que ainda não
  têm chart ou cujo envio falhou.

## Migration Plan

1. O merge desta change não publica nada.
2. A próxima release publica o chart.
3. Na primeira publicação, torne público o pacote `appaiforge/charts/appaiforge-portal` em
   *Packages*.
4. Opcional: publique o chart da 1.16.0 por `gh workflow run ci.yml --ref main -f tag=v1.16.0`.
   Isso também reenvia as imagens dela, com o mesmo conteúdo.
5. Quem instalou pela pasta local pode migrar com `helm upgrade` usando o chart do GHCR. O nome do
   release e os valores continuam os mesmos.

Para voltar atrás, basta remover o job. Os charts já publicados continuam no GHCR, sem efeito no
portal.

## Open Questions

- Confirmar na documentação do Argo CD, ao escrever a seção D7, como ele trata os CRDs de `crds/`
  numa atualização (o `helm upgrade` não os atualiza), para que a doc diga o que muda para quem
  usa Argo CD. Isso não altera o empacotamento.
