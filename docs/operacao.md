# Operação

← [README](../README.md)

- **Rollback**: tela da app → Sua app → Versões → Restaurar. Em sistema só implantação: **Implantar** na tag anterior.
- **Portal de produção**: instalação própria (banco, volumes e Traefik) com `APPAIFORGE_INSTALLATION_ROLE=production`; recusa criar e provisionar sistema com agente, e um sistema com agente encontrado na reconciliação fica em erro com o motivo. Sob o driver Docker, recusa subir num host com containers de outra instalação. Passo a passo em [Instalar um portal de produção](#instalar-um-portal-de-produção).
- **Implantação interrompida**: se o portal reinicia no meio de uma implantação, ela fica como falha ("interrompida") na subida seguinte e o workspace volta ao commit da última implantação com sucesso.
- **Arquivar** (admin, em Ajustes técnicos → Arquivar e excluir): para o container, preserva o workspace, remove a rota. **Excluir** (admin, só para arquivados): remove container + workspace.
- **Logs**: `docker compose logs -f portal` / `docker logs appaiforge-sys-<slug>`.
- **Saúde das conexões**: cada conexão é sondada periodicamente e exibe seu estado na tela da app.
- **Auditoria**: toda ação de escrita da gestão (sistemas, conexões, usuários, provedores) fica numa trilha sem segredos, global para o admin e por sistema.
- **Estado da app**: o monitor marca `erro — app fora do ar` após 3 sondas falhas e recupera sozinho quando a app volta.
- **Reconciliação**: logo depois da subida (em segundo plano) e a cada `APPAIFORGE_RECONCILE_INTERVAL` segundos (padrão 300) o portal recria containers ou Pods ausentes ou divergentes (workspace persiste no bind ou na PVC), republica as rotas e checa a saúde das conexões. Um sistema recriado com sucesso volta a ativo; uma falha ao recriar deixa o sistema em erro com o motivo e é tentada de novo na passada seguinte.
- **Backup**: volumes do Postgres do portal + diretório de workspaces (`APPAIFORGE_WORKSPACES_DIR`).

## Instalar um portal de produção

O portal de produção só serve sistemas só implantação: roda as versões aprovadas no GitLab, sem agente, sem chat e sem credencial de LLM. O fluxo completo está em [Sistema só implantação](guia-de-uso.md#sistema-só-implantação). A preparação do GitLab (chave só leitura, tags e webhook) está em [GitLab, seção 7](gitlab.md#7-portal-de-produção-sistema-só-implantação).

### 1. Pré-requisitos

- **Host próprio.** Com o driver Docker, use um host Docker só deste portal. Ele recusa subir se encontrar containers de sistema de outra instalação, como a homologação, e lista quais são. Com o driver Kubernetes, instale num namespace só dele.
- **GitLab alcançável pelo portal**, por SSH, para ler o repositório de cada sistema.
- **Portal alcançável pelo GitLab**, só se for usar webhook. Sem isso, use a consulta periódica.
- Uma senha para o admin de emergência. O hash dela sai de `cd portal && uv run appaiforge hash-password`.

### 2a. Instalar por compose (driver Docker)

1. Construa a imagem base dos sistemas no host: `docker build -t appaiforge/base:1.21.0 -f base-image/Dockerfile base-image`.
2. Copie `deploy/production.env.example` para `deploy/production.env` e preencha:
   - **Obrigatórias:** `APPAIFORGE_SECRET_KEY`, `APPAIFORGE_DB_GATE_PROXY_SERVICE_TOKEN` e `APPAIFORGE_POSTGRES_PASSWORD`. O compose recusa subir sem elas.
   - **Admin de emergência:** `APPAIFORGE_BREAKGLASS_EMAIL` e `APPAIFORGE_BREAKGLASS_PASSWORD_HASH`. Ponha o hash entre aspas simples, porque ele tem `$`.
   - **Endereços:** `APPAIFORGE_PUBLIC_BASE_URL`, que precisa começar com `https://`, e, se o GitLab vê o portal por outro endereço, `APPAIFORGE_WEBHOOK_BASE_URL`.

   O arquivo preenchido está no `.gitignore`: nunca o versione.
3. Crie o banco e aplique as migrações antes da primeira subida:

   ```bash
   docker compose -f deploy/docker-compose.production.yml --env-file deploy/production.env build portal
   docker compose -f deploy/docker-compose.production.yml --env-file deploy/production.env up -d postgres
   docker compose -f deploy/docker-compose.production.yml --env-file deploy/production.env run --rm --no-deps -w /app/portal portal alembic upgrade head
   ```

4. Suba o portal e o Traefik:

   ```bash
   docker compose -f deploy/docker-compose.production.yml --env-file deploy/production.env up -d --build
   ```

   O compose não tem broker de inferência, LiteLLM, banco de demonstração nem observabilidade. TLS fica com o que estiver na frente da porta `APPAIFORGE_HTTP_PORT`.

### 2b. Instalar por Helm (driver Kubernetes)

1. Crie o namespace e o Secret, com as chaves `secretKey`, `dbGateProxyServiceToken`, `postgresPassword` e `breakglassPasswordHash`. Os comandos estão no [README do chart](../deploy/helm/appaiforge-portal/README.md#portal-de-produção).
2. Escolha de onde vêm o chart e as imagens:
   - **Do GHCR**, se você não constrói as imagens: o chart publicado em `oci://ghcr.io/alanyoshida/appaiforge/charts/appaiforge-portal` já aponta para as imagens da mesma release no GHCR (`ghcr.io/alanyoshida/appaiforge/{portal,base,claude-code}:<versão>`). Veja [Imagens e chart no GHCR](#imagens-e-chart-no-github-container-registry).
   - **Do checkout**: publique no registro do cluster as imagens do portal (`deploy/portal.Dockerfile`) e a base dos sistemas (`base-image/Dockerfile`). Num `kind`, carregue-as com `kind load docker-image`.
3. Ajuste uma cópia de [`values-production.yaml`](../deploy/helm/appaiforge-portal/values-production.yaml). Com o chart do GHCR, copie a do próprio pacote, que já aponta para as imagens publicadas:

   ```bash
   helm pull oci://ghcr.io/alanyoshida/appaiforge/charts/appaiforge-portal --version <versão> --untar -d /tmp/aidb-chart
   cp /tmp/aidb-chart/appaiforge-portal/values-production.yaml values-production.yaml
   ```

   A cópia do repositório traz `image.repository: appaiforge/portal`, o nome local, que prevalece sobre o padrão do chart publicado. Se partir dela, apague essa linha. Ajuste:
   - imagem do portal (`image.repository` e `image.tag`) e imagem base dos sistemas (`portal.baseImage`; `portal.claudeCodeImage` para o perfil `claude-code`). Com registro privado, use `imagePullSecrets` para o portal e `portal.systemImagePullSecrets` para os Pods de sistema, com o Secret criado no namespace dos sistemas. Ao trocar imagens ou Secrets numa instalação existente, a reconciliação recria os Pods de sistema que ainda usam os valores anteriores;
   - host da rota do portal (`portalRoute.host`);
   - `auth.publicBaseUrl`;
   - `portal.webhookBaseUrl`;
   - e-mail do admin de emergência.

   Instale pelo GHCR:

   ```bash
   helm install aidb-prod oci://ghcr.io/alanyoshida/appaiforge/charts/appaiforge-portal --version <versão> -n aidb-prod -f values-production.yaml
   ```

   Ou pelo checkout:

   ```bash
   helm install aidb-prod deploy/helm/appaiforge-portal -n aidb-prod -f values-production.yaml
   ```

   Para instalar por um Argo CD, veja a [seção 8](#8-argo-cd).

O chart instala o Traefik junto (subchart, `traefik.enabled=true`), com os CRDs dele e os da Gateway API. Se o cluster já tem um Traefik, desligue o subchart; no modo de roteamento `gateway`, informe então o `Gateway` dele em `gateway.existing` (ver [Roteamento no Kubernetes](#7-roteamento-no-kubernetes)).

As migrações rodam num initContainer antes de cada subida do portal (`portal.migrateOnStart`). O chart recusa renderizar em produção com o admin de demonstração ligado ou sem o Secret externo. Os sistemas ficam no namespace da release. Para separá-los, defina `portal.systemsNamespace` com um namespace criado antes do `helm install` e só deste portal; a Role do portal é criada nele.

### 3. Primeiro acesso

Entre com o admin de emergência (ou pelo OIDC, se configurado) e crie os usuários. Não existe admin de demonstração em produção.

### 4. Primeiro sistema

1. Crie o sistema: em produção, o tipo é sempre "só implantação".
2. Como admin, em **Ajustes técnicos → Repositório e implantação automática**:
   - cadastre no GitLab a chave pública mostrada, como chave de implantação só leitura;
   - informe o repositório;
   - confirme a identidade do servidor.
3. A lista de versões mostra as tags do padrão (`v*` por padrão). **Implantar** coloca a versão no ar. O dono da app também implanta e volta versões; a configuração é só do admin.

Com o modo automático e webhook, cadastre no projeto do GitLab o endereço e o segredo mostrados ali, com o evento de tags ([GitLab, seção 7](gitlab.md#7-portal-de-produção-sistema-só-implantação)).

### 5. Atualizar o portal

1. Leia as notas da versão. Ao passar para a 1.20.0:
   - **Compose:** só o serviço `docker-filter` monta o `docker.sock`. Se você tem uma cópia própria do compose, leve o serviço para ela. Se as imagens dos sistemas vêm de um registry seu, ponha o endereço em `APPAIFORGE_DOCKER_IMAGE_PREFIXES`; sem isso, a criação de sistemas é recusada.
   - **Helm:** a `Role` do portal ganha `create`, `update` e `delete` em `secrets`, no namespace dos sistemas. Quem mantém RBAC próprio precisa incluí-las, ou o provisionamento falha.
   - **Sistemas:** precisam ser recriados com a imagem nova; os Pods antigos mantêm as credenciais no spec até lá.

   Ao passar para a versão com o [ADR 0039](adr/0039-gateway-busca-a-credencial-no-portal.md), no driver Docker, faça antes do passo 2:
   - **Imagem base fixada.** Se você define `APPAIFORGE_BASE_IMAGE`, aponte-a para a imagem da versão nova. O gateway de saída é trocado para a imagem configurada e, com uma antiga, responde 404 a todas as APIs. Para corrigir depois, ajuste a variável e recrie o portal.
   - **Token antigo.** Mantenha `APPAIFORGE_API_GATEWAY_SERVICE_TOKEN` com o valor em uso: até serem trocados, os gateways antigos registram as chamadas com ele. Sem ele as chamadas seguem, mas o registro é recusado (ver o passo 6).
2. Aplique as migrações antes de reiniciar:
   - **Compose:** rode o script de atualização na raiz do checkout. Ele faz todos os passos desta seção na ordem segura (veja [Atualizar o compose pelo script](#atualizar-o-compose-pelo-script)):

     ```bash
     deploy/upgrade-compose.sh <versão nova>
     ```

     O `docker compose pull` sozinho não atualiza o portal: o serviço `portal` é construído do checkout, e quem define a versão é a tag. À mão, os passos são os comandos `build portal` e `run --rm ... alembic upgrade head` do passo 2a, depois `up -d --build`, com o checkout na tag da versão nova e as imagens dos sistemas do passo 3.
   - **Helm:** com `portal.migrateOnStart: true` (ligado no `values-production.yaml`), um initContainer roda `alembic upgrade head` com a imagem nova antes de o portal subir. O `helm upgrade` já basta. Pelo GHCR:

     ```bash
     helm upgrade aidb-prod oci://ghcr.io/alanyoshida/appaiforge/charts/appaiforge-portal --version <versão nova> -n aidb-prod -f values-production.yaml
     ```

     Pelo checkout, na tag da versão nova: `helm upgrade aidb-prod deploy/helm/appaiforge-portal -n aidb-prod -f values-production.yaml`.
3. **Imagens dos sistemas.** Com o chart do GHCR não há nada a construir: o chart da versão nova já aponta para as imagens dela no GHCR. Nos outros casos, elas têm a tag da versão do portal: `appaiforge/base:<versão>` e `appaiforge/claude-code:<versão>`. Antes de subir um portal de versão nova, construa as duas com a tag nova:
   ```bash
   docker build -t appaiforge/base:<versão> -f base-image/Dockerfile base-image
   docker build -t appaiforge/claude-code:<versão> -f base-image/Dockerfile.claude-code base-image
   ```
   No Kubernetes, publique as duas no registro do cluster (ou carregue-as no kind) antes do `helm upgrade`.
   - **Docker:** os containers que já existem continuam na imagem anterior até serem recriados, menos o gateway de saída (`appaiforge-sys-<slug>-apigw`), que a reconciliação troca quando a imagem nova está disponível. Um container recriado ou um sistema novo pede a imagem nova. Se ela faltar, o sistema fica em erro com o motivo, e volta quando a imagem existir.
   - **Kubernetes:** a reconciliação recria os Pods de sistema que ainda usam a imagem anterior.
   - **Imagens fixadas:** quem as fixa por configuração (`APPAIFORGE_BASE_IMAGE`, `APPAIFORGE_CLAUDE_CODE_IMAGE`, ou `portal.baseImage` e `portal.claudeCodeImage` no chart) não é afetado, com duas exceções que precisam da imagem base da versão do portal: o gateway de saída (passo 1) e, no Kubernetes, o proxy de saída (passo 8).
4. **Catálogo de conexões** (a partir da versão com o [ADR 0036](adr/0036-catalogo-de-conexoes-autorizacao-e-ativacao.md)).
   A migração converte cada conexão existente em item do catálogo, já autorizado e ativo no sistema
   de origem com o mesmo nome como alias: nenhuma app perde acesso. Os donos deixam de cadastrar
   bancos; depois do upgrade, conceda a capacidade de DB Manager a quem vai gerir o catálogo
   (*Administração* → *Usuários* no modo local, papel `db_manager` no IdP no modo SSO). Até lá, só o
   admin cadastra e autoriza conexões. Voltar à versão anterior só é possível enquanto nenhuma
   conexão tiver sido autorizada para mais de um sistema; depois disso, restaure o backup do banco.
5. **Helm, vindo de uma versão sem o Traefik no chart** (antes da change `gateway-api-traefik-subchart`): o `helm upgrade` não instala os CRDs de `crds/` (só o `helm install` faz isso), e sem eles o upgrade falha em `no matches for kind "GatewayClass"`. Aplique antes os da Gateway API (`kubectl apply --server-side -f deploy/helm/appaiforge-portal/crds/`) e, se o cluster ainda não tiver os do Traefik, os do chart dele (ver "CRDs ao atualizar o Traefik" na seção 7). Se o Traefik do cluster era um release à parte, os dois disputariam as mesmas portas. Escolha um caminho antes do `helm upgrade`:
   - desinstale o release antigo (`helm uninstall traefik -n traefik`) e deixe o chart instalar o dele. A entrada fica fora do ar até o Traefik novo ficar pronto;
   - ou mantenha o Traefik antigo com `traefik.enabled=false`. No modo `ingressroute` (padrão) não é preciso mais nada. No modo `gateway`, ligue antes o provider `kubernetesGateway` nesse Traefik, instale os CRDs da Gateway API, crie um `Gateway` nele e informe-o em `gateway.existing.name` e `gateway.existing.namespace`.

   O `helm upgrade` não muda o roteamento: o modo padrão continua sendo o de antes.
6. **Gateway de saída, no driver Docker** (a partir da versão com o [ADR 0039](adr/0039-gateway-busca-a-credencial-no-portal.md)). A reconciliação logo depois da subida troca cada gateway antigo, que guarda os valores no ambiente, por um que os busca no portal. Os sistemas não são recriados; as chamadas a APIs externas em andamento naquele instante caem.
   - **Sem a imagem nova.** Se ela não está no host nem pode ser baixada, o gateway antigo segue atendendo com o que tem, o log do portal avisa e a reconciliação tenta de novo (depois de um download que falha, só passados 60 segundos). Se nesse intervalo alguém revogar ou excluir uma API, trocar um valor ou um limite ou mexer no acesso à internet do sistema, o gateway antigo é removido na hora, antes de procurar a imagem, e **todas** as APIs daquele sistema param até o novo ser criado: durante o download ou, se ele falhar, até a imagem aparecer.
   - **Conferir a troca.** Com o compose de produção, na raiz do checkout, descubra o identificador desta instalação (um host pode ter mais de uma) e liste os gateways dela:

     ```bash
     ID=$(docker compose -f deploy/docker-compose.production.yml --env-file deploy/production.env exec -T postgres psql -U appaiforge -d appaiforge -tAc 'select installation_id from portal_instance')
     docker ps -a --filter label=appaiforge.installation=${ID:?vazio} --filter label=appaiforge.role=apigateway-sidecar --format '{{.Names}} {{.Label "appaiforge.apigw-key"}}'
     ```

     Se aparecer `ID: vazio`, a consulta ao banco falhou: corrija-a antes de seguir, porque uma lista vazia sem o identificador não quer dizer que tudo foi trocado. Uma linha só com o nome é um gateway ainda não trocado; procure no log do portal por "gateway de saída". Quando toda linha tiver um valor `v1-...`, apague `APPAIFORGE_API_GATEWAY_SERVICE_TOKEN` de `deploy/production.env` e recrie o portal.
   - **Voltar à versão anterior**, nesta ordem:
     1. Defina `APPAIFORGE_API_GATEWAY_SERVICE_TOKEN`, porque o compose antigo o exige. Uma instalação que nunca o teve precisa gerar um (`openssl rand -hex 32`). Se você fixa `APPAIFORGE_BASE_IMAGE`, volte-a também.
     2. Suba o portal antigo.
     3. Só então remova os gateways novos, que a reconciliação antiga não reconhece; ela os recria no modelo dela na passada seguinte (reinicie o portal para não esperar). Com o `ID` obtido acima:

        ```bash
        docker ps -aq --filter label=appaiforge.installation=${ID:?vazio} --filter label=appaiforge.role=apigateway-sidecar | xargs -r docker rm -f
        ```
7. **APIs externas no Kubernetes** (a partir da versão com o [ADR 0040](adr/0040-gateway-de-saida-no-kubernetes.md)). Atualizar não pede nada além da imagem base da versão nova: se você a fixa em `portal.baseImage`, mude-a junto. Antes de **voltar para uma versão anterior**, desligue todas as APIs externas em cada app. A versão antiga não conhece o gateway no Kubernetes: o Pod volta sem ele na recriação seguinte, e uma API que ficou ligada para de responder. Nos dois drivers, a versão antiga também não atende destinos em `http` nem lê a lista de destinos internos.
8. **Proxy de saída no Kubernetes.** A partir da versão em que mudar os domínios não recria o Pod, a Role do portal precisa também de `update` em `configmaps` e `patch` em `pods`, no namespace dos sistemas. O chart já as concede; se você usa `rbac.create=false`, some-as à sua Role **antes** de atualizar, senão os sistemas ficam em erro na reconciliação. Se você fixa a imagem em `portal.baseImage`, mude-a **junto** com o portal: o proxy de uma imagem anterior não lê a lista nova e recusa todos os destinos, inclusive o provedor de LLM. A reconciliação recria cada Pod de sistema uma vez. Ao **voltar para uma versão anterior**, os ConfigMaps `<pod>-egress` ficam sem uso e podem ser apagados.
9. **Broker de inferência no Docker.** A partir da versão com o broker no chart, ligar ou desligar o broker recria os containers dos sistemas com agente. Se ele já estava ligado, a primeira reconciliação recria cada um uma vez.

#### O que muda para editores com o ADR 0038

A partir da versão com o [ADR 0038](adr/0038-dono-usa-admin-configura.md), o editor dono de uma app usa e publica, e
o admin configura. Avise os editores antes de atualizar:

- **Deixam de fazer:** configurar o repositório e o token do GitLab, sincronizar e resolver divergências,
  liberar domínios e acesso à internet, trocar o provedor de LLM, ver o código e a auditoria, excluir versões,
  arquivar a app, e configurar a implantação automática. Tudo passa a **Ajustes técnicos**, só para admins.
- **Bancos e APIs externas:** quem autoriza define o alias e o modo. O dono só liga e desliga.
- **Continuam fazendo:** conversar com o agente, guardar e restaurar versões, mudar nome e capa, enviar para
  aprovação e implantar versões, inclusive em produção.
- **Quando dependem de um admin,** pedem pela tela da app. O pedido aparece na engrenagem dos admins; o
  portal não envia e-mail.

A migração não recria containers, não desfaz vínculos com o GitLab e não muda o alias nem o modo de nenhuma
conexão ligada. Autorizações que nunca foram ligadas ganham um alias a partir do nome no catálogo. Se duas
autorizações da mesma app tiverem o mesmo alias, o catálogo aponta a repetição para o DB Manager corrigir.

#### Atualizar o compose pelo script

`deploy/upgrade-compose.sh <versão>` atualiza o portal do compose de produção. Rode-o na raiz do checkout, depois de ler as notas da versão. Ele para no primeiro passo que falhar e faz, nesta ordem:

1. **Confere antes de mudar qualquer coisa.** Recusa uma versão mais antiga que a do portal no ar, porque as migrações não voltam. Recusa também uma versão sem a tag `v<versão>` e um checkout com alterações não commitadas. Se o portal não responder, segue com um aviso, sem conferir a versão.
2. **Backup do banco** com `pg_dump -Fc`, em `deploy/backups/aidb-<versão atual>-<data>.dump`. Essa pasta está no `.gitignore`. Se o Postgres estiver parado, sobe só ele. Um backup vazio ou inválido para tudo antes do checkout.
3. **Checkout da tag** `v<versão>`. O checkout fica nela.
4. **Imagens dos sistemas.** Baixa `base` e `claude-code` da mesma release no GHCR e dá a elas o nome local que o portal usa: `appaiforge/base:<versão>` e `appaiforge/claude-code:<versão>`.
5. **Imagem do portal, migrações e subida.** Roda `build portal`, `alembic upgrade head` com o portal antigo ainda no ar, e depois `up -d`.
6. **Conferência.** Espera o `/api/health` do portal informar a versão nova.

Opções:

| Opção | Para quê |
|-------|----------|
| `--dry-run` | Mostra os comandos de cada passo sem rodar. As conferências do passo 1 rodam, então o ensaio já mostra uma recusa. |
| `--build-imagens` | Constrói as imagens dos sistemas do checkout em vez de baixar do GHCR. |
| `--registro <registro>` | Outro registro para as imagens dos sistemas, para forks. O padrão é `ghcr.io/alanyoshida/appaiforge`. |
| `--env-file`, `--compose`, `--backup-dir` | Outro arquivo de ambiente, outro compose ou outra pasta de backups. |
| `--timeout <segundos>` | Espera máxima pela saúde. O padrão é 180. |

**Se falhar.** Depois do checkout, o script mostra a versão de onde partiu e os comandos para voltar. Depois do início das migrações, mostra também como restaurar o banco do backup:

```bash
git checkout <tag anterior>
docker compose -f deploy/docker-compose.production.yml --env-file deploy/production.env exec -T postgres pg_restore -U appaiforge -d appaiforge --clean --if-exists < deploy/backups/<arquivo>.dump
docker compose -f deploy/docker-compose.production.yml --env-file deploy/production.env up -d --build
```

O backup fica no mesmo host do portal. Copie-o para fora dele.

### 6. Backup

- Volume do Postgres do portal (`pgdata` no compose, PVC do StatefulSet no Helm).
- Diretório de workspaces (`APPAIFORGE_WORKSPACES_DIR`).
- Os dumps que `deploy/upgrade-compose.sh` grava antes de cada atualização (`deploy/backups/`), copiados para fora do host.

O código de cada sistema também está no GitLab, nas tags implantadas.

### 7. Roteamento no Kubernetes

As rotas `/apps/<slug>` e a do portal seguem `routing.mode` (change `gateway-api-traefik-subchart`, [ADR 0032](adr/0032-gateway-api-com-traefik-como-implementacao.md)): `ingressroute` (padrão desta versão, `IngressRoute` do Traefik) ou `gateway` (`HTTPRoute` da Gateway API). Os dois convivem só nesta versão; uma seguinte remove o `ingressroute`. Diferenças entre os modos no [README do chart](../deploy/helm/appaiforge-portal/README.md#roteamento).

**Trocar para `gateway`:**

```bash
helm upgrade aidb-prod deploy/helm/appaiforge-portal -n aidb-prod -f values-production.yaml \
  --set routing.mode=gateway
```

O portal reinicia com o modo novo e, logo depois de subir, a primeira passada da reconciliação republica a rota de todo sistema não arquivado (ativo ou em erro) pela Gateway API e apaga as `IngressRoute` deles, sem recriar os Pods. Um sistema em provisionamento ganha a rota nova ao terminar. Uma falha num sistema aparece no log do portal como "reconciliação do sistema <id> falhou" e é tentada de novo na passada seguinte. Confira abrindo `/apps/<slug>` de um sistema com e sem sessão: sem sessão, o login deve devolver à mesma página. Com TLS, o certificado sai da rota e vai para o listener HTTPS do `Gateway` do chart (`portalRoute.tlsSecretName`).

**Voltar para `ingressroute`:** o mesmo comando com `--set routing.mode=ingressroute`. A reconciliação logo depois da subida republica as rotas como `IngressRoute` e apaga os `HTTPRoute`.

**CRDs ao atualizar o Traefik.** O Helm instala os CRDs do chart (os do Traefik e os da Gateway API) só na primeira instalação e nunca os atualiza. Quando uma versão do portal trouxer outra versão do Traefik, aplique os CRDs novos antes do `helm upgrade`:

```bash
helm pull traefik/traefik --version <versão> --untar -d /tmp/traefik-chart
kubectl apply --server-side -f /tmp/traefik-chart/traefik/crds/
kubectl apply --server-side -f deploy/helm/appaiforge-portal/crds/
```

A versão dos CRDs da Gateway API que o chart traz está no nome do arquivo em `deploy/helm/appaiforge-portal/crds/`.

**Voltar a versão do portal** (`helm rollback`) para uma anterior ao Traefik no chart: a versão anterior não sabe apagar os `HTTPRoute`. Se o modo está em `gateway`, volte antes para `ingressroute` (`helm upgrade ... --set routing.mode=ingressroute`) e espere a reconciliação depois da subida: ela recria as `IngressRoute` dos sistemas e apaga os `HTTPRoute`. Só então rode o `helm rollback`. Ele remove o Traefik do chart; reinstale o release `traefik` à parte.

### 8. Argo CD

O chart publicado no GHCR serve a um Argo CD como repositório Helm OCI. Cadastre o repositório uma vez, no namespace do Argo CD. A URL vai **sem** o prefixo `oci://`:

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: repo-aidb-charts
  namespace: argocd
  labels:
    argocd.argoproj.io/secret-type: repository
stringData:
  type: helm
  name: aidb
  url: ghcr.io/alanyoshida/appaiforge/charts
  enableOCI: "true"
  # com o pacote privado, também:
  # username: <usuário do GitHub>
  # password: <token com read:packages>
```

Crie o namespace e o Secret do portal como no [passo 2b](#2b-instalar-por-helm-driver-kubernetes). Depois declare a `Application`:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: aidb-prod
  namespace: argocd
spec:
  project: default
  source:
    repoURL: ghcr.io/alanyoshida/appaiforge/charts
    chart: appaiforge-portal
    targetRevision: 1.21.0   # versão fixa; suba por PR
    helm:
      releaseName: aidb-prod
      valuesObject:
        auth:
          publicBaseUrl: https://aidb-prod.exemplo.com
        portal:
          installationRole: production
          migrateOnStart: true
          seedDemoAdmin: false
        secrets:
          existingSecret: aidb-prod-portal-secrets
        # ... o resto da sua cópia de values-production.yaml, sem image.repository
  destination:
    server: https://kubernetes.default.svc
    namespace: aidb-prod
  syncPolicy:
    syncOptions:
      - ServerSideApply=true
```

- **Versão fixa e PR para atualizar.** Mantenha `targetRevision` numa versão exata e suba por PR no repositório GitOps, depois de ler as notas da release. As notas trazem passos que o sync não faz por você, como trocar imagens fixadas ou migrar apps. Faixas como `1.*` funcionam, mas atualizam sem essa leitura. O Renovate sabe abrir esses PRs para charts OCI.
- **Valores.** Parta do `values-production.yaml` do pacote (passo 2b) e não defina `image.repository`: o padrão do chart publicado já é a imagem da mesma versão no GHCR. Valores com segredo continuam no Secret externo (`secrets.existingSecret`), nunca na `Application`.
- **CRDs.** O Argo CD renderiza o chart com `helm template` e aplica o resultado, incluindo os CRDs de `crds/` (os do Traefik e os da Gateway API), salvo com `helm.skipCrds: true`. Ao contrário do `helm upgrade`, ele aplica os CRDs novos quando uma versão do portal traz outro Traefik. Os passos manuais de "CRDs ao atualizar o Traefik" ([seção 7](#7-roteamento-no-kubernetes)) não são necessários. Esses CRDs são grandes demais para o apply do lado do cliente, por isso o `ServerSideApply=true` no exemplo.
- **Migrações.** Rodam no initContainer do portal (`portal.migrateOnStart`), como no `helm upgrade`.

## Gateway de saída para APIs externas

Cada sistema com API externa ativa tem um gateway: no Docker, o container `appaiforge-sys-<slug>-apigw`; no Kubernetes, o container `apigateway` do Pod `appaiforge-sys-<slug>`. Ele busca no portal, quando a app chama, as rotas e as credenciais (ver [Segurança](seguranca.md#gateway-de-saída-para-segredos-externos)). Por isso o portal está no caminho dessas chamadas.

- **Ligar ou desligar uma API** recria o container ou o Pod do sistema e reinicia o agente, nos dois drivers.
- **O que exige trocar o gateway.** No Docker, a reconciliação o troca sem recriar o sistema; no Kubernetes, ela recria o Pod, o que reinicia a app e o agente. Acontece quando muda `APPAIFORGE_PORTAL_INTERNAL_URL`, `APPAIFORGE_API_GATEWAY_ALLOW_PRIVATE_DESTINATIONS`, o conteúdo da CA extra ou a imagem base, quando a chave mestra usada pelo gateway sai do chaveiro e, no Docker, quando o container do sistema é outro. Revogar, excluir, trocar o valor ou o destino e mudar o limite não trocam nada: o gateway vê a mudança em até 5 segundos. O acesso à internet também chega a ele assim, mas no Kubernetes ligá-lo ou desligá-lo já recria o Pod, por causa do proxy de saída.
- **Última API revogada.** No Docker, o gateway é removido. No Kubernetes, ele fica no Pod, recusando tudo, até a próxima recriação.
- **Gateway caído, no Kubernetes.** O Pod sai do Service, e a app deixa de responder até o kubelet religar o container. Já é assim com os outros containers auxiliares. Medido num cluster `kind`: cerca de 1,4 segundo fora na primeira queda e cerca de 16 segundos numa segunda logo em seguida. A espera do kubelet cresce a cada queda repetida, até 5 minutos: um gateway que cai sem parar (`CrashLoopBackOff`) deixa a app fora por minutos.
- **Imagem base.** Vale a referência em `APPAIFORGE_BASE_IMAGE`, cujo padrão muda ao atualizar o portal; reconstruir a imagem com a mesma tag não troca o gateway (para isso, recrie o sistema). No Docker, a imagem é obtida antes da troca: sem ela, o gateway em execução continua e o log do portal avisa. A exceção é o gateway de uma versão anterior ao ADR 0039: uma mudança pedida, como revogar, o remove antes de procurar a imagem.
- **CA extra.** O arquivo é PEM, em UTF-8, com um ou mais blocos `-----BEGIN CERTIFICATE-----`. Só esses blocos vão para o gateway: comentários e outros conteúdos são ignorados. Juntos, eles podem ter até 120.000 bytes. Não aponte para um pacote completo de CAs: as públicas já vêm no gateway.
- **CA extra que não serve.** Vale para arquivo ilegível, fora de UTF-8, sem certificado, com um certificado inválido ou cortado, ou acima do limite. O gateway em execução segue com a CA que tem, e o log do portal avisa com o motivo; um gateway criado nesse intervalo confia só nas CAs públicas e é trocado quando o arquivo for corrigido. Se a CA do gateway em execução também for inválida, ele é trocado por um sem ela. Um arquivo vazio vale como não ter CA extra.
- **Relógios.** Se o relógio do host dos gateways divergir do relógio do portal em mais de 60 segundos, o portal recusa os pedidos e as chamadas param na hora, com 503 para a app. O log do container (`docker logs appaiforge-sys-<slug>-apigw` ou `kubectl -n <namespace dos sistemas> logs appaiforge-sys-<slug> -c apigateway`) mostra "o portal recusou este gateway". Mantenha os dois sincronizados por NTP.
- **Portal fora do ar.** O gateway segue com o que tem em memória por até 15 minutos desde a última conferência; depois responde 503. Um gateway que reinicie nesse intervalo, ou um alias ainda sem credencial buscada, responde 503 de imediato.
- **Depois de uma falha.** Quando a busca de uma credencial falha, as chamadas podem ser recusadas por até 5 segundos depois de o portal voltar.

### Destinos internos

Por padrão, uma API externa só pode apontar para um endereço `https` público. Para usar um serviço da rede interna, como um LiteLLM no cluster, quem instala o portal declara o destino. Só os declarados podem ser `http` ou, sem `API_GATEWAY_ALLOW_PRIVATE_DESTINATIONS`, ficar em rede privada. Vale nos dois drivers:

- **Helm:** `apiGateway.internalDestinations`, uma lista em YAML.
- **Compose:** `APPAIFORGE_API_GATEWAY_INTERNAL_DESTINATIONS`, a mesma lista em JSON, numa linha só.

Exemplo com um LiteLLM no namespace `ia`, cujo Service escuta na porta 80 e o Pod na 4000:

```yaml
apiGateway:
  internalDestinations:
    - scheme: http
      host: litellm.ia.svc.cluster.local
      port: 80
      namespace: ia
      podLabels:
        app.kubernetes.io/name: litellm
      podPort: 4000
```

Depois do `helm upgrade`, um admin cadastra o segredo em **Administração → Segredos externos** com o destino `http://litellm.ia.svc.cluster.local`, o cabeçalho `Authorization`, o prefixo `Bearer ` e a chave do LiteLLM, e o autoriza para o sistema. Confira os rótulos do Pod com `kubectl -n ia get pods --show-labels`. Se o namespace do LiteLLM tem `NetworkPolicy` de entrada, ela também precisa aceitar os Pods dos sistemas.

| Campo | O quê |
|---|---|
| `host` | nome sem acentos ou IP completo, sem esquema, porta nem caminho (obrigatório). Formas abreviadas de IP, como `127.1`, são recusadas |
| `port` | porta do endereço cadastrado; num serviço do cluster, a do Service (obrigatório) |
| `scheme` | `https` (padrão) ou `http` |
| `namespace` e `podLabels` | os Pods que a política de rede libera. Só valem juntos, e no formato do Kubernetes: `namespace` com até 63 letras minúsculas, números e `-`; rótulos com nome e valor de até 63 letras, números, `-`, `_` e `.`, e prefixo opcional no nome (`app.kubernetes.io/name`) |
| `podPort` | porta do Pod, quando difere da do Service. A política de rede vê a do Pod, e é esta que ela libera. Sem ela, vale `port` |
| `cidrs` | faixas de IP que a política de rede libera, para um destino fora do cluster |

- **O endereço casa por esquema, host e porta exatos.** O caminho é livre: `http://litellm.ia.svc.cluster.local/v1` também é aceito. Outra porta do mesmo host, não.
- **No Docker**, `namespace`, `podLabels`, `podPort` e `cidrs` são conferidos, mas não têm efeito.
- **Lista inválida impede o portal de subir.** O log diz o item e o campo, por exemplo `APPAIFORGE_API_GATEWAY_INTERNAL_DESTINATIONS[0].port: informe um número de 1 a 65535`. Os itens contam a partir do zero. Um campo repetido no mesmo item também é erro.
- **Loopback, link-local e metadados de nuvem são recusados sempre**, no cadastro, no `host` e pelo gateway. Vale também para o IPv4 embutido num IPv6 (`::ffff:0:0/96`, `64:ff9b::/96`, `2002::/16` e `::/96`): `https://[64:ff9b::a9fe:a9fe]` é `169.254.169.254`. O NAT64 local, `64:ff9b:1::/48`, é recusado inteiro, porque nele não dá para saber qual é o IPv4.
- **`cidrs` recusa qualquer faixa que toque esses endereços**, embutidos em IPv6 ou não. Por isso `100.64.0.0/10`, `fd00::/8`, `64:ff9b::/96` e `2002::/16` inteiras são recusadas: declare só as subfaixas que usa.
- **Sem Pods nem faixas, vale a regra geral de saída** do Kubernetes: `podPort` (ou `port`, sem ela) é liberada para qualquer endereço IPv4 fora de `networkPolicy.egressExceptCidrs`. Declare os Pods ou `cidrs` se o destino está numa dessas faixas negadas ou para não abrir a porta a outros endereços.
- **O sistema precisa estar com o acesso à internet ligado**, mesmo para um destino interno: desligado, o gateway recusa todas as chamadas.
- **Em `http`, a credencial atravessa a rede em claro.** Prefira `https` quando o serviço oferecer; para um certificado de CA própria, use `apiGateway.extraCa` (`APPAIFORGE_API_GATEWAY_EXTRA_CA_FILE`).
- **A app alcança o destino direto, sem a credencial.** A política de rede vale para o Pod inteiro. Um serviço que responda sem autenticação fica aberto às apps que o usam.
- **Tirar um destino da lista não é um jeito de cortar o acesso.** Para cortar, desative, revogue ou exclua a API. Com a API ainda ativa, o efeito de sair da lista depende do destino, a partir de 5 segundos depois de o portal voltar:
  - `http`: o gateway recusa as chamadas, e no Kubernetes a porta é fechada na reconciliação;
  - `https` em rede privada, sem `API_GATEWAY_ALLOW_PRIVATE_DESTINATIONS`: o gateway recusa as chamadas, mas no Kubernetes a porta continua liberada pela regra geral de saída;
  - `https` público, ou em rede privada com essa opção ligada: volta a ser um destino comum e **continua recebendo a credencial**.

## Trocar a chave mestra

`APPAIFORGE_SECRET_KEY` é a chave mestra: dela saem a chave que cifra os segredos do banco (senhas de conexão, chaves de provedor de LLM, segredos externos, chave e token do repositório, segredo do webhook, tokens do IdP), a que assina o token de inferência dos sistemas e as chaves dos gateways de saída. Cada uso tem chave própria, derivada da mestra.

O portal aceita a chave atual e chaves anteriores (`APPAIFORGE_SECRET_KEY_PREVIOUS`). A atual cifra e assina; as anteriores só leem. Por isso a troca não perde dados nem derruba agentes, desde que siga esta ordem:

1. **Faça backup do banco** ([seção 6](#6-backup)).
2. **Gere a chave nova e mova a atual para as anteriores.** O valor que estava em `APPAIFORGE_SECRET_KEY` vai para `APPAIFORGE_SECRET_KEY_PREVIOUS`, e a chave nova (`openssl rand -hex 32`) entra em `APPAIFORGE_SECRET_KEY`.
   - **Compose:** edite `deploy/production.env` e recrie o portal com `docker compose -f deploy/docker-compose.production.yml --env-file deploy/production.env up -d`.
   - **Helm:** atualize o Secret externo com `secretKey` (nova) e `secretKeyPrevious` (a de antes) e reinicie o portal com `kubectl -n <namespace> rollout restart deployment/<Deployment do portal>`.
     Com o broker de inferência do chart, reinicie junto o Deployment `<fullname>-broker`: com a chave antiga, ele recusa os tokens novos.
   - No compose de desenvolvimento, o broker lê as mesmas variáveis: recrie o broker junto.

   A partir daqui tudo o que existia é lido pela chave anterior e tudo o que é gravado usa a nova.
3. **Recifre os segredos.** Primeiro a simulação, depois de verdade:

   ```bash
   docker compose -f deploy/docker-compose.production.yml --env-file deploy/production.env exec portal appaiforge reencrypt-secrets --dry-run
   ```

   ```bash
   docker compose -f deploy/docker-compose.production.yml --env-file deploy/production.env exec portal appaiforge reencrypt-secrets
   ```

   No Kubernetes, o mesmo comando com `kubectl -n <namespace> exec deploy/<Deployment do portal> -- appaiforge reencrypt-secrets`.

   O comando mostra, por tabela e coluna, quantos valores recifrou, quantos já estavam na chave atual e quantos são ilegíveis. Pode ser repetido à vontade: o que já está na chave atual não é tocado. Se houver ilegíveis, ele termina com erro e aponta onde estão (nunca o valor): são valores cifrados com uma chave que não está no chaveiro. Não remova nenhuma chave anterior antes de resolver. Se a chave certa for conhecida, acrescente-a a `APPAIFORGE_SECRET_KEY_PREVIOUS` e rode de novo; senão, cadastre o segredo outra vez pela tela.
4. **Recrie os containers dos sistemas com agente.** O token de inferência é entregue ao container na criação, então os que já rodavam continuam com o token da chave anterior, que vale enquanto ela estiver no chaveiro. Para cada sistema, use Ajustes técnicos → Modelo de LLM → "Revogar acesso de inferência" (emite o token novo e recria o container, interrompendo uma execução em andamento), ou remova o container ou o Pod e espere a reconciliação recriá-lo. Um portal de produção não tem agente: pule este passo.
5. **Remova a chave anterior.** Esvazie `APPAIFORGE_SECRET_KEY_PREVIOUS` e reinicie o portal (e o broker). Confira no log que nenhuma conexão ficou degradada com "credencial não decifra com a chave atual".

   Os gateways de saída não pedem passo próprio: com a chave anterior no chaveiro eles seguem atendidos, e ao removê-la a reconciliação troca os que ainda usam a chave antiga. No Docker, isso não recria os sistemas; no Kubernetes, recria o Pod, salvo o que já foi recriado depois da troca (passo 4). Entre o reinício do portal e a troca, as chamadas a APIs externas desses gateways respondem 503.

**Voltar atrás** em qualquer ponto: ponha a chave de antes em `APPAIFORGE_SECRET_KEY` e a nova em `APPAIFORGE_SECRET_KEY_PREVIOUS`. Nenhum passo apaga dado.

**Se a chave vazou**, os passos são os mesmos, sem intervalo entre eles: enquanto a chave vazada estiver nas anteriores, um token de inferência forjado com ela ainda é aceito, assim como uma chave de gateway derivada dela. Troque também, na origem, os segredos que ela protegia (senhas dos bancos, chaves dos provedores de LLM, tokens do GitLab, segredos externos): recifrar não desfaz uma cópia que já foi lida.

**Se a chave foi trocada sem este procedimento** e segredos ficaram ilegíveis, nada foi perdido: ponha a chave de antes em `APPAIFORGE_SECRET_KEY_PREVIOUS`, reinicie e siga do passo 3.

### Encerrar o esquema antigo de chave

As versões até a 1.18 cifravam os segredos e assinavam o token de inferência com a chave mestra sem derivação por uso. Ao atualizar, nada precisa ser feito: o portal continua lendo o que essas versões gravaram e aceitando os tokens que elas entregaram, e passa a gravar e emitir só no esquema novo.

Para deixar de aceitar o esquema antigo:

1. Rode `appaiforge reencrypt-secrets` (passo 3 acima) até não haver nada a recifrar nem ilegíveis.
2. Recrie os containers dos sistemas com agente (passo 4 acima).
3. Defina `APPAIFORGE_SECRET_KEY_ACCEPT_LEGACY=false` (no chart, `portal.secretKeyAcceptLegacy=false`) e reinicie portal e broker.

Depois de recifrar, a versão anterior do portal não lê mais os segredos: voltar para ela passa a exigir o backup do banco feito antes. Só recifre quando não pretender mais voltar de versão.

## Observabilidade (Elastic APM)

Portal e broker exportam traços, métricas e logs por OTLP sempre para o Collector, nunca direto para um backend ([ADR 0025](adr/0025-telemetria-otel-agnostica-de-backend.md), [ADR 0033](adr/0033-auto-instrumentacao-do-portal-e-elastic-apm.md)). Sem as variáveis `APPAIFORGE_OTEL_*`, nada é exportado e nada muda. Variáveis em [configuração](configuracao.md).

**Elastic de exemplo do compose** (Elasticsearch, Kibana e APM Server 9.5.6, sem security). Defina os endpoints, no shell ou no `.env` ao lado do `docker-compose.yml`, e suba o perfil:

```bash
export APPAIFORGE_OTEL_TRACES_ENDPOINT=http://otel-collector:4318/v1/traces
export APPAIFORGE_OTEL_LOGS_ENDPOINT=http://otel-collector:4318/v1/logs
export APPAIFORGE_OTEL_METRICS_ENDPOINT=http://otel-collector:4318/v1/metrics
docker compose --profile observability-elastic up -d
```

O Kibana fica em `http://localhost:5601`, em Observability → APM: `appaiforge-portal` e `appaiforge-broker` aparecem como serviços. Para separar ambientes na mesma instância, defina também `OTEL_RESOURCE_ATTRIBUTES=deployment.environment=<nome>`.

**Elastic próprio, fora do compose.** O caminho é um APM Server standalone na mesma versão do Elasticsearch, escutando em `0.0.0.0:8200` (Fleet exige o security do Elastic ligado). Suba só o Collector do perfil, apontando para ele, e recrie portal e broker com os endpoints acima:

```bash
APM_SERVER_ENDPOINT=<host-do-apm-server>:8200 docker compose --profile observability-elastic up -d --no-deps otel-collector-elastic
docker compose up -d portal broker
```

O Collector repassa ao APM Server sem token nem TLS: serve para um Elastic de teste. Um Elastic de produção, com security, entra pela change do chart.

**Vindo do perfil com Elastic 8.15.3.** O Elasticsearch 9.5.6 não abre o volume criado pelo 8.15 (a atualização oficial passa pelo 8.19). São dados de exemplo: apague o volume antes de subir de novo.

```bash
docker compose --profile observability-elastic down
docker volume ls --format '{{.Name}}' | grep elasticsearchdata
docker volume rm <nome-listado-acima>
```

**Cada app como um serviço (borda).** Com um perfil de observabilidade de pé, ligue o tracing do Traefik e recrie o `traefik`:

```bash
APPAIFORGE_TRAEFIK_CONFIG=traefik-otel.yml docker compose up -d traefik
```

Cada pedido a `/apps/<slug>` vira uma transação no serviço de nome igual ao slug, com o caminho dentro da app e identificadores trocados por `{id}` (ex.: `GET /clientes/{id}` no serviço `crm`). Os assets e o websocket da interface ficam de fora, e a query string é removida no Collector ([ADR 0035](adr/0035-borda-das-apps-como-servicos-no-apm.md)). No Kubernetes, o mesmo vale com o tracing do Traefik ligado no chart.

**O que não aparece no APM:** as ações da interface (cliques, formulários) chegam pelo websocket do NiceGUI e não geram transação; o health check e os arquivos estáticos da UI ficam de fora de propósito. A query string das URLs nunca sai do processo.

## Publicar uma release

O portal, o chart e as imagens padrão dos sistemas levam uma versão só, a do `version` em `portal/pyproject.toml`. O `__version__` do portal vem do pacote instalado, e as imagens padrão (`appaiforge/base:<versão>` e `appaiforge/claude-code:<versão>`) seguem essa versão. O teste `portal/tests/unit/test_version_alignment.py` aponta qualquer cópia que tenha ficado para trás.

1. Na branch da release, suba o `version` do `pyproject.toml` e rode `cd portal && uv lock`.
2. Rode `uv run pytest tests/unit/test_version_alignment.py`. Ele lista o que falta trocar:
   - `version` e `appVersion` do `Chart.yaml`;
   - `image.tag` de `values.yaml` e de `values-production.yaml`;
   - os comandos e as tabelas dos docs.
3. Abra a PR, espere a CI ficar verde no último commit e faça o merge.
4. Publique a release no merge commit: `gh release create v<versão> --target <merge commit> --notes-file <notas>`.

   Se as imagens dos sistemas mudaram de tag, as notas dizem como reconstruí-las (passo 3 de [Atualizar o portal](#5-atualizar-o-portal)).
5. A release publicada dispara o job `publicar` da CI, que envia as três imagens ao GHCR, e depois o job `publicar-chart`, que envia o chart. Confira em *Actions* e em *Packages* do repositório.

### Imagens e chart no GitHub Container Registry

Cada release publica as imagens com as tags `<versão>` e `latest`:
- `ghcr.io/alanyoshida/appaiforge/portal` (portal e broker);
- `ghcr.io/alanyoshida/appaiforge/base`;
- `ghcr.io/alanyoshida/appaiforge/claude-code`.

E publica o chart como OCI em `oci://ghcr.io/alanyoshida/appaiforge/charts/appaiforge-portal`, só com a tag `<versão>`.

A publicação das imagens só acontece se os testes, as specs, o chart e a busca de segredos passarem, e se a versão da tag for igual à do `pyproject.toml`. Antes do envio, cada imagem passa pela checagem de segredos ([Segurança](seguranca.md#nenhum-segredo-nas-imagens)).

O chart sai depois das três imagens e só se a versão do `Chart.yaml` for igual à da tag. No pacote publicado, a imagem do portal e as dos sistemas apontam para as imagens da mesma release no GHCR. O chart do repositório continua com os nomes locais. Uma imagem que você definir nos valores prevalece.

Branches e PRs só constroem e checam, sem publicar. O job `chart` empacota o chart como na release, sem enviar.

- **Release antiga, de antes da CI ou do chart no GHCR:** dispare a publicação a partir da `main`, com `gh workflow run ci.yml --ref main -f tag=v1.11.0`. Ela reenvia as imagens e o chart da release. O código da imagem e o chart vêm da tag. Os scripts e as configurações de checagem vêm da `main`.
- **Visibilidade dos pacotes:** um pacote novo no GHCR pode nascer privado. O do chart (`appaiforge/charts/appaiforge-portal`) já saiu público na primeira publicação, na v1.17.0, ligado ao repositório pelo `sources` do `Chart.yaml`. Se algum pacote estiver privado e você quiser puxar sem login, abra-o em *Packages*, depois *Package settings*, e mude a visibilidade para pública. Com pacotes privados, faça `docker login ghcr.io` (imagens) e `helm registry login ghcr.io` (chart) com um token que tenha `read:packages`.
- **Usar as imagens do GHCR.** Os padrões do portal e do chart do repositório continuam com os nomes locais (`appaiforge/<nome>:<versão>`). Para usar as do GHCR:
  - **compose:** `APPAIFORGE_BASE_IMAGE=ghcr.io/alanyoshida/appaiforge/base:<versão>` e `APPAIFORGE_CLAUDE_CODE_IMAGE=ghcr.io/alanyoshida/appaiforge/claude-code:<versão>`. Ou puxe e dê o nome local:
    ```bash
    docker pull ghcr.io/alanyoshida/appaiforge/base:<versão>
    docker tag ghcr.io/alanyoshida/appaiforge/base:<versão> appaiforge/base:<versão>
    ```
  - **chart do GHCR:** já usa as imagens do GHCR, sem `--set`. Com os pacotes privados, use `imagePullSecrets` e `portal.systemImagePullSecrets`.
  - **chart do checkout:** `--set image.repository=ghcr.io/alanyoshida/appaiforge/portal`, `--set portal.baseImage=ghcr.io/alanyoshida/appaiforge/base:<versão>` e `--set portal.claudeCodeImage=ghcr.io/alanyoshida/appaiforge/claude-code:<versão>`. Com os pacotes privados, use também `imagePullSecrets` e `portal.systemImagePullSecrets`.
