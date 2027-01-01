## Why

O gateway de saída, que põe a credencial nas chamadas a APIs externas sem a app vê-la, só existe no driver Docker. No
Kubernetes o portal recusa a ativação. Além disso, um serviço dentro do cluster, como um LiteLLM, é recusado como
destino por estar em rede privada e, muitas vezes, em `http`.

## What Changes

- No driver Kubernetes, o gateway passa a ser um container do Pod do sistema que tem API externa ativa.
- Ligar ou desligar uma API recria o Pod, como já recria o container no Docker. Trocar valor, destino ou limite, revogar
  e excluir não recriam.
- A política de rede do sistema passa a liberar a porta do destino de cada API ativa.
- Quem instala o portal pode declarar destinos internos, um a um, com host, porta e esquema. Só eles podem estar em rede
  privada ou em `http`. Vale nos dois drivers.
- Endereços de metadados de nuvem são recusados sempre, inclusive com a opção global de destinos privados.

## Capabilities

### Modified Capabilities

- `external-api-gateway`: suporte nos dois drivers e destino interno declarado.
- `external-secrets`: cadastro de destino interno declarado.
- `container-driver-kubernetes`: container do gateway, divergência e política de rede.

## Impact

- `portal/appaiforge/` (driver Kubernetes, configuração, validação do destino), `base-image/apigateway/`, chart e docs.
- Sem migração de banco e sem permissão nova no cluster.
- Portal e imagem base precisam ser da mesma versão, como já é a regra.
