# Proposal

## Why

Uma app gerada não tem como chamar uma API externa autenticada (inferência de LLM, por exemplo) sem que a chave fique escrita no código ou no ambiente do container, ao alcance do agente que escreve esse código. O portal já tirou do container a senha do banco (sidecar de gate) e a chave de LLM do agente (broker); falta o mesmo caminho para os segredos que a própria app precisa usar.

## What Changes

- **Catálogo de segredos externos**, gerido só por admin numa nova página da Administração: nome, destino (endereço HTTPS da API), cabeçalho de autenticação e valor, guardado cifrado e nunca exibido depois de salvo.
- **Autorização por sistema**: o admin autoriza um segredo para um sistema com um limite de chamadas por minuto; o dono do sistema ativa com um alias, e pode desativar. Revogação e redução de limite têm efeito imediato e avisam o dono.
- **Gateway de saída por sistema** (novo sidecar): a app chama um endereço local, recebido em `EXTERNAL_API_<ALIAS>`, e o gateway acrescenta o cabeçalho com o segredo e repassa ao destino cadastrado. O valor do segredo só existe no gateway, nunca no container do sistema.
- **Só a app usa o gateway**: a porta não entra nas portas liberadas ao agente; a ativação exige o sistema em modo confinado (ou só implantação, que não tem agente).
- **Limites e registro**: cada segredo só é enviado ao destino cadastrado; limite por minuto por sistema; cada chamada é registrada (método, caminho, status, tamanho e duração, sem corpo e sem a chave) e aparece na Auditoria do sistema; respostas em streaming são repassadas sem alteração.
- O agente passa a saber quais APIs externas estão ativas (nome, alias, destino e descrição, nunca o valor) para escrever a app usando o endereço local.

Fora de escopo nesta versão: autenticação que não seja cabeçalho fixo (assinatura AWS, OAuth, mTLS, chave na query string); entrega do valor bruto à app; uso do gateway pelo agente; inferência da app pelo broker; papel dedicado para gerir o catálogo; driver Kubernetes (nele a ativação é recusada com mensagem clara, até haver suporte); teste automático do segredo ao salvar.

## Capabilities

### New Capabilities
- `external-secrets`: catálogo de segredos externos — quem gere, o que compõe um segredo, proteção do valor, edição, troca do valor e exclusão.
- `external-secret-access`: uso de um segredo por um sistema — autorização com limite, ativação pelo dono com alias, revogação e avisos.
- `external-api-gateway`: o gateway de saída — injeção da credencial, destino preso ao cadastro, uso só pela app, limite de chamadas, registro e comportamento em falhas.

### Modified Capabilities
- `portal-navigation`: o menu de Administração e a barra lateral da Administração ganham a página "Segredos externos".

## Impact

- **Dados:** tabelas novas para o catálogo, as autorizações, os avisos e o registro de chamadas, com migração Alembic.
- **Imagem base:** novo código do gateway (`base-image/apigateway/`), embarcado como os sidecars atuais; exige rebuild da imagem base.
- **Portal:** serviço do catálogo e das autorizações, provisionamento do sidecar no driver Docker, rota interna (token de serviço) para o registro das chamadas, variável `EXTERNAL_API_<ALIAS>` no ambiente da app, contexto das APIs para o agente e nas guidelines.
- **Interface:** página "Segredos externos" na Administração; bloco "APIs externas" na seção Conexões do sistema; log de chamadas na seção Auditoria.
- **Segurança:** novo processo que guarda segredos e fala com a internet; nova configuração `APPAIFORGE_API_GATEWAY_SERVICE_TOKEN`. Depende das mudanças de navegação, do padrão de estados e do log de auditoria da PR alanyoshida/aidb#41.
