# Tasks

## 1. Driver

- [x] 1.1 Em `kubernetes_driver.py`, `system_network_policy()` monta o manifesto (D2 a D4) e `_egress_tcp_ports()` calcula as portas de saída do sistema. Em `config.py`, as variáveis `APPAIFORGE_K8S_*` da política. Verificar com `tests/unit/test_kubernetes_network_policy.py`: seletor do Pod, pares de entrada, UDP só para o DNS, portas de saída, faixas negadas, e o manifesto aceito pelo modelo `V1NetworkPolicy` do cliente.
- [x] 1.2 `provision()` aplica a política antes do Pod, `reconcile_one()` a reaplica e `remove()` a apaga (D1); desligada, a reconciliação apaga a que existir (D7). Verificar nos mesmos testes: ordem das chamadas, `replace` com `create` no 404, erro 403 não engolido.

## 2. Chart

- [x] 2.1 `networkpolicies` na `Role`; `templates/networkpolicy.yaml` com a política que nega tudo aos Pods de sistema (D5) e a do Postgres (D6); valores `networkPolicy.*` e as variáveis no Deployment; guarda de produção (D7). Verificar com `helm lint` e `tests/unit/test_helm_chart.py`.

## 3. Exceção do trivy

- [x] 3.1 Corrigir a justificativa de KSV-0056 em `.trivyignore.yaml`.

## 4. Documentação

- [x] 4.1 `docs/seguranca.md`: regras, o que fecha e o que continua aberto (driver Docker, CNI que não aplica, política por Pod, DNS). `docs/configuracao.md`, `docs/driver-kubernetes.md` e o README do chart.

## 5. Validação no cluster

- [x] 5.1 Num cluster `kind` 0.30.0 descartável, apagado no fim, sem tocar nos clusters existentes: versão anterior com dois sistemas, depois `helm upgrade`. Resultado na seção Validação do design:
  - do Pod de um sistema, a app e o harness do outro e a 5432 do Postgres do portal deixam de conectar;
  - UDP para fora deixa de sair, e a resolução de nomes funciona;
  - portal e um Pod com os rótulos do Traefik entram só onde devem;
  - banco ativo consultado pelo sidecar, com o Postgres do portal ainda negado;
  - política apagada por fora recriada pela reconciliação;
  - janela do upgrade medida: 5 segundos;
  - desligar e religar pelo chart.
- [x] 5.2 O trivy do repositório, com os argumentos da CI, sem achado alto ou crítico novo.
