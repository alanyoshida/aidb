O passo a passo de cada tarefa está em `docs/superpowers/plans/2027-01-01-gateway-no-kubernetes.md`.

## 1. Destinos internos

- [x] 1.1 Portal: lista declarada, validação do cadastro e marca na configuração da rota
- [x] 1.2 Gateway: `http` e rede privada só na rota marcada; metadados recusados sempre

## 2. Driver Kubernetes

- [x] 2.1 Container do gateway, chave no Secret, divergência e política de rede

## 3. Chart e documentação

- [x] 3.1 Valores do chart, docs e ADR 0040

## 4. Verificação e entrega

- [x] 4.1 Testes no cluster kind, inclusive chave fora do agente, troca sem recriar e destino interno
- [x] 4.2 Unitários, `detect_changes` e arquivamento da change
