O passo a passo de cada tarefa está em `docs/superpowers/plans/2026-12-31-gateway-credencial-sob-demanda.md`.

## 1. Portal

- [ ] 1.1 Chave do gateway por sistema, com versão, e a migração
- [ ] 1.2 Rotas internas seladas de configuração, credencial e registro

## 2. Gateway

- [ ] 2.1 Cliente do portal e estado em memória (validade, tolerância, renovação)
- [ ] 2.2 Gateway e sidecar usando o estado, sem segredo no ambiente

## 3. Driver Docker

- [ ] 3.1 Sidecar com a chave e o rótulo; troca dos antigos; mudanças sem recriar

## 4. Configuração e documentação

- [ ] 4.1 Compose, aviso removido, docs e ADR 0039

## 5. Verificação e entrega

- [ ] 5.1 Integração e E2E com Docker real, inclusive tráfego observado e portal fora do ar
- [ ] 5.2 Suíte completa, `detect_changes` e arquivamento da change (ajustando o Purpose de `external-secret-access`)
