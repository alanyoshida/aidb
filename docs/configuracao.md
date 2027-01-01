# Configuração (env `APPAIFORGE_*`)

← [README](../README.md)

| Variável | Padrão | O quê |
|---|---|---|
| `DATABASE_URL` | postgres do compose | metadados do portal |
| `SECRET_KEY` | — | **obrigatória em produção**. Chave mestra: dela saem, por derivação, a chave que cifra os segredos do banco, a que assina o token de inferência e as chaves dos [gateways de saída](seguranca.md#gateway-de-saída-para-segredos-externos). Gere com `openssl rand -hex 32`; a força dela é a única proteção dos segredos contra quem tiver uma cópia do banco |
| `SECRET_KEY_PREVIOUS` | — | chaves mestras anteriores, separadas por vírgula, a mais recente primeiro. Só leem segredos e validam tokens feitos com elas; nada novo é gravado com elas. Use durante a [troca da chave mestra](operacao.md#trocar-a-chave-mestra) e esvazie ao terminar. Uma chave com vírgula não pode entrar na lista |
| `SECRET_KEY_ACCEPT_LEGACY` | `true` | aceita ler segredos e tokens de inferência feitos pelas versões até a 1.18, que usavam a chave mestra sem derivação por uso. `false` encerra esse esquema; só desligue depois de [recifrar e recriar os containers](operacao.md#encerrar-o-esquema-antigo-de-chave) |
| `PROVISIONING_DRIVER` | `docker` | `kubernetes` materializa cada sistema como Pod — ver [driver Kubernetes](driver-kubernetes.md) |
| `HARNESS_MODE` | `opencode` (no compose: `fake`) | `fake` = agente determinístico sem LLM (dev/E2E) |
| `FAKE_DELAY` | `0.15` | ritmo do harness fake em segundos |
| `BASE_IMAGE` | `appaiforge/base:1.22.0` | imagem dos containers de sistema e dos sidecars (no chart, `portal.baseImage`). No driver Docker, mudar este valor troca os [gateways de saída](operacao.md#gateway-de-saída-para-apis-externas) na reconciliação seguinte, se a imagem estiver disponível; os demais containers ficam na anterior até serem recriados |
| `CLAUDE_CODE_IMAGE` | `appaiforge/claude-code:1.22.0` | imagem dos sistemas com o perfil de agente `claude-code` (no chart, `portal.claudeCodeImage`) |
| `K8S_IMAGE_PULL_SECRETS` | — | driver Kubernetes: Secrets de pull dos Pods de sistema, separados por vírgula (no chart, `portal.systemImagePullSecrets`). Trocar este valor, `BASE_IMAGE` ou `CLAUDE_CODE_IMAGE` faz a reconciliação recriar os Pods que ainda usam o valor anterior, o que interrompe uma execução do agente em andamento |
| `K8S_NAMESPACE` | `appaiforge` | driver Kubernetes: namespace dos Pods, PVCs e Services dos sistemas (no chart, `portal.systemsNamespace`; vazio = o da release) |
| `K8S_KUBECONFIG_CONTEXT` | `kind-appaiforge-dev` | driver Kubernetes com o portal **fora** do cluster: contexto do kubeconfig. Dentro do cluster não é usado |
| `K8S_ROUTING_MODE` | `ingressroute` | roteamento de `/apps/<slug>`: `ingressroute` ou `gateway` (no chart, `routing.mode`) — ver [Roteamento](driver-kubernetes.md#roteamento) |
| `K8S_GATEWAY_NAME` / `K8S_GATEWAY_NAMESPACE` / `K8S_ROUTE_HOSTNAME` | — | modo `gateway`: o `Gateway` ao qual as rotas se ligam e o host delas (o chart preenche) |
| `K8S_NETWORK_POLICY_ENABLED` | `true` | driver Kubernetes: cria uma `NetworkPolicy` por sistema; `false` apaga as que existirem na reconciliação (no chart, `networkPolicy.enabled`). Ver [isolamento de rede](seguranca.md#isolamento-de-rede-dos-sistemas-no-cluster) |
| `K8S_PORTAL_NAMESPACE` / `K8S_PORTAL_POD_LABELS` | — | Pods do portal liberados na política de cada sistema; rótulos como `chave=valor,chave=valor` (o chart preenche). Sem rótulos, nenhuma regra para o portal |
| `K8S_INGRESS_NAMESPACE` / `K8S_INGRESS_POD_LABELS` / `K8S_INGRESS_CIDRS` | — / `app.kubernetes.io/name=traefik` / — | controlador de entrada que alcança a porta da app; namespace vazio = qualquer um; os CIDRs são para um controlador com `hostNetwork` (no chart, `networkPolicy.ingressController.*`) |
| `K8S_DNS_NAMESPACE` / `K8S_DNS_POD_LABELS` / `K8S_DNS_CIDRS` | `kube-system` / `k8s-app=kube-dns` / — | DNS do cluster, único destino UDP dos sistemas; os CIDRs são para o NodeLocal DNSCache (no chart, `networkPolicy.dns.*`) |
| `K8S_EGRESS_EXCEPT_CIDRS` | `169.254.0.0/16` | faixas negadas na saída TCP dos sistemas, separadas por vírgula (no chart, `networkPolicy.egressExceptCidrs`) |
| `CONTAINER_CPUS` / `CONTAINER_MEM_MB` / `CONTAINER_DISK_GB` | 2 / 2048 / 10 | limites por sistema (ADR 0013) |
| `CONTAINER_PIDS_LIMIT` | 512 | teto de processos por container (ADR 0018) |
| `REQUIRE_SANDBOX` | `true` | recusa criar um sistema num host sem Landlock. `false` aceita, em modo `reduced` e com aviso — ver [Confinamento](seguranca.md#confinamento-do-agente) |
| `APP_PORT` | 8080 | porta da app dentro do container do sistema |
| `DOCKER_NETWORK` | `appaiforge-net` | driver Docker: rede dos containers de sistema |
| `MAX_SYSTEMS` | 10 | teto de sistemas simultâneos |
| `INSTALLATION_ROLE` | `development` | papel do portal: `development` aceita sistemas com agente e só implantação; `production` só aceita sistemas só implantação — nenhum agente é criado nem provisionado (ver [Sistema só implantação](guia-de-uso.md#sistema-só-implantação)) |
| `ALLOW_SHARED_DOCKER_HOST` | `false` | **só para testes**: deixa um portal de produção com driver Docker subir num host que tem containers de outra instalação, só registrando aviso. Sem ela, o portal de produção recusa subir e lista esses containers: produção precisa de host Docker próprio |
| `ALLOW_INSECURE_PUBLIC_URL` | `false` | **só para testes**: deixa um portal de produção subir com `PUBLIC_BASE_URL` em http. Sem isso ele recusa, porque o cookie de sessão sairia sem `Secure`. No chart, `auth.allowInsecurePublicUrl` |
| `DEPLOY_HEALTH_TIMEOUT` | 90 | prazo, em segundos, para a app de uma versão recém-implantada responder em três checagens seguidas; senão volta à anterior |
| `DEPLOY_HEALTH_INTERVAL` | 2 | intervalo, em segundos, entre essas checagens |
| `DEPLOY_POLL_INTERVAL` | 60 | intervalo, em segundos, da consulta periódica de tags novas dos sistemas só implantação em modo automático |
| `WEBHOOK_BASE_URL` | — | endereço do portal visto pelo GitLab, mostrado ao admin nos ajustes técnicos da app para o webhook; vazio = `PUBLIC_BASE_URL` |
| `PORTAL_INTERNAL_URL` | `http://portal:8080` | endereço do portal na rede dos containers: rota raiz do Traefik, forwardAuth das apps e chamadas dos sidecars; mude quando o serviço do portal tiver outro nome. O chart Helm passa o nome completo do Service (`<nome>.<namespace>.svc.cluster.local`), porque o Traefik chama o forwardAuth de outro namespace. No driver Docker, mudar este valor troca os [gateways de saída](operacao.md#gateway-de-saída-para-apis-externas) na reconciliação seguinte |
| `HEALTH_INTERVAL` | 15 | sonda de saúde das apps (segundos) |
| `RECONCILE_INTERVAL` | 300 | intervalo, em segundos, da reconciliação periódica dos containers ou Pods de sistema com o estado registrado: recria a unidade ausente ou divergente, republica a rota, checa a saúde das conexões e, num portal de produção, remove sistemas com agente. Uma passada sempre roda logo depois da subida, em segundo plano; `0` desliga só a periódica. No chart, via `portal.extraEnv` |
| `WORKSPACES_DIR` / `HOST_WORKSPACES_DIR` | /workspaces | raiz dos workspaces (bind compartilhado) |
| `DYNAMIC_CONFIG_DIR` | /dynamic | rotas dinâmicas do Traefik (volume compartilhado) |
| `CONFIGS_DIR` / `HOST_CONFIG_DIR` | /configs | config do agente (MCP, provedor, chaves) **fora do workspace**, montada read-only no container do sistema |
| `GITDIRS_DIR` / `GIT_RELAYS_DIR` | /gitdirs / /git-relays | repositórios git dos sistemas e cópias de retransmissão ao GitLab, em volumes que só o portal monta |
| `DISPLAY_TIMEZONE` | America/Sao_Paulo | fuso das datas exibidas (gravadas em UTC) |
| `DEFAULT_PROVIDER` / `DEFAULT_MODEL` | `glm` / `glm-4.6` | provedor e modelo de LLM usados quando o sistema não escolhe outro |
| `GLM_BASE_URL` | `https://api.z.ai/api/coding/paas/v4` | endereço da API do GLM (Z.ai) |
| `INFERENCE_BROKER_ENABLED` | `false` | broker de inferência: token opaco no container + LiteLLM (ADR 0020, ver [LLM e broker](llm-e-broker.md)) |
| `LITELLM_API_KEY` / `INFERENCE_BROKER_SERVICE_TOKEN` | — | master key do LiteLLM e segredo portal↔broker (obrigatórias com o broker ligado) |
| `INFERENCE_BROKER_URL` | `http://broker:4001` | endereço do broker visto pelo portal e pelos sistemas |
| `LITELLM_BASE_URL` / `INFERENCE_BROKER_ALLOWED_HOSTS` | `http://litellm:4000` / `litellm,localhost,127.0.0.1` | endereço do LiteLLM visto pelo broker, e os destinos que o broker aceita |
| `DB_GATE_MODE` | `enforce` | `enforce` o sidecar recusa bloqueada/confirmável na hora, sem aprovação (ADR 0021/0023); `shadow` audita sem bloquear — ver [Segurança](seguranca.md) |
| `DB_GATE_PROXY_SERVICE_TOKEN` | — | segredo compartilhado entre o sidecar e o portal (mesmo padrão do broker) |
| `API_GATEWAY_SERVICE_TOKEN` | — | opcional, só durante a [atualização](operacao.md#5-atualizar-o-portal) de uma versão em que o gateway de saída recebia a credencial no ambiente: os gateways antigos o usam para registrar as chamadas até a reconciliação trocá-los. Sem ele esse registro é recusado (as chamadas seguem). Os gateways atuais usam uma chave própria por sistema, derivada da chave mestra, que não se configura |
| `API_GATEWAY_MAX_RPM` | 600 | teto do limite de chamadas por minuto que o admin pode dar a uma autorização de segredo externo |
| `API_GATEWAY_CALL_RETENTION_DAYS` | 30 | dias que o registro de chamadas a APIs externas fica guardado |
| `API_GATEWAY_ALLOW_PRIVATE_DESTINATIONS` | `false` | aceita destinos em rede privada e hosts sem domínio nos segredos externos (testes e APIs internas); loopback e metadados de nuvem nunca. Não libera `http`. Mudar troca os gateways na reconciliação seguinte: no Docker, sem recriar os sistemas; no Kubernetes, recriando os Pods com API ativa. No chart: `apiGateway.allowPrivateDestinations` |
| `API_GATEWAY_INTERNAL_DESTINATIONS` | — | lista JSON dos destinos da rede interna aceitos nos segredos externos, mesmo em `http` ou em rede privada. Inválida, impede o portal de subir. Campos e exemplo em [Destinos internos](operacao.md#destinos-internos). No chart: `apiGateway.internalDestinations` |
| `API_GATEWAY_EXTRA_CA_FILE` | — | PEM com CA adicional confiada pelo gateway (APIs com certificado de CA corporativa), lido pelo portal na reconciliação e no provisionamento: mudar o conteúdo troca os gateways na reconciliação seguinte: no Docker, sem recriar os sistemas; no Kubernetes, recriando os Pods com API ativa. Só os blocos `BEGIN CERTIFICATE` são usados, até 120.000 bytes; não aponte para um pacote completo de CAs, porque as públicas já vêm no gateway. Ilegível ou inválido, não troca o gateway em execução (ver [Operação](operacao.md#gateway-de-saída-para-apis-externas)). No chart: `apiGateway.extraCa`, que monta um ConfigMap |
| `SEED_DEMO_ADMIN` | — | `1` semeia o admin de dev quando não há usuários além do break-glass (nunca em produção) |
| `DEMO_ADMIN_PASSWORD` | — | senha do admin de dev semeado. Vazio: senha aleatória, que sai uma única vez no log do portal |
| `DESTINATION_ALLOW_LOOPBACK` | `false` | o teste de conexão de banco e a API do GitLab aceitam `localhost`/`127.0.0.1` como destino. Só para desenvolvimento; link-local e metadados de nuvem são sempre recusados |
| `AUTH_MODE` | `local` | `local` (e-mail/senha) ou `oidc` (SSO); gravado no primeiro boot, não muda depois — ver [Autenticação](autenticacao.md) |
| `PUBLIC_BASE_URL` | — | URL pública do portal (obrigatória no modo `oidc`; base do `redirect_uri`). Em `INSTALLATION_ROLE=production` precisa começar com `https://`, ou o portal não sobe |
| `OIDC_ISSUER` / `OIDC_CLIENT_ID` / `OIDC_CLIENT_SECRET` | — | IdP e client confidencial (obrigatórios no modo `oidc`) |
| `OIDC_INTERNAL_BASE_URL` | — | base interna do IdP para discovery/token/JWKS |
| `OIDC_SCOPES` / `OIDC_ROLES_CLAIM` / `OIDC_GROUPS_CLAIM` | `openid email profile` / `realm_access.roles` / `groups` | escopos e claims de papel e grupos |
| `OIDC_REVALIDATE_SECONDS` / `OIDC_NETWORK_GRACE_SECONDS` | 300 / 60 | revalidação da sessão no IdP e tolerância a IdP fora do ar |
| `BREAKGLASS_EMAIL` / `BREAKGLASS_PASSWORD_HASH` | — | admin de emergência (hash de `appaiforge hash-password`) |
| `BREAKGLASS_SESSION_HOURS` | 8 | duração máxima da sessão do break-glass |
| `SESSION_TTL_DAYS` | 7 | duração máxima de uma sessão |
| `SESSION_IDLE_HOURS` | 12 | horas sem uso até a sessão cair; `0` desliga |
| `SESSION_ROTATE_HOURS` | 24 | idade em que o token do cookie de sessão é trocado, na abertura de uma página; o anterior vale por mais 12 horas; `0` desliga |
| `LOGIN_RATE_LIMIT_ATTEMPTS` / `LOGIN_RATE_LIMIT_WINDOW_SECONDS` | 5 / 900 | falhas por IP+e-mail que bloqueiam o login local, e a janela |
| `IDENTITY_TOKEN_TTL_SECONDS` | 60 | validade do JWT de identidade entregue às apps |
| `OTEL_TRACES_ENDPOINT` | — | URL OTLP/HTTP de traços do Collector (ex.: `http://otel-collector:4318/v1/traces`); vazio = nada é exportado. Aponta sempre para um Collector, nunca para um backend ([ADR 0025](adr/0025-telemetria-otel-agnostica-de-backend.md)) |
| `OTEL_LOGS_ENDPOINT` | — | URL OTLP/HTTP de logs do Collector (`.../v1/logs`); vazio = logs só no processo |
| `OTEL_METRICS_ENDPOINT` | — | URL OTLP/HTTP de métricas do Collector (`.../v1/metrics`): duração de requisições HTTP, pool do banco do portal, CPU e memória do processo; vazio = nenhuma métrica ([ADR 0033](adr/0033-auto-instrumentacao-do-portal-e-elastic-apm.md)) |
| `OTEL_SPAN_RETENTION_DAYS` | 30 | retenção dos spans guardados em Postgres para o Debug log do chat |

Fora do prefixo `APPAIFORGE_`, portal e broker aceitam a variável padrão do OpenTelemetry `OTEL_RESOURCE_ATTRIBUTES` (ex.: `deployment.environment=producao,service.version=1.8.0`): ela prevalece sobre o nome, a versão e a instância que o código põe na telemetria ([ADR 0033](adr/0033-auto-instrumentacao-do-portal-e-elastic-apm.md)).

Só no compose, lida pelo filtro do Docker e não pelo portal: `APPAIFORGE_DOCKER_IMAGE_PREFIXES` (padrão `appaiforge/,ghcr.io/alanyoshida/appaiforge/`) diz de que repositórios o portal pode criar containers. Inclua o seu, se usa um registry próprio.

Também só nos composes: `APPAIFORGE_BIND_ADDRESS` (padrão `127.0.0.1` no de desenvolvimento) é o endereço em que o portal escuta no host, `APPAIFORGE_HTTP_PORT` é a porta no de produção, e `GRAFANA_ANONYMOUS_ROLE` (padrão `Viewer`) é o papel de quem abre o Grafana sem login.

Limites: CPU/memória aplicados via Docker; **quota de disco** requer storage driver com suporte a `storage-opt` (overlay2/ext4 não suporta — o container sobe sem quota e o portal registra a ressalva).
