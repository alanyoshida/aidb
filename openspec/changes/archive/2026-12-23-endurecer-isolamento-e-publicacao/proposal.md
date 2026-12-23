## Why

Uma revisão de segurança mostrou caminhos que ainda dependiam de boa-fé: o agente alcançava qualquer
endereço nas portas liberadas, a app recebia o ambiente inteiro do container, o portal montava o
socket do Docker e as imagens eram montadas a partir de origens que podiam mudar sem aviso.

## What Changes

- Agente confinado: só TCP comum e só portas de loopback. Broker e DNS passam pelo proxy de saída.
- App gerada: sem a credencial do provedor de LLM e sem acesso às portas de banco do agente.
- Kubernetes: credenciais do Pod de sistema num Secret por sistema. O papel do portal ganha criar,
  substituir e apagar Secrets no namespace dos sistemas, sem ler.
- Borda: cabeçalhos de segurança nas apps e política de conteúdo no portal.
- Sessão: token trocado a cada 24 horas de uso.
- Auditoria: segredos mascarados em qualquer nível.
- Composes: só um filtro próprio monta o socket do Docker.
- Publicação: base por digest, binários conferidos por hash, imagens assinadas.
- Chart: pedidos e limite de memória por padrão. Stacks de teste com segredos sorteados.

## Capabilities

### New Capabilities

### Modified Capabilities

- `agent-sandbox`, `https-forward-proxy`, `container-driver-kubernetes`, `app-serving`,
  `portal-identity`, `management-audit`, `portal-installation`

## Impact

Os sistemas precisam ser recriados com a imagem nova. Há uma migração de banco (colunas da sessão).
Ferramenta do agente que ignore `HTTP_PROXY` deixa de alcançar o broker, e nada mais no agente usa UDP.
Imagem de outro site deixa de aparecer no chat, e uma app não abre em moldura de outro site.
