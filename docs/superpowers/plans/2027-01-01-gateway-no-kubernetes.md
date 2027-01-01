# Gateway de saída no Kubernetes (etapa 2): plano de implementação

> **Para quem executa:** use superpowers:subagent-driven-development, tarefa por tarefa. Os passos usam caixas (`- [ ]`).

**Objetivo:** APIs externas com credencial funcionam no driver Kubernetes, inclusive para serviços do próprio cluster.

**Arquitetura:** o gateway atual vira um container do Pod do sistema, com a chave no Secret. O contrato com o portal é o
da etapa 1, mais uma marca de destino interno na rota. A lista de destinos internos vem da configuração da instalação.

**Tecnologias:** Python 3.12, FastAPI, cliente `kubernetes`, httpx, Helm, pytest, kind.

**Desenho:** `docs/superpowers/specs/2026-12-30-credenciais-sob-demanda-design.md` e
`openspec/changes/gateway-no-kubernetes/` (o `design.md` da change prevalece).

## Restrições globais

- O valor da credencial e a chave do gateway nunca vão para log, exceção, anotação, rótulo, spec do Pod ou container do agente.
- Loopback, link-local, multicast, não especificado, `fd00:ec2::254` e `100.100.100.200` são recusados **sempre**, pelo IP resolvido.
- Destino interno casa por esquema, host (sem diferença de maiúsculas) e porta exatos.
- Trocar valor, destino ou limite, revogar e excluir não recriam o Pod. Gateway sobrando não é divergência.
- O comportamento do driver Docker não muda, salvo os destinos internos e os metadados recusados.
- Nenhuma permissão nova na `Role` do chart; o portal não lê Secrets.
- Textos, comentários, docs e commits em pt-BR. Commits terminam com a linha `Co-Authored-By` do modelo que escreveu.
- Antes de editar um símbolo: `impact` do GitNexus. Antes de cada commit: `detect_changes`. Relatar HIGH/CRITICAL.

## Foco da revisão

1. Destino tirado da lista com o segredo ainda ativo: só aquele alias falha, e a credencial não sai (tarefas 1 e 2).
2. Service cuja porta difere da porta do Pod: `podPort` na política (tarefas 1 e 3).
3. Admin muda o destino de um segredo ativo para outra porta: a política acompanha sem recriar o Pod (tarefa 3).
4. Pod recriado no meio de falha: a chave girou, mas o Pod não subiu; a passada seguinte conserta (tarefa 3).
5. Chave mestra trocada sem a anterior no chaveiro: o Pod com API ativa é recriado, e os sem API não (tarefa 3).

---

### Task 1: destinos internos no portal

**Arquivos:** criar `portal/appaiforge/internal_destinations.py`, `portal/tests/unit/test_internal_destinations.py`; alterar
`portal/appaiforge/config.py:201`, `portal/appaiforge/services/external_secrets.py:105-149`,
`portal/appaiforge/services/gateway_delivery.py`, `portal/appaiforge/main.py` (subida), `tests/unit/test_gateway_delivery.py`, `tests/unit/test_external_secrets.py`.

**Produz:**
- `Settings.api_gateway_internal_destinations: str = ""` (JSON).
- `InternalDestination` (dataclass congelada): `scheme: str`, `host: str`, `port: int`, `namespace: str`, `pod_labels: dict[str, str]`, `pod_port: int`, `cidrs: tuple[str, ...]`.
- `class InvalidInternalDestinations(ValueError)`.
- `load(raw: str | None = None) -> tuple[InternalDestination, ...]`: lê a configuração quando `raw` é `None`. Chaves do JSON: `host`, `port`, `scheme` (`http` ou `https`, padrão `https`), `namespace`, `podLabels`, `podPort` (padrão: `port`), `cidrs`. Vazio vira `()`.
- `match(url: str) -> InternalDestination | None`.
- `is_metadata_or_local(ip) -> bool`, usado também por `_host_is_blocked` com `allow_private`.
- Cada rota de `config_for` ganha `"internal": bool`, que entra na `revision`.

Erros de `load`: JSON que não é lista de objetos, chave desconhecida, host vazio ou com `/`, `@` ou `*`, porta fora de 1 a 65535, esquema desconhecido, CIDR inválido, `podLabels` que não é mapa de textos, `namespace` sem `podLabels`, host que é loopback ou metadados, e entrada repetida. A mensagem diz o índice e o campo.

- [ ] **Passo 1: testes que falham**

```python
LITELLM = {"host": "litellm.ia.svc.cluster.local", "port": 4000, "scheme": "http", "namespace": "ia", "podLabels": {"app": "litellm"}}

def test_casa_por_esquema_host_e_porta(declarar):
    declarar(LITELLM)
    assert match("http://LiteLLM.ia.svc.cluster.local:4000/v1").pod_labels == {"app": "litellm"}
    assert match("https://litellm.ia.svc.cluster.local:4000") is None
    assert match("http://litellm.ia.svc.cluster.local:4001") is None

def test_cadastro_aceita_so_o_declarado(declarar):
    declarar(LITELLM)
    assert validate_base_url("http://litellm.ia.svc.cluster.local:4000/v1/") == "http://litellm.ia.svc.cluster.local:4000/v1"
    for recusado in ("http://api.exemplo.com", "http://litellm.ia.svc.cluster.local", "https://10.0.0.5"):
        with pytest.raises(InvalidSecret):
            validate_base_url(recusado)

@pytest.mark.parametrize("ip", ["127.0.0.1", "169.254.169.254", "fd00:ec2::254", "100.100.100.200", "::1", "::ffff:169.254.169.254"])
def test_local_e_metadados_nunca(ip): ...      # nem declarado, nem com allow_private=True
def test_lista_invalida_impede_a_subida(): ... # um caso por erro listado, conferindo índice e campo
def test_rota_marcada_enquanto_declarada(): ...  # config_for: internal True; sem a lista, False e revision diferente
```

- [ ] **Passo 2:** rodar os três arquivos de teste. Esperado: falhas.
- [ ] **Passo 3:** implementar. `validate_base_url` mantém as demais checagens (usuário, query, `..`) para o destino interno, e guarda a porta sempre que não for a padrão do esquema.
- [ ] **Passo 4:** repetir. Esperado: tudo passa.
- [ ] **Passo 5:** commit `Aceitar destinos internos declarados por quem instala`.

---

### Task 2: destinos internos no gateway

**Arquivos:** alterar `base-image/apigateway/{gateway,state}.py`, `test_gateway.py`, `test_state.py`.

**Consome:** `"internal": bool` em cada rota da configuração.

**Produz:** `RouteConfig.internal: bool` e `Route.internal: bool`, `Route.scheme: str`.

- Rota `http` sem a marca, ou marcada `https`/`http` cujo IP é local ou de metadados: `GatewayError(502, ..., "blocked_destination")`, sem conexão e sem buscar a credencial quando o motivo já é conhecido pela rota.
- A porta padrão depende do esquema (80 ou 443). `build_target` monta a URL com o esquema da rota.
- `http` não usa TLS nem SNI, mas continua conectando no IP conferido, com `Host` do nome cadastrado.
- O cliente HTTP continua separado por destino; `http` e `https` do mesmo host não dividem conexão.
- `_ip_blocked` recusa metadados e loopback também com `allow_private`, inclusive em IPv4 mapeado em IPv6.

- [ ] **Passo 1: testes que falham**

```python
async def test_rota_interna_http_recebe_a_credencial(): ...    # servidor local trocado por destination_check do teste
async def test_http_sem_marca_e_recusado_sem_conectar(): ...   # e a credencial não foi pedida ao portal
async def test_rota_recusada_nao_derruba_as_outras(): ...
@pytest.mark.parametrize("ip", ["127.0.0.1", "169.254.169.254", "fd00:ec2::254", "100.100.100.200", "::ffff:169.254.169.254"])
def test_local_e_metadados_recusados_ate_na_rota_interna(ip): ...
def test_rede_privada_so_na_rota_interna(): ...                # 10.0.0.5: interna passa, comum recusa
def test_host_enviado_e_o_do_cadastro(): ...                   # porta 4000 aparece, porta padrão não
async def test_marca_retirada_vale_na_conferencia_seguinte(): ...
```

- [ ] **Passo 2:** rodar os testes de `base-image/apigateway`. Esperado: falhas nos novos.
- [ ] **Passo 3:** implementar.
- [ ] **Passo 4:** repetir. Esperado: tudo passa, inclusive os de certificado e de conexão por nome.
- [ ] **Passo 5:** commit `Atender destinos internos no gateway de saída`.

---

### Task 3: gateway no driver Kubernetes

**Arquivos:** alterar `portal/appaiforge/drivers/kubernetes_driver.py`, `portal/appaiforge/drivers/base.py` (textos), `portal/tests/unit/test_external_secrets.py`; criar `portal/tests/unit/test_kubernetes_api_gateway.py`.

**Consome:** `internal_destinations.match`, `api_gateway_key.{rotate,fingerprint,accepted_fingerprints}`, `provisioning.{api_gateway_sidecar_env,api_gateway_sidecar_config,api_gateway_config_fingerprint}`, `external_secrets.{has_active_apis,_active_apis}`.

**Produz:**
- `API_GATEWAY_CONTAINER = "apigateway"`; `_apigateway_container(system, key, settings) -> V1Container`, com a imagem base, `python /opt/apigateway/sidecar.py`, o contexto de segurança do modo do sistema, limites de 500m de CPU e 256Mi de memória.
- Anotações do Pod `appaiforge.apigw-key` e `appaiforge.apigw-config`, só com o gateway.
- `supports_api_gateway = True`.
- `refresh_api_gateway(system)`: só `_apply_network_policy`, se o Pod do sistema existir. Não gira chave nem recria.
- `fetch_gateway_image()`: sem ação; o kubelet baixa a imagem.
- `system_network_policy(..., internal_peers: list[tuple[list[dict], int]] = ())`: uma regra de saída por destino interno.

Regras:
- A chave gira em `provision`, depois de apagar o Pod antigo e antes de gravar o Secret. O Secret recebe a chave pelo caminho que já existe (`_externalize_secrets`).
- `_spec_drift` aponta: gateway ausente com API ativa; com API ativa, impressão digital não aceita ou resumo diferente. Passa a CA atual do container para `api_gateway_sidecar_config`, como faz o Docker, para um arquivo ilegível não recriar Pods.
- Política: com a internet ligada, cada API ativa soma a porta do destino a `_egress_tcp_ports`, salvo a de destino interno com Pods ou faixas, que vira regra própria com `pod_port`. Com a internet desligada, nada.

- [ ] **Passo 1: testes que falham**, com a API do cluster simulada como em `test_kubernetes_*`:

```python
def test_pod_com_api_ativa_tem_o_gateway_e_a_chave_so_nele(): ...  # valor só no Secret; agent, git, dbgate e httpsproxy sem ela
def test_pod_sem_api_ativa_nao_tem_gateway_nem_gira_a_chave(): ...
def test_divergencia_por_gateway_ausente_chave_e_configuracao(): ...
def test_gateway_sobrando_nao_diverge(): ...
def test_ca_ilegivel_nao_recria(): ...
def test_refresh_reaplica_a_politica_e_nao_recria(): ...           # destino muda de 443 para 8443
def test_politica_do_destino_interno(): ...                        # só os Pods declarados, com podPort; fora da regra geral
def test_internet_desligada_sem_portas_de_api(): ...
def test_ativar_no_kubernetes_e_aceito(): ...                      # e um driver sem suporte segue recusado
```

- [ ] **Passo 2:** rodar. Esperado: falhas.
- [ ] **Passo 3:** implementar.
- [ ] **Passo 4:** rodar os unitários do portal. Esperado: tudo passa.
- [ ] **Passo 5:** commit `Rodar o gateway de saída no Pod do sistema`.

---

### Task 4: chart e documentação

**Arquivos:** `deploy/helm/appaiforge-portal/{values.yaml,values-production.yaml,README.md}`, `templates/deployment.yaml`, `portal/tests/unit/test_helm_chart.py`, `docs/{configuracao,operacao,seguranca,guia-de-uso,driver-kubernetes}.md`, `docs/adr/0040-gateway-de-saida-no-kubernetes.md`, `docs/adr/README.md`, `deploy/production.env.example`, composes.

- Valores: `apiGateway.internalDestinations: []` (vira `APPAIFORGE_API_GATEWAY_INTERNAL_DESTINATIONS` em JSON), `apiGateway.allowPrivateDestinations: false`, `apiGateway.extraCa.configMapName: ""` e `apiGateway.extraCa.key: ca.crt` (montado só para leitura no portal, com `APPAIFORGE_API_GATEWAY_EXTRA_CA_FILE`).
- Os composes repassam `APPAIFORGE_API_GATEWAY_INTERNAL_DESTINATIONS`.
- Docs: tirar tudo o que diz que o Kubernetes não tem o gateway; explicar quando o Pod reinicia, `podPort`, o risco de `http`, que a app alcança o destino interno direto sem credencial, e como voltar de versão. Um exemplo de LiteLLM no cluster.

- [ ] **Passo 1: testes que falham:** lista renderizada como JSON válido com os mesmos campos; sem valores, nenhuma variável nova; CA montada só para leitura.
- [ ] **Passo 2:** rodar `test_helm_chart.py`. Esperado: falhas.
- [ ] **Passo 3:** implementar chart e docs.
- [ ] **Passo 4:** repetir, mais `helm lint` e os testes de docs e de alinhamento. Esperado: tudo passa.
- [ ] **Passo 5:** commit `Configurar o gateway de saída pelo chart`.

---

### Task 5: verificação no cluster

**Arquivos:** criar `portal/tests/integration/test_kubernetes_api_gateway.py`; alterar `portal/tests/integration/test_kubernetes_e2e.py:410-425` (o rótulo do portal do chart é `app.kubernetes.io/component=portal`) e `test_driver_parity.py`.

No cluster `kind-appaiforge-dev`, namespace `appaiforge-test`, com as rotas seladas reais do portal alcançáveis do Pod:

- [ ] a app chama e o destino recebe a credencial; o agente confinado não conecta na porta do gateway;
- [ ] a chave e o valor não aparecem no spec do Pod, no ambiente nem nos arquivos do container `agent`;
- [ ] trocar o valor e revogar valem em segundos, com o mesmo `uid` de Pod;
- [ ] destino interno declarado, com Service em porta diferente da do Pod, atende; outro Pod na mesma porta não é alcançado;
- [ ] Pod sem o gateway, com API ativa, é recriado pela reconciliação;
- [ ] o processo do gateway morto volta com a mesma chave e atende;
- [ ] as suítes Kubernetes que já existiam, mais `test_api_gateway.py` no Docker, continuam passando;
- [ ] commit `Provar o gateway de saída no cluster`.
