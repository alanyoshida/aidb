O passo a passo de cada tarefa está em `docs/superpowers/plans/2026-12-31-gateway-credencial-sob-demanda.md`.

## 1. Portal

- [x] 1.1 Chave do gateway por sistema, com versão, e a migração
- [x] 1.2 Rotas internas seladas de configuração, credencial e registro

## 2. Gateway

- [x] 2.1 Cliente do portal e estado em memória (validade, tolerância, renovação)
- [x] 2.2 Gateway e sidecar usando o estado, sem segredo no ambiente

## 3. Driver Docker

- [x] 3.1 Sidecar com a chave e o rótulo; troca dos antigos; mudanças sem recriar

## 4. Configuração e documentação

- [x] 4.1 Compose, aviso removido, docs e ADR 0039

## 5. Verificação e entrega

- [x] 5.1 Integração e E2E com Docker real, inclusive tráfego observado e portal fora do ar
- [x] 5.2 Unitários e componentes, `detect_changes` e arquivamento da change (ajustando o Purpose de `external-secret-access`)

BDD: no CI do PR. Integração com Kubernetes: rodou no cluster kind depois da abertura do PR, com a imagem base desta change; o teste contra o portal instalado no cluster foi pulado.
