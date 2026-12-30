## Why

Sem `APPAIFORGE_API_GATEWAY_SERVICE_TOKEN`, o portal avisa no log que as chamadas a APIs externas
seguem funcionando sem registro na auditoria. No driver Kubernetes isso não é verdade: o gateway de
saída não existe lá e a ativação de uma API externa é recusada. O aviso leva quem opera o portal a
procurar uma falha de auditoria que não existe.

## What Changes

- O portal só emite o aviso quando o driver de provisionamento oferece o gateway de saída.
- O guia de uso, a referência de configuração e a página do driver Kubernetes dizem que APIs externas
  só funcionam no driver Docker.

## Capabilities

### New Capabilities

### Modified Capabilities

- `external-api-gateway`: o aviso de token ausente depende do suporte do driver.

## Impact

Só uma mensagem de log e a documentação. O registro das chamadas, a recusa da ativação e o compose não
mudam.
