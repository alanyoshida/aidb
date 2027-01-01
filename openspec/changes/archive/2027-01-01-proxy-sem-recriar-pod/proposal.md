## Why

No driver Kubernetes, mudar a lista de domínios, o modo restrito ou o acesso à internet de um sistema recria o Pod
inteiro: a app sai do ar e a sessão do agente se perde. No Docker, só o proxy de saída é trocado.

## What Changes

- No Kubernetes, o proxy de saída lê a lista de destinos de um arquivo, montado só no container dele, e a aplica com o
  proxy no ar.
- Essas trocas deixam de recriar o Pod e valem em segundos.
- Tirar um destino corta também as conexões já abertas para ele, como já acontece no Docker.
- A reconciliação completa uma troca que falhou no meio.
- Os Pods criados por versões anteriores são recriados uma vez, na atualização.

## Capabilities

### Modified Capabilities

- `https-forward-proxy`: troca de destinos sem reiniciar o sistema.
- `container-driver-kubernetes`: entrega da lista ao proxy.

## Impact

- `base-image/httpproxy/`, driver Kubernetes, permissões do chart e docs. Sem migração de banco.
- A Role do portal ganha `update` em `configmaps` e `patch` em `pods`, no namespace dos sistemas. Quem instala com
  `rbac.create=false` precisa somá-las à Role própria.
