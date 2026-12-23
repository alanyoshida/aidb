## Why

O botão "Abrir app" ainda redirecionava com o token de identidade antigo na URL, só para apps geradas antes do forwardAuth. Na URL o token fica em logs de acesso, no histórico do navegador e no `Referer`.

## What Changes

- **BREAKING** `/entry/<slug>` redireciona para `/apps/<slug>/` sem `?t=`. Apps geradas antes do forwardAuth, que só leem `?t=`, precisam ser regeneradas.

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities

- `app-serving`: a entrada da app não põe token na URL.

## Impact

- Código: `portal/appaiforge/edge_auth.py`.
- Documentação: `docs/autenticacao.md`, ADRs 0006 e 0027.
