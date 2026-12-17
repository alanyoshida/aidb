# Tasks

## 1. Empacotamento do chart

- [x] 1.1 Acrescentar `home` e `sources` com a URL do repositório ao `Chart.yaml` (D5). Verificar:
  - o `helm lint` continua limpo;
  - o `helm show chart` do pacote mostra os dois campos.
- [x] 1.2 Criar `.github/scripts/package-chart.sh <versão> <registro> [<diretório do chart>]` (D2). Ele copia o chart para um diretório temporário e troca os padrões de imagem em `values.yaml` e `values-production.yaml`. Depois roda `helm package` e confere o pacote por `helm template`. Imprime o caminho do `.tgz`. Verificar à mão com `ghcr.io/exemplo/appaiforge`:
  - o render do pacote usa `ghcr.io/exemplo/appaiforge/portal:<versão>` no portal e no initContainer de migração;
  - o render passa ao portal `ghcr.io/exemplo/appaiforge/base:<versão>` e `…/claude-code:<versão>` como imagens dos sistemas;
  - `git status` mostra o chart do repositório intacto;
  - com um campo de imagem renomeado numa cópia, o script falha sem gerar pacote.
- [x] 1.3 Teste unitário em `portal/tests/unit/test_chart_package.py` que roda o script num diretório temporário. Ele pula sem `helm` ou `bash`, salvo na CI, como o `test_helm_chart.py`. Verificar com `uv run pytest portal/tests/unit/test_chart_package.py`, conferindo:
  - as três imagens do pacote;
  - que uma imagem definida pelo operador (`--set image.repository=… --set portal.baseImage=…`) prevalece sobre o padrão do pacote;
  - que o chart do repositório continua renderizando `appaiforge/portal:<versão>` sem imagem de sistema definida.

## 2. CI

- [x] 2.1 No job `chart`, rodar o `package-chart.sh` com a versão do `Chart.yaml` e `ghcr.io/exemplo/appaiforge`, sem envio (D4). Verificar no PR que o job passa e que o log mostra o pacote conferido.
- [x] 2.2 Criar o job `publicar-chart` (D3):
  - mesma condição do `publicar`, `needs: [publicar]` e permissões `contents: read` e `packages: write`;
  - checkout do workflow e da tag;
  - a versão da tag é semver e é igual à do `Chart.yaml`;
  - empacota com o script do workflow e roda `helm registry login`, `helm push` e `logout`, com o token só pela entrada padrão.

  Verificar a sintaxe do workflow (`actionlint` se houver, ou o próprio run do PR). O envio real é verificado na próxima release (seção 4).

## 3. Documentação

- [x] 3.1 `docs/operacao.md` (D7):
  - a seção do GHCR passa a cobrir imagens e chart, com o endereço `oci://ghcr.io/alanyoshida/appaiforge/charts/appaiforge-portal`, o aviso de torná-lo público e o aviso do `values-production.yaml` copiado do repositório;
  - "Atualizar o portal" ganha o `helm upgrade --install … --version` pelo GHCR;
  - o passo da release cita o chart publicado.

  Verificar: os comandos citados rodam contra um pacote gerado pelo script (`helm template <tgz>`).
- [x] 3.2 Seção "Argo CD" em `docs/operacao.md`:
  - Secret de repositório (`type: helm`, `enableOCI: "true"`, URL sem `oci://`);
  - `Application` com `chart`, `targetRevision` fixo e `helm.valuesObject` ou arquivo de valores;
  - recomendação de subir a versão por PR lendo as notas da release;
  - o que acontece com os CRDs de `crds/` numa atualização pelo Argo CD, confirmado na documentação dele (Open Question do design).

  Verificar: o YAML de exemplo passa num `kubectl apply --dry-run=client` com os CRDs do Argo CD ou, sem cluster, num parse de YAML.
- [x] 3.3 `deploy/helm/appaiforge-portal/README.md`: instalação e atualização pelo GHCR como caminho de quem não constrói as imagens, mantendo o caminho local para o kind. Ajustar também a tabela de valores, porque os padrões de imagem do chart publicado são os do GHCR. Verificar com uma leitura do README renderizado no site (`npm run build` em `site/`) sem link quebrado.
- [x] 3.4 Fazer `README.md`, `docs/driver-kubernetes.md` e `site/src/content/docs/comecar/instalacao.mdx` apontarem em poucas linhas para o chart no GHCR e para a seção do Argo CD. Verificar:
  - `uv run pytest portal/tests/unit/test_version_alignment.py` continua passando (referências de versão nos docs);
  - o build do site passa.

## 4. Verificação

- [x] 4.1 Rodar `helm lint`, os testes unitários do chart (`test_helm_chart.py`, `test_chart_package.py` e `test_version_alignment.py`) e o `openspec validate --strict` da change. Verificar que tudo passa.
- [x] 4.2 Publicar e instalar um pacote de teste fora do GHCR do projeto: um registro OCI local (`registry:2` em loopback) ou o kind. Fazer `helm push` do pacote gerado pelo script e `helm upgrade --install` a partir de `oci://localhost:<porta>/…`, e conferir que o Deployment do portal tem as imagens do registro informado. Verificar pela saída do `kubectl get deploy -o jsonpath` ou, sem cluster, pelo `helm template` do pacote puxado.

## Workflow follow-up

- Na primeira release depois do merge, conferir o job `publicar-chart` e tornar público o pacote `appaiforge/charts/appaiforge-portal` no GHCR.
- Opcional: publicar o chart da 1.16.0 por `gh workflow run ci.yml --ref main -f tag=v1.16.0`.
