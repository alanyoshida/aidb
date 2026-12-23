# Design

## Context

Cada sistema é um Pod com quatro containers (`agent`, `dbgate`, `httpsproxy`, `git`) que dividem a rede. Os rótulos `appaiforge.system_id`, `appaiforge.slug` e `appaiforge.managed` já existem no Pod. O namespace dos sistemas pode ser o da release, onde também rodam o portal, o Postgres dele e o Traefik.

O que o Pod de um sistema precisa da rede:

| Direção | Quem | Para quê |
|---|---|---|
| entrada | Traefik | porta da app, depois do `forwardAuth` |
| entrada | portal | porta do harness (chat) e porta da app (checagem de saúde da implantação) |
| saída | DNS do cluster | resolver nomes |
| saída | portal | os sidecars chamam o portal (`APPAIFORGE_PORTAL_INTERNAL_URL`) |
| saída | bancos do catálogo | sidecar `dbgate`; BigQuery é HTTPS |
| saída | destinos do proxy de saída | sidecar `httpsproxy`: registros de pacote, provedor de LLM |
| saída | broker de inferência | quando ligado; o agente fala direto com ele |

O git do portal e as checagens de saúde usam `exec` pela API do cluster, não a rede do Pod.

## Goals / Non-Goals

**Goals:**
- um Pod de sistema não fala com outro sistema, nem com o Postgres do portal;
- nenhum UDP sai do Pod além do DNS do cluster;
- um Pod de sistema nunca roda sem política, inclusive os criados antes desta change.

**Non-Goals:**
- isolamento de rede no driver Docker;
- filtrar a saída por nome de domínio (precisa de CNI específico ou de um proxy transparente);
- fechar a exfiltração por consultas ao DNS do cluster;
- restringir a rede do próprio portal;
- detectar se o CNI do cluster aplica `NetworkPolicy`.

## Decisions

### D1. O driver cria a política, antes do Pod, e a reconciliação a reaplica

As portas de saída dependem do sistema (conexões de banco, internet ligada, modo restrito), então a política é por sistema e quem a conhece é o portal. `provision()` a aplica antes de criar o Pod. `reconcile_one()` a reaplica em toda passada: cobre o Pod de antes desta change, a política apagada ou editada por fora e a mudança de conexões, sem recriar o Pod. `remove()` a apaga depois do Pod.

A aplicação substitui no lugar (`replace`, e `create` se responder 404), como o Service: não há janela sem política, e a `Role` não precisa de `get`. Um erro da API ao aplicar não é engolido: o provisionamento falha em vez de subir um Pod aberto.

Alternativa descartada: uma política única por namespace, no chart. Ela não tem como conhecer as portas de cada sistema e teria de liberar a união de todas.

### D2. Nega por padrão; pares por rótulo

`policyTypes: [Ingress, Egress]` no Pod do sistema (`appaiforge.slug`). Os pares de entrada são o controlador de entrada e o portal, por namespace e rótulos que o chart informa ao portal. Nenhuma regra seleciona `appaiforge.managed`: um sistema não é par de outro.

O controlador de entrada só chega à porta da app. O portal chega à porta da app e à do harness.

Um controlador com `hostNetwork` chega com o IP do nó e não casa com seletor de Pod. Para ele há `k8s_ingress_cidrs`. O mesmo vale para o NodeLocal DNSCache (`k8s_dns_cidrs`).

### D3. UDP só para o DNS do cluster

Toda porta de saída leva `protocol: TCP`, menos a regra do DNS, que libera UDP e TCP 53 só para os Pods do DNS do cluster. É o que cobre o limite do Landlock, que não tem regra para UDP. Negar `socket(SOCK_DGRAM)` por seccomp exigiria um resolvedor sem UDP dentro do container e não cobriria a app, que roda sem seccomp.

### D4. Saída TCP por porta, para fora das faixas negadas

`NetworkPolicy` não filtra por nome, e os destinos (bancos, registros de pacote, provedor de LLM) são nomes, muitos em rede privada. A regra libera TCP para `0.0.0.0/0`, menos as faixas de `k8s_egress_except_cidrs`, só nas portas calculadas para o sistema:

- as portas da lista final do proxy de saída (vazia com a internet desligada);
- a porta de cada conexão de banco ativa, 443 no BigQuery;
- a porta do broker de inferência, quando ligado e o sistema tem agente.

O padrão das faixas negadas é `169.254.0.0/16` (metadados das nuvens). As faixas de Pods e de Services do cluster não entram no padrão porque o portal não as conhece e porque um banco ou um proxy de pacotes pode estar nelas; o operador as acrescenta.

As portas vêm de `active_connections()`, que não lê segredo, para a reconciliação não decifrar credenciais a cada passada.

Alternativa descartada: resolver o nome de cada banco e liberar o IP. O endereço muda (failover), e para um banco dentro do cluster a política é avaliada depois do DNAT, contra o IP do Pod, não o do Service.

### D5. Rede negada a Pod de sistema sem política, pelo chart

O chart cria, no namespace dos sistemas, uma política que seleciona `appaiforge.managed=true` e não libera nada. As políticas somam: a de cada sistema acrescenta as liberações dele. Se a do sistema faltar, o Pod fica sem rede. Seleciona por rótulo, e não o namespace inteiro, porque portal, Postgres e Traefik podem estar no mesmo namespace.

### D6. Postgres do portal só para o portal

Política de entrada no Pod do Postgres: só os Pods do portal, na 5432. Necessária mesmo com D2, porque um sistema com conexão Postgres tem a 5432 liberada na saída.

### D7. Desligar é explícito e recusado em produção

`networkPolicy.enabled=false` existe para o cluster onde a política quebra algo que ainda não se sabe ajustar. O chart não cria as políticas dele e passa `APPAIFORGE_K8S_NETWORK_POLICY_ENABLED=false`; o portal então apaga a de cada sistema na reconciliação. Com papel de produção, o chart recusa renderizar.

## Risks / Trade-offs

- **Nó local fora da política** → no `kindnet`, o Pod alcança o próprio nó em qualquer porta. Ver Validação.
- **CNI que não aplica `NetworkPolicy`** → os objetos são aceitos e nada é filtrado. Documentado, com o teste a fazer no cluster. O `kindnet` aplica a partir do `kind` 0.24.0.
- **A política é do Pod, não do container** → uma porta liberada para um sidecar também está liberada para a app, que roda sem Landlock: ela chega à 443 de qualquer destino sem passar pela lista de domínios do proxy. Documentado como aberto.
- **Exfiltração por DNS** → o DNS do cluster resolve qualquer domínio. Documentado como aberto.
- **Janela no upgrade** → a política do chart entra no `helm upgrade` e a de cada sistema na primeira reconciliação do portal novo. As apps ficam inacessíveis nesse intervalo.
- **Traefik com `hostNetwork` em outro nó** → sem `k8s_ingress_cidrs`, as apps param de responder. Documentado.
- **Erro ao aplicar na reconciliação** → a passada daquele sistema para antes de republicar a rota e o erro vai para o log; a política anterior continua valendo.

## Migration Plan

`helm upgrade` com os valores padrão. A `Role` nova e as duas políticas do chart entram juntas; o portal novo cria a política de cada sistema na primeira reconciliação. Para voltar atrás: `networkPolicy.enabled=false`.

## Validação

Num cluster `kind` 0.30.0 descartável (Kubernetes 1.34, `kindnet`, um nó), criado e apagado para isto. Instalada a versão anterior com dois sistemas, depois `helm upgrade` para esta.

| Do Pod de um sistema | Antes | Depois |
|---|---|---|
| app de outro sistema (IP do Pod e Service) | conecta | negada |
| harness de outro sistema | conecta | negada |
| Postgres do portal (IP do Pod e Service) | conecta | negada |
| TCP para a internet numa porta que o sistema não usa | conecta | negada |
| consulta DNS por UDP direto a um servidor externo | responde | sem resposta |
| resolução pelo DNS do cluster | resolve | resolve |
| portal, e a 443 de um registro de pacotes | conecta | conecta |

- O portal conecta no harness e na app; um Pod com os rótulos do Traefik conecta só na app; um Pod sem eles, em nada. Nenhum dos dois conecta no Postgres do portal.
- No upgrade, as políticas do chart entraram 5 segundos antes das dos sistemas, e os Pods não foram recriados.
- Política de um sistema apagada por fora: o Pod fica sem rede nenhuma (D5), e a reconciliação a recria.
- Banco ativado num sistema: a política ganha a porta dele, a consulta pelo sidecar responde, e o Postgres do portal continua negado (D6).
- Desligar pelo chart remove as cinco políticas; religar as recria.

**Achado:** no `kindnet`, o Pod alcança o próprio nó em qualquer porta (kube-apiserver, kubelet), inclusive com as faixas do cluster negadas na saída. Registrado em `docs/seguranca.md` como aberto.

**Não coberto:** o caminho Traefik real → app com sessão autenticada (o Traefik real respondeu o redirecionamento do `forwardAuth`; a liberação foi medida com um Pod com os rótulos dele); Traefik com `hostNetwork`; chat pela interface; outros CNIs e cluster de mais de um nó.
