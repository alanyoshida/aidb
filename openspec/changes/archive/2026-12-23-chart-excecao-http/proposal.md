## Why

O portal aceita `APPAIFORGE_ALLOW_INSECURE_PUBLIC_URL` para ambiente de teste sem TLS, mas o chart
recusa renderizar produção em http mesmo com ela. Um piloto sem TLS não consegue atualizar.

## What Changes

- Nova opção `auth.allowInsecurePublicUrl` no chart, desligada por padrão, que libera a renderização
  e passa a variável ao portal. As outras travas de produção continuam valendo.

## Capabilities

### New Capabilities

### Modified Capabilities

- `portal-installation`: o chart tem a mesma exceção explícita que o portal.

## Impact

Só o chart e a documentação. Quem já usa https não muda nada.
