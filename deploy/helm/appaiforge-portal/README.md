# appaiforge-portal (Helm chart)

Instala o portal AIDB e seu Postgres operacional dentro de um cluster Kubernetes, sob o
**driver de provisionamento Kubernetes** (capability `container-driver-kubernetes`) — equivalente
em Helm aos três manifests que antes eram aplicados manualmente em
[`openspec/changes/archive/2026-11-14-deploy-portal-in-cluster/`](../../../openspec/changes/archive/2026-11-14-deploy-portal-in-cluster)
(mantidos lá só como histórico da decisão, não mais a forma recomendada de instalar).

Só faz sentido quando o driver ativo é `kubernetes`. O `docker-compose` de produção (driver
Docker, `deploy/docker-compose.yml`) não tem nenhuma relação com este chart.

> Como o cluster `kind` de validação em si, este chart é para **validação local** — nunca testado
> contra um cluster gerenciado real (EKS/GKE/AKS). Ver `docs/roadmap-confinamento-do-agente.md`,
> etapa 8.

## Chart publicado no GHCR

Cada release publica este chart como OCI em `oci://ghcr.io/alanyoshida/appaiforge/charts/appaiforge-portal`, na versão da release. No pacote publicado,
a imagem do portal e as dos sistemas apontam para as imagens da mesma release no GHCR
(`ghcr.io/alanyoshida/appaiforge/{portal,base,claude-code}:<versão>`), então quem não constrói as
imagens instala e atualiza sem checkout e sem `--set` de imagem:

```bash
helm upgrade --install aidb-prod oci://ghcr.io/alanyoshida/appaiforge/charts/appaiforge-portal --version <versão> \
  -n aidb-prod -f values-production.yaml
```

- Para ver os valores do pacote: `helm show values oci://ghcr.io/alanyoshida/appaiforge/charts/appaiforge-portal --version <versão>`. O
  `values-production.yaml` do pacote já aponta para o GHCR; pegue-o com
  `helm pull oci://ghcr.io/alanyoshida/appaiforge/charts/appaiforge-portal --version <versão> --untar`.
- Uma cópia do `values-production.yaml` **deste repositório** traz `image.repository:
  appaiforge/portal`, que prevalece sobre o padrão do pacote. Apague essa linha se partir dela.
- Para atualizar, troque `--version` e leia as notas da release antes.
- Para usar com um Argo CD (repositório OCI, `Application` e CRDs), veja
  [Argo CD em `docs/operacao.md`](../../../docs/operacao.md#8-argo-cd).

As seções abaixo usam o chart pela pasta, como no `kind` de validação local.

## Pré-requisitos

- Um cluster Kubernetes. O chart instala o Traefik como subchart (`traefik.enabled=true`, padrão),
  com os CRDs dele e os da Gateway API (canal standard, v1.6.3). Num cluster que já tem um Traefik,
  desligue o subchart (`traefik.enabled=false`); no modo `gateway`, informe então o `Gateway` dele
  em `gateway.existing`. Ver [Roteamento](#roteamento).
- A imagem do portal construída e carregada no cluster (no `kind`, via `kind load docker-image`,
  igual às imagens dos sistemas):

  ```bash
  docker build -f deploy/portal.Dockerfile -t appaiforge/portal:1.22.0 .
  kind load docker-image appaiforge/portal:1.22.0 --name appaiforge-dev
  ```

## Instalar

```bash
helm install appaiforge-portal deploy/helm/appaiforge-portal \
  --namespace appaiforge --create-namespace \
  --kube-context kind-appaiforge-dev
```

A saída do `helm install` (ou `helm status appaiforge-portal -n appaiforge`) traz os próximos
passos: como confirmar que o portal respondeu (`/api/health`), como acessá-lo (`kubectl
port-forward`, já que por padrão este chart não cria rota para o próprio portal) e a credencial do
admin semeado em dev.

## Valores principais

| Valor | Default | O quê |
|---|---|---|
| `image.repository` / `image.tag` | `appaiforge/portal` / `1.22.0` (chart do GHCR: `ghcr.io/alanyoshida/appaiforge/portal`) | imagem do portal |
| `resources` | pedido de 100m de CPU e 256Mi; limite de 2Gi de memória, sem limite de CPU | recursos do portal; `postgres`, observabilidade e Traefik têm os seus, também com padrão |
| `portal.harnessMode` | `fake` | `fake` = sem LLM real (dev/E2E); `opencode` = chat real |
| `portal.baseImage` | `appaiforge/base:1.22.0` (padrão do portal; chart do GHCR: `ghcr.io/alanyoshida/appaiforge/base:<versão>`) | imagem dos Pods de sistema |
| `portal.claudeCodeImage` | `appaiforge/claude-code:1.22.0` (padrão do portal; chart do GHCR: `ghcr.io/alanyoshida/appaiforge/claude-code:<versão>`) | imagem dos sistemas com o perfil de agente `claude-code` |
| `portal.systemImagePullSecrets` | `[]` | Secrets de pull dos Pods de sistema (registro privado), criados no namespace dos sistemas |
| `portal.systemsNamespace` | namespace da release | onde o driver provisiona os Pods de sistema; a Role do portal é criada nele, e um namespace diferente do da release precisa existir antes do `helm install` |
| `portal.seedDemoAdmin` | `true` | semeia `admin@appaiforge.local` com senha aleatória, que sai uma vez no log do portal (nunca em produção) |
| `portal.dbGate.mode` | `enforce` | `enforce` recusa bloqueada/confirmável na hora; `shadow` só audita |
| `rbac.clusterScoped` | `true` | concede o `ClusterRole` de `namespaces` (get/create) usado por `ensure_ready()`; desligue para criar o namespace dos sistemas manualmente e não conceder isso ao `ServiceAccount` do portal |
| `secrets.existingSecret` | `""` | nome de um `Secret` já criado fora do Helm (chaves `secretKey`, `dbGateProxyServiceToken`, `postgresPassword`) — use em produção em vez dos defaults de dev em `secrets.*` |
| `secrets.secretKey` / `.dbGateProxyServiceToken` / `.postgresPassword` | `""` | vazio: o chart gera um valor aleatório na instalação e o mantém nos upgrades, lendo o `Secret` do cluster. Com `helm template` ou Argo CD o valor mudaria a cada renderização: use `existingSecret` ou informe os valores |
| `secrets.secretKeyPrevious` | `""` | chaves mestras anteriores, separadas por vírgula, durante uma troca de `secretKey` (com `existingSecret`, a chave opcional `secretKeyPrevious` do Secret externo) — ver [Trocar a chave mestra](../../../docs/operacao.md#trocar-a-chave-mestra) |
| `portal.secretKeyAcceptLegacy` | `true` | aceita ler segredos e tokens de inferência do esquema de chave das versões até a 1.18; `false` depois de recifrar e de os Pods de sistema terem sido recriados |
| `portal.installationRole` | `development` | `production` só aceita sistemas só implantação; exige `portal.seedDemoAdmin=false` e `secrets.existingSecret` (o chart recusa renderizar sem eles) |
| `auth.allowInsecurePublicUrl` | `false` | **só para testes**: libera `portal.installationRole=production` com `auth.publicBaseUrl` em http; o cookie de sessão sai sem `Secure` |
| `portal.webhookBaseUrl` | `""` | endereço do portal como o GitLab o vê, mostrado em Ajustes técnicos → Repositório e implantação automática para o webhook (vazio = `auth.publicBaseUrl`) |
| `portal.deploy.pollInterval` / `.healthTimeout` / `.healthInterval` | `60` / `90` / `2` | consulta de tags novas e checagens de saúde da implantação (só com papel `production`) |
| `portal.migrateOnStart` | `false` | initContainer com `alembic upgrade head` antes de cada subida do portal; ligue numa instalação nova (não num banco criado antes sem Alembic) |
| `routing.mode` | `ingressroute` | modo de roteamento de `/apps/<slug>` e da rota do portal: `ingressroute` (IngressRoute + Middleware do Traefik, como antes) ou `gateway` (HTTPRoute da Gateway API). Transitório: ver [Roteamento](#roteamento) |
| `traefik.enabled` | `true` | instala o Traefik como subchart (`traefik/traefik` 42.3.2), com os providers de CRDs e de Gateway API e o `GatewayClass` `traefik`; os demais valores de `traefik.*` vão para o chart dele |
| `gateway.listenerPorts.web` / `.websecure` | `8000` / `8443` | portas dos listeners do `Gateway` deste chart (modo `gateway` com `traefik.enabled`); têm de ser as portas dos entrypoints do Traefik (`traefik.ports.*.port`) |
| `gateway.existing.name` / `.namespace` | `""` / `""` | `Gateway` já existente, obrigatório no modo `gateway` com `traefik.enabled=false` |
| `portalRoute.enabled` / `.host` / `.entryPoints` / `.tlsSecretName` | `false` / `""` / `[web]` / `""` | rota do próprio portal, necessária para o webhook do GitLab. Modo `ingressroute`: `IngressRoute` com prioridade 1, `entryPoints` e `tls.secretName`. Modo `gateway`: `HTTPRoute` no `Gateway`, com o TLS no listener HTTPS do `Gateway` deste chart. Nos dois, as rotas `/apps/<slug>` continuam ganhando |
| `networkPolicy.enabled` | `true` | isolamento de rede: o portal cria uma `NetworkPolicy` por sistema e o chart cria a que nega tudo a Pods de sistema sem política e a do Postgres do portal. Um portal de produção não aceita `false`. Ver [Isolamento de rede](#isolamento-de-rede) |
| `networkPolicy.ingressController.namespace` / `.podLabels` / `.cidrs` | namespace da release / `app.kubernetes.io/name: traefik` / `[]` | controlador de entrada liberado na porta da app de cada sistema; com `traefik.enabled=false` e namespace vazio, casa em qualquer namespace pelos rótulos; `cidrs` é para um controlador com `hostNetwork` |
| `networkPolicy.dns.namespace` / `.podLabels` / `.cidrs` | `kube-system` / `k8s-app: kube-dns` / `[]` | DNS do cluster, único destino UDP dos sistemas; `cidrs` é para o NodeLocal DNSCache |
| `networkPolicy.egressExceptCidrs` | `[169.254.0.0/16]` | faixas negadas na saída TCP dos sistemas |
| `apiGateway.internalDestinations` | `[]` | destinos da rede interna que uma API externa pode usar, mesmo em `http`. Ver [Gateway de saída](#gateway-de-saída) |
| `apiGateway.allowPrivateDestinations` | `false` | aceita qualquer destino `https` em rede privada, sem declarar um a um; prefira a lista |
| `apiGateway.extraCa.configMapName` / `.key` | `""` / `ca.crt` | ConfigMap, criado por fora no namespace da release, com a CA adicional confiada pelo gateway |
| `postgres.persistence.size` / `.storageClassName` | `1Gi` / default da classe do cluster | PVC do Postgres do portal (sempre criado — a spec `container-driver-kubernetes` exige persistência dos dados operacionais) |

Veja [`values.yaml`](values.yaml) para a lista completa, comentada.

## Portal de produção

Um portal de produção só serve sistemas só implantação (sem agente, sem chat, sem credencial de
LLM). O exemplo [`values-production.yaml`](values-production.yaml) liga o papel `production`,
desliga o admin de demonstração, lê os segredos de um `Secret` criado fora do Helm e liga a rota
do portal. Instale cada portal no seu próprio namespace. Por padrão, os Pods de sistema ficam
no namespace da release; para separá-los, defina `portal.systemsNamespace` com um namespace
criado antes do `helm install`. A Role do portal é criada no namespace dos sistemas. Dois portais
nunca devem usar o mesmo namespace de sistemas, porque disputariam os mesmos Pods.

```bash
kubectl create namespace aidb-prod
kubectl -n aidb-prod create secret generic aidb-prod-portal-secrets \
  --from-literal=secretKey="$(openssl rand -hex 32)" \
  --from-literal=dbGateProxyServiceToken="$(openssl rand -hex 32)" \
  --from-literal=postgresPassword="$(openssl rand -hex 16)" \
  --from-literal=breakglassPasswordHash='<saída de appaiforge hash-password>'
helm install aidb-prod deploy/helm/appaiforge-portal -n aidb-prod \
  -f deploy/helm/appaiforge-portal/values-production.yaml
```

Pelo chart publicado, o último comando vira `helm install aidb-prod oci://ghcr.io/alanyoshida/appaiforge/charts/appaiforge-portal --version <versão>
-n aidb-prod -f values-production.yaml`, com o `values-production.yaml` do pacote (ver
[Chart publicado no GHCR](#chart-publicado-no-ghcr)).

O passo a passo completo (primeiro acesso, GitLab, webhook, atualização e backup) está em
[`docs/operacao.md`](../../../docs/operacao.md#instalar-um-portal-de-produção).

## Roteamento

O Traefik atende as rotas nos dois modos; o que muda é o tipo de objeto. Nos dois, a autenticação
das apps é o mesmo `Middleware` `forwardAuth` do Traefik.

| | `ingressroute` (padrão) | `gateway` |
|---|---|---|
| rota de cada app | `IngressRoute` + `Middleware` `stripPrefix` | `HTTPRoute` com `ExtensionRef` (auth) e `URLRewrite` |
| rota do portal | `IngressRoute`, prioridade 1 | `HTTPRoute`; as rotas das apps levam o mesmo host |
| TLS do portal | `tls.secretName` na rota | listener HTTPS do `Gateway` |
| `Gateway` | nenhum | o deste chart, ou `gateway.existing` |

Os dois modos convivem só nesta versão: uma versão seguinte remove o `ingressroute` e passa o
padrão para `gateway`. Para trocar, `helm upgrade ... --set routing.mode=gateway`; logo
depois de subir, a reconciliação do portal republica as rotas dos sistemas no modo novo e apaga as
do outro, sem recriar os Pods. Voltar é o mesmo comando com `ingressroute`.

**Cluster que já tem Traefik instalado à parte** (como o piloto antes desta versão): dois Traefik
disputariam as mesmas portas. Desinstale o release antigo antes do `helm upgrade`, ou use
`traefik.enabled=false` — no modo `gateway`, com o provider `kubernetesGateway` ligado nesse
Traefik e `gateway.existing` apontando para um `Gateway` dele.

**CRDs**: o Helm instala os CRDs de `crds/` (os da Gateway API e os do Traefik) só no
`helm install` e nunca os atualiza nem remove. Ao atualizar com `helm upgrade` uma instalação de
antes do Traefik no chart, aplique-os antes (`kubectl apply --server-side -f
deploy/helm/appaiforge-portal/crds/`), ou o upgrade falha por falta do kind `GatewayClass`. Ao trocar a versão do Traefik, atualize-os à mão
(ver [`docs/operacao.md`](../../../docs/operacao.md)).

## Isolamento de rede

Com `networkPolicy.enabled=true` (padrão):

- o portal cria uma `NetworkPolicy` para cada sistema, antes do Pod, e a reaplica na reconciliação. A `Role` do portal ganha `create`, `update` e `delete` em `networkpolicies`, no namespace dos sistemas;
- o chart cria `<fullname>-systems-default-deny` no namespace dos sistemas, que nega entrada e saída a todo Pod com `appaiforge.managed=true`. A política de cada sistema soma as liberações dele;
- o chart cria `<fullname>-postgres`, que deixa só os Pods do portal chegarem à 5432 do Postgres.

Só tem efeito num cluster cujo CNI aplica `NetworkPolicy`. Num cluster que não aplica, os objetos são aceitos e nada é filtrado.

Ajustes comuns:

- **Traefik de fora do chart** (`traefik.enabled=false`): informe `networkPolicy.ingressController.namespace` e, se os rótulos dos Pods dele forem outros, `podLabels`.
- **Traefik com `hostNetwork`:** em `networkPolicy.ingressController.cidrs`, o endereço com que ele chega ao Pod. No `kind`, é o do nó na rede de Pods (o primeiro da faixa de Pods do nó, como `10.244.0.1/32`), não a faixa dos nós.
- **NodeLocal DNSCache:** o endereço dele em `networkPolicy.dns.cidrs`.
- **Negar o resto do cluster:** as faixas de Pods e de Services em `networkPolicy.egressExceptCidrs`, se nenhum banco ou proxy de pacotes dos sistemas ficar nelas.

Num `helm upgrade` de uma versão sem isto, as apps dos sistemas ficam inacessíveis entre o upgrade e a primeira reconciliação do portal novo, logo depois da subida.

Regras completas e o que continua aberto em [`docs/seguranca.md`](../../../docs/seguranca.md#isolamento-de-rede-dos-sistemas-no-cluster).

## Gateway de saída

Um sistema com API externa ligada ganha no Pod o container `apigateway`, que põe a credencial nas chamadas sem a app vê-la ([ADR 0040](../../../docs/adr/0040-gateway-de-saida-no-kubernetes.md)). Não há o que ligar no chart, nem permissão nova na `Role`. Os valores abaixo só são necessários para destinos da rede interna ou com CA própria.

**Destinos internos.** Um serviço do cluster, como um LiteLLM, só é aceito como destino se for declarado (ou, em `https`, com `apiGateway.allowPrivateDestinations`):

```yaml
apiGateway:
  internalDestinations:
    - scheme: http
      host: litellm.ia.svc.cluster.local
      port: 80            # a do Service, como no endereço cadastrado
      namespace: ia       # namespace e podLabels só valem juntos
      podLabels:
        app.kubernetes.io/name: litellm
      podPort: 4000       # a do Pod, quando difere da do Service
```

Para um destino fora do cluster, use `cidrs` no lugar de `namespace` e `podLabels`. Um item inválido impede o portal de subir, e o log diz qual é. Em `http` a credencial atravessa a rede em claro, e a app alcança o destino direto, sem a credencial. Tirar o destino da lista não corta o acesso de uma API ativa: um destino `https` pode continuar recebendo a credencial. Para cortar, desative, revogue ou exclua a API. Todos os campos e cuidados em [Destinos internos](../../../docs/operacao.md#destinos-internos).

**CA adicional.** Para uma API com certificado de CA corporativa:

```bash
kubectl -n aidb-prod create configmap ca-corporativa --from-file=ca.crt=ca-corporativa.pem
```

```bash
--set apiGateway.extraCa.configMapName=ca-corporativa
```

O ConfigMap precisa existir com a chave indicada: sem isso, o Pod do portal não sobe. Trocar o conteúdo dele não pede `helm upgrade`, mas recria os Pods de sistema com API ligada, na reconciliação seguinte à chegada do arquivo novo ao portal. Só os certificados em PEM são usados, até 120.000 bytes: não aponte para um pacote completo de CAs, porque as públicas já vêm no gateway. Com um arquivo inválido, os gateways seguem com a CA que têm, e o log do portal avisa.

**Quando o Pod do sistema é recriado** (o que reinicia o agente) e como voltar para uma versão anterior: [Driver Kubernetes](../../../docs/driver-kubernetes.md#apis-externas).

## Teardown

```bash
helm uninstall appaiforge-portal -n appaiforge
# o StatefulSet não apaga sozinho o PVC do Postgres:
kubectl -n appaiforge delete pvc -l app.kubernetes.io/instance=appaiforge-portal
```

## Observabilidade

Desligada por padrão (change `chart-observability-otel`, [ADR 0034](../../../docs/adr/0034-observabilidade-no-chart-kubernetes.md)). Ligada, o chart sobe um OTel Collector que recebe OTLP do portal e do Traefik e repassa traços, métricas e logs a um destino OTLP que já existe. O destino de referência é um APM Server do Elastic. O portal só conhece o Collector ([ADR 0025](../../../docs/adr/0025-telemetria-otel-agnostica-de-backend.md)).

```bash
helm upgrade aidb-prod deploy/helm/appaiforge-portal -n aidb-prod -f values-production.yaml \
  --set observability.enabled=true \
  --set observability.environment=producao \
  --set observability.exporter.endpoint=apm.exemplo.com:8200
```

| Valor | Padrão | O quê |
|---|---|---|
| `observability.enabled` | `false` | liga o Collector e as variáveis OTEL do portal |
| `observability.environment` | — | `deployment.environment` da telemetria |
| `observability.exporter.endpoint` | — | destino OTLP gRPC, ex.: `apm.exemplo.com:8200` (obrigatório com o Collector do chart) |
| `observability.exporter.insecure` | `false` | sem TLS, para um APM Server de teste |
| `observability.exporter.deltaMetrics` | `true` | converte métricas para delta antes de exportar (APM Server); desligue para um backend que espere cumulativo |
| `observability.exporter.existingSecret` | — | Secret do destino, lido só pelo Collector |
| `observability.exporter.token` / `authScheme` | `true` / `Bearer` | usa a chave `token` do Secret como `Authorization: <authScheme> <token>`; `ApiKey` para API key do Elastic |
| `observability.exporter.ca` | `false` | usa a chave `ca.crt` do Secret como CA do destino |
| `observability.collector.create` | `true` | `false` usa um Collector que já existe (`observability.collector.endpoint`, base OTLP/HTTP) |
| `observability.collector.config` | — | configuração completa do Collector, no lugar da gerada (outro backend ou outro pipeline) |
| `observability.kubeletstats.enabled` | `false` | CPU e memória dos Pods do portal e dos sistemas (ver abaixo) |

**O que o portal recebe.** Os três endpoints `APPAIFORGE_OTEL_*_ENDPOINT` apontando para o Collector, e `OTEL_RESOURCE_ATTRIBUTES` com `service.version` igual à tag da imagem, o ambiente, o Pod e o namespace.

**Credencial do destino.** Crie o Secret antes, no namespace da release, e ligue só as chaves que ele tem. Cada chave declarada precisa existir: sem ela, o Pod do Collector não sobe e o evento diz qual falta.

```bash
kubectl -n aidb-prod create secret generic apm-destino \
  --from-literal=token=<secret_token do APM Server> --from-file=ca.crt=ca-do-elastic.pem
```

```bash
--set observability.exporter.existingSecret=apm-destino --set observability.exporter.ca=true
```

**Traços e métricas do Traefik.** Ligue `traefik.tracing.otlp.enabled` e `traefik.tracing.otlp.http.enabled`, e o mesmo em `traefik.metrics.otlp`. O endpoint já vem apontando para o Collector com o `fullnameOverride` padrão. Com outro nome, ajuste `traefik.tracing.otlp.http.endpoint`: o chart recusa renderizar com um endereço que não seja o do Collector desta instalação. O Traefik mascara a query string nos traços. Cada pedido a `/apps/<slug>` vira uma transação no serviço de nome igual ao slug, o mesmo que o `kubeletstats` usa para os Pods do sistema ([ADR 0035](../../../docs/adr/0035-borda-das-apps-como-servicos-no-apm.md)).

**CPU e memória por sistema (`kubeletstats`).** `observability.kubeletstats.enabled=true` sobe um Collector por nó (DaemonSet), que lê o kubelet e manda ao Collector central. As métricas saem com `service.name` igual ao slug do sistema dono do Pod (`appaiforge-portal` no portal). Cria o único `ClusterRole` do chart fora dos namespaces, só com `get` em `nodes/stats` e `nodes`; a leitura de Pods fica em `Role` nos namespaces da release e dos sistemas. No `kind`, o kubelet usa certificado autoassinado: ligue `observability.kubeletstats.insecureSkipVerify`.

**Broker.** O do chart já manda traços e métricas ao Collector. Num broker implantado à parte, defina `APPAIFORGE_OTEL_TRACES_ENDPOINT` e `APPAIFORGE_OTEL_METRICS_ENDPOINT` com o Service do Collector (`http://<fullname>-otel-collector.<namespace>.svc.cluster.local:4318/v1/traces` e `.../v1/metrics`).

## Broker de inferência

Sem ele, a chave do provedor de LLM fica no ambiente do container do agente. Com ele, o agente tem só um token que não serve fora do broker ([ADR 0020](../../../docs/adr/0020-broker-de-inferencia-com-litellm.md)). Desligado por padrão.

```bash
helm upgrade aidb deploy/helm/appaiforge-portal -n aidb --reset-then-reuse-values --set inferenceBroker.enabled=true
```

Use `--reset-then-reuse-values` (Helm 3.14 ou mais novo) ou o seu arquivo de valores com `-f`. O `--reuse-values` não traz os valores novos do chart.

Sobem dois Deployments: o broker, com a imagem do portal, e o [LiteLLM](https://docs.litellm.ai/), que guarda as chaves e fala com os provedores. O LiteLLM ocupou cerca de 700 MB de memória no teste. Na primeira subida ele cria as próprias tabelas e leva um ou dois minutos; o portal envia as chaves quando ele fica pronto.

| Valor | Padrão | O quê |
|---|---|---|
| `inferenceBroker.enabled` | `false` | liga o broker |
| `inferenceBroker.resources` | 128Mi / 512Mi | recursos do broker |
| `inferenceBroker.litellm.create` | `true` | `false` usa um LiteLLM que já existe |
| `inferenceBroker.litellm.baseUrl` | — | endereço dele, obrigatório com `create=false` |
| `inferenceBroker.litellm.image.*` | o digest do compose | imagem; com `digest` vazio, vale a `tag` |
| `inferenceBroker.litellm.resources` | 768Mi / 2Gi | recursos do LiteLLM |

**Ligar ou desligar recria os Pods dos sistemas com agente**, na reconciliação. Ao desligar, a chave do provedor volta ao ambiente do agente.

**Tokens.** O chart gera os três e os guarda no Secret. Com `secrets.existingSecret`, inclua nele `inferenceBrokerServiceToken`, `litellmMasterKey` (começa com `sk-`) e, com o LiteLLM do chart, `litellmDbPassword` (só letras e números). O LiteLLM cifra as chaves dos provedores com a `litellmMasterKey`: se a trocar, reinicie também o LiteLLM, o broker e o portal, que reenvia as chaves.

**Rede.** Os sistemas com agente alcançam o broker, e só ele, mesmo com as faixas do cluster em `networkPolicy.egressExceptCidrs`. O LiteLLM só aceita o portal e o broker.

**Banco.** O LiteLLM do chart usa usuário e banco `litellm` no Postgres do portal e não lê o banco do portal. Desligar o broker não apaga esse banco. Para isso, o banco do portal deixa de aceitar conexão de qualquer usuário: se um outro, como o de backup, conecta nele, dê a permissão com `GRANT CONNECT ON DATABASE appaiforge TO <usuário>`. Não use `litellm` em `postgres.user` nem em `postgres.database`, e mantenha `postgres.image` no 15 ou mais novo.

**LiteLLM que já existe.** A `litellmMasterKey` é a chave mestra dele, e é obrigatória. Use um LiteLLM por portal: cada portal apaga os modelos `aidb:` que não conhece. Ele precisa de `store_model_in_db: true`, porque o portal cadastra os modelos pela API, e do callback de uso de [`deploy/litellm/custom_callbacks.py`](../../litellm/custom_callbacks.py), com `AIDB_USAGE_ENDPOINT` e `AIDB_USAGE_TOKEN`; sem o callback, o uso de tokens não aparece no portal. Para sistemas com Claude Code e um provedor do formato OpenAI, ligue nele também `litellm_settings.use_chat_completions_url_for_anthropic_messages`.

Não vale num portal de produção (`portal.installationRole=production`), que não roda agentes: o chart recusa a combinação.

## O que este chart não faz

- Não expõe o portal por padrão — só `port-forward`. Com `portalRoute.enabled=true` cria a rota
  dele no modo de roteamento escolhido (necessária num portal de produção, para usuários e para o
  webhook).
- Não atualiza os CRDs da Gateway API nem os do Traefik depois da primeira instalação (limitação do
  Helm; ver [Roteamento](#roteamento)).
- Não instala o backend de observabilidade (Elastic, Tempo, Prometheus): o Collector do chart
  repassa a um destino que já existe.
