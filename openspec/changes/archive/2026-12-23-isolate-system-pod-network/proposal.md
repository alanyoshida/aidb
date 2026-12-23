# Proposal

## Why

No driver Kubernetes, nenhum objeto de política de rede é criado. O Pod de um sistema, que roda código gerado por LLM e um agente exposto a prompt injection, alcança:

- a app de outro sistema direto pelo Service, sem passar pelo `forwardAuth`;
- a porta do harness do agente de outro sistema;
- o Postgres do portal na 5432;
- qualquer endereço da internet em UDP. O confinamento de rede do agente (Landlock) só tem regra para TCP, então UDP sai sem passar pelo proxy de saída nem pela lista de domínios.

A justificativa de KSV-0056 em `.trivyignore.yaml` cita "a NetworkPolicy que isola o Pod dele", que não existe.

## What Changes

- **Driver Kubernetes:** cria uma `NetworkPolicy` por sistema, antes do Pod, e a reaplica a cada passada da reconciliação. Ela nega toda entrada e toda saída, menos:
  - entrada do controlador de entrada (Traefik) na porta da app, e do portal na porta da app e na do harness;
  - saída para o DNS do cluster (UDP e TCP 53), para o portal (TCP) e, em TCP, nas portas que o sistema usa: as dos destinos do proxy de saída, a de cada banco ativo e a do broker de inferência quando ligado.

  Nenhum UDP sai além do DNS do cluster. `remove()` apaga a política depois do Pod.
- **Chart:**
  - a `Role` do portal ganha `create`, `update` e `delete` em `networkpolicies`;
  - uma `NetworkPolicy` nega entrada e saída a todo Pod com `appaiforge.managed=true` no namespace dos sistemas, para um Pod sem política própria ficar sem rede;
  - uma `NetworkPolicy` deixa só os Pods do portal chegarem ao Postgres do portal;
  - valores `networkPolicy.*` dizem ao portal quem são o controlador de entrada e o DNS do cluster e quais faixas negar na saída;
  - `networkPolicy.enabled=false` desliga tudo, e é recusado num portal de produção.
- **`.trivyignore.yaml`:** a justificativa de KSV-0056 passa a descrever o que o código faz.
- **Documentação:** `docs/seguranca.md` ganha as regras e o que continua aberto: driver Docker, cluster cujo CNI não aplica `NetworkPolicy`, exfiltração por DNS, política por Pod e não por container.

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities

- `container-driver-kubernetes`: o driver passa a isolar a rede do Pod de cada sistema e a manter esse isolamento pela reconciliação.
- `portal-installation`: o chart concede ao portal a permissão para isso, nega rede a Pods de sistema sem política e restringe o Postgres do portal ao portal.

## Impact

- `portal/appaiforge/drivers/kubernetes_driver.py` e `portal/appaiforge/config.py` (nove variáveis `APPAIFORGE_K8S_*` novas, todas com padrão).
- `deploy/helm/appaiforge-portal/`: `templates/rbac.yaml`, `templates/networkpolicy.yaml` (novo), `templates/deployment.yaml`, `templates/_helpers.tpl`, `values.yaml` e `README.md`.
- `.trivyignore.yaml`, `docs/seguranca.md`, `docs/configuracao.md` e `docs/driver-kubernetes.md`.
- Só tem efeito num cluster cujo CNI aplica `NetworkPolicy`.
- Num `helm upgrade`, as apps dos sistemas ficam inacessíveis entre o upgrade e a primeira reconciliação do portal novo. Os Pods não são recriados.
- O driver Docker não muda.
