# Driver Kubernetes (instalação alternativa, validação local)

← [README](../README.md)

O driver de provisionamento padrão é o Docker ([instalação principal](../README.md#instalação)). Existe também um **driver Kubernetes**
(`APPAIFORGE_PROVISIONING_DRIVER=kubernetes`, capability `container-driver-kubernetes`,
[roadmap etapa 8](roadmap-confinamento-do-agente.md)), que materializa cada sistema como um
Pod — hoje validado só contra um cluster `kind` local, nunca contra um cluster gerenciado real
(EKS/GKE/AKS).

Quando o driver ativo é Kubernetes, o próprio portal (e seu Postgres) também roda dentro do
cluster — instale os dois com o chart Helm em [`deploy/helm/appaiforge-portal/`](../deploy/helm/appaiforge-portal):

```bash
docker build -f deploy/portal.Dockerfile -t appaiforge/portal:1.21.0 .
kind load docker-image appaiforge/portal:1.21.0 --name appaiforge-dev   # nome do cluster kind de validação

helm install appaiforge-portal deploy/helm/appaiforge-portal \
  --namespace appaiforge --create-namespace \
  --kube-context kind-appaiforge-dev
```

Fora do `kind`, sem construir imagens, use o chart publicado a cada release em `oci://ghcr.io/alanyoshida/appaiforge/charts/appaiforge-portal`. Ele já
aponta para as imagens da mesma versão no GHCR: `helm upgrade --install <release> oci://ghcr.io/alanyoshida/appaiforge/charts/appaiforge-portal --version <versão>`.
Ver [Imagens e chart no GHCR](operacao.md#imagens-e-chart-no-github-container-registry) e, para um Argo CD,
[Argo CD](operacao.md#8-argo-cd).

O chart instala o Traefik como subchart (`traefik.enabled=true`, padrão), com os CRDs dele e os da
Gateway API. Num cluster que já tem um Traefik, desligue o subchart — ver [Roteamento](#roteamento).
No `kind` de validação, o Traefik roda com `hostNetwork` (ver `deploy/pilot-k8s/`) e precisa de
`deployment.dnsPolicy: ClusterFirstWithHostNet`: sem isso, não resolve o DNS do Service do portal,
que o `forwardAuth` de cada rota `/apps/{slug}` chama ([ADR 0027](adr/0027-sso-oidc-e-identidade-das-apps-por-forwardauth.md)
— sintoma: as apps respondem 500 e o log do Traefik mostra `lookup … server misbehaving`). Ele também
usa rollout `maxSurge: 0`, porque num nó só o pod novo não agenda enquanto o antigo segura as portas
80/443.

Atualizar um portal já instalado que tenha schema criado sem Alembic (sem `alembic_version`): carimbe
a revisão anterior e aplique as novas antes de reiniciar, num pod avulso com a imagem nova —
`alembic stamp b4c5d6e7f8a9 && alembic upgrade head` em `/app/portal`. Detalhes de valores, teardown e o que o chart não cobre (broker de
inferência) ficam no [README do chart](../deploy/helm/appaiforge-portal/README.md). Os
manifests antigos, aplicados manualmente com `kubectl apply`, continuam em
`openspec/changes/archive/2026-11-14-deploy-portal-in-cluster/` só como histórico da decisão — o
chart é a forma recomendada de instalar hoje.

**Observabilidade.** Desligada por padrão. Com `observability.enabled=true`, o chart sobe um OTel Collector que recebe traços, métricas e logs do portal e do Traefik e repassa a um destino OTLP externo, como um APM Server do Elastic. Opcionalmente, também coleta CPU e memória dos Pods de cada sistema pelo kubelet. Valores, credencial do destino e permissões em [Observabilidade, no README do chart](../deploy/helm/appaiforge-portal/README.md#observabilidade) e na [ADR 0034](adr/0034-observabilidade-no-chart-kubernetes.md).

## Composição do pod de cada sistema

| Container | Para quê | Monta |
|---|---|---|
| `agent` | supervisor, agente e app gerada | workspace (`/workspace`), config do agente |
| `dbgate` | proxy de gate de banco (só com conexão cadastrada) | — |
| `httpsproxy` | proxy HTTP(S) de saída | — |
| `apigateway` | gateway de saída para APIs externas (só com API ligada) | — |
| `git` | onde o portal executa git, por `exec` | workspace (`/workspace`) e repositório (`/gitdir`) |

Cada sistema tem dois PVCs: `appaiforge-sys-<slug>-workspace` (árvore de trabalho) e
`appaiforge-sys-<slug>-gitdir` (repositório git, 1 GiB). O container `agent` **não** monta o PVC do
repositório: o histórico de checkpoints fica fora do alcance do agente, e o git do portal nunca roda
no container dele ([segurança](seguranca.md#repositório-git-do-sistema-fora-do-workspace)). O
container `git` usa a imagem base, fica ocioso (`sleep infinity`) e tem a mesma identidade e as
mesmas restrições do `agent`, para os arquivos que uma restauração escreve continuarem do agente.

Pods criados antes do container `git` são recriados pela reconciliação na primeira passada depois
da atualização do portal (a reconciliação roda em segundo plano logo depois da subida e a cada
`APPAIFORGE_RECONCILE_INTERVAL` segundos, ver [configuração](configuracao.md); o mesmo vale para um
Pod removido por fora ou com imagem ou Secrets de pull diferentes da configuração); workspace e histórico ficam nos PVCs e sobrevivem à recriação. Até lá, uma
operação de checkpoint nesse sistema falha com a mensagem "não tem o container 'git'". Arquivar um
sistema preserva os dois PVCs; a exclusão definitiva remove os dois (o `Role` do chart precisa do
verbo `delete` em `persistentvolumeclaims`).

## APIs externas

O gateway de saída para [segredos externos](seguranca.md#gateway-de-saída-para-segredos-externos) é o
container `apigateway` do Pod do sistema, presente quando há API ligada
([ADR 0040](adr/0040-gateway-de-saida-no-kubernetes.md)). A chave dele fica no Secret do sistema, e só ele a
recebe.

O spec de um Pod é imutável. Por isso algumas mudanças recriam o Pod, o que reinicia a app e o agente:

| Mudança | Recria o Pod? |
|---|---|
| ligar ou desligar uma API | sim |
| mudar o acesso à internet, o modo restrito ou a lista de domínios | não; vale em segundos |
| trocar valor, destino ou limite; revogar ou excluir | não; vale em até 5 segundos |
| mudar `apiGateway.internalDestinations` | não; o portal reinicia e reaplica a política de rede |
| mudar `apiGateway.allowPrivateDestinations`, o conteúdo da CA adicional, o endereço interno do portal ou a imagem base | sim, na reconciliação, só os Pods com API ligada (a imagem base recria todos) |
| retirar do chaveiro a chave mestra anterior ([troca da chave mestra](operacao.md#trocar-a-chave-mestra)) | sim, na reconciliação, os Pods com API ligada cujo gateway ainda usa a chave retirada |

- **Depois de revogar a última API**, o gateway fica no Pod, recusando tudo, até a próxima recriação.
- **Se o container do gateway cair**, o Pod sai do Service, e a app deixa de responder até o kubelet religá-lo:
  no `kind`, cerca de 1,4 segundo na primeira queda e cerca de 16 segundos numa segunda logo em seguida. A espera
  cresce a cada queda repetida. Já é assim com os outros containers auxiliares.
- **Política de rede:** a porta do destino de cada API ligada é liberada, e fechada quando a API é revogada ou a
  internet do sistema é desligada.
- **Serviços do cluster como destino:** precisam ser declarados. Campos, exemplo com LiteLLM e riscos em
  [Destinos internos](operacao.md#destinos-internos).
- **Voltar para uma versão anterior:** desligue antes as APIs externas
  ([como fazer](operacao.md#5-atualizar-o-portal), passo 7).

## Rede

O acesso à internet, o modo restrito e a lista de domínios de cada sistema mudam sem recriar o Pod. A lista fica no
ConfigMap `<pod>-egress`, montado só no container do proxy de saída, que a relê a cada segundo. No `kind`, cada troca
valeu em até 2,2 segundos. As conexões abertas para um destino retirado caem; as outras seguem. Se a API do cluster
falhar no meio da troca, a reconciliação seguinte a completa (5 minutos por
padrão); até lá vale a lista antiga.

Cada sistema tem uma `NetworkPolicy` com o nome do Pod, criada antes dele e reaplicada pela
reconciliação: entrada só do Traefik (porta da app) e do portal (app e harness); saída só para o
DNS do cluster, o portal e as portas TCP que o sistema usa. O chart cria mais duas: uma nega tudo
a Pods de sistema sem política própria, a outra deixa só o portal falar com o Postgres dele. Só
tem efeito num cluster cujo CNI aplica `NetworkPolicy`; no `kind`, da versão 0.24.0 em diante.
Regras, valores e o que continua aberto em
[Isolamento de rede dos sistemas no cluster](seguranca.md#isolamento-de-rede-dos-sistemas-no-cluster).

No `kind` de validação, o Traefik roda com `hostNetwork` e chega aos Pods com o endereço do nó
na rede de Pods, que não casa com seletor de Pod. Sem esse endereço em
`networkPolicy.ingressController.cidrs`, as apps não respondem pelo Traefik (a requisição fica
pendurada até estourar o tempo). O valor é o primeiro endereço da faixa de Pods de cada nó:

```bash
kubectl get nodes -o jsonpath='{range .items[*]}{.spec.podCIDR}{"\n"}{end}'   # 10.244.0.0/24 -> 10.244.0.1/32
```

## Roteamento

A rota de cada app (`/apps/{slug}`) segue o modo de roteamento da instalação
(`APPAIFORGE_K8S_ROUTING_MODE`, valor `routing.mode` do chart; change
`gateway-api-traefik-subchart`, [ADR 0032](adr/0032-gateway-api-com-traefik-como-implementacao.md)).
Os dois modos convivem só nesta versão; o `ingressroute` sai numa versão seguinte.

| | `ingressroute` (padrão) | `gateway` |
|---|---|---|
| objetos por sistema | `Middleware` `<nome>-auth` (forwardAuth), `Middleware` `<nome>-strip`, `IngressRoute` `<nome>` | `Middleware` `<nome>-auth` (forwardAuth), `HTTPRoute` `<nome>` |
| reescrita do caminho | `stripPrefix` | filtro `URLRewrite` (`ReplacePrefixMatch: /`), depois do `ExtensionRef` do auth |
| não ser capturada pela rota do portal | prioridade 100 contra 1 | mesmo hostname da rota do portal (`APPAIFORGE_K8S_ROUTE_HOSTNAME`) |
| Gateway | — | `APPAIFORGE_K8S_GATEWAY_NAME` / `_NAMESPACE` |

Nos dois modos a autenticação é o mesmo `Middleware` `forwardAuth`: o `HTTPRoute` o referencia por
um filtro `ExtensionRef`, antes do `URLRewrite`, para o portal ver o caminho original e devolver o
usuário à app depois do login. O Traefik executa os filtros na ordem declarada (verificado no
spike da change).

**Trocar de modo**: mude `routing.mode` e atualize o chart. Logo depois de o portal subir, a
primeira passada da reconciliação (`provisioning.reconcile()`) republica a rota de todo sistema não
arquivado no modo novo e apaga os objetos do outro modo, sem recriar os Pods por causa disso; voltar
é o mesmo caminho. Os objetos de rota são substituídos no lugar (ler e substituir com o
`resourceVersion`), sem apagar antes, para cada republicação não abrir uma janela em que a rota
não existe. Remover a rota de um sistema apaga os objetos dos dois modos.

Um modo desconhecido, ou o modo `gateway` sem o Gateway configurado, impede o portal de subir
(`UnknownRoutingMode` no `ensure_ready()` do driver).
