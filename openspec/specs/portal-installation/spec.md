# portal-installation Specification

## Purpose

Define como uma instalação do portal se identifica e se isola das outras, e como uma instalação de produção é empacotada para ser instalada fora da stack de testes.

## Requirements

### Requirement: Identidade da instalação fixada no primeiro boot

Cada instalação do portal SHALL ter um identificador próprio, gerado no primeiro boot e gravado no banco do portal. O identificador SHALL ser o mesmo em todos os boots seguintes da mesma instalação, e duas instalações com bancos diferentes SHALL ter identificadores diferentes.

#### Scenario: Primeiro boot grava o identificador

- **WHEN** o portal sobe pela primeira vez com um banco vazio
- **THEN** a instalação passa a ter um identificador gravado no banco

#### Scenario: Reinício mantém o identificador

- **GIVEN** uma instalação que já subiu uma vez
- **WHEN** o portal reinicia
- **THEN** o identificador da instalação é o mesmo de antes

#### Scenario: Banco de antes desta versão ganha identificador

- **GIVEN** um banco de uma versão anterior, sem identificador da instalação
- **WHEN** o portal sobe depois da atualização
- **THEN** a instalação passa a ter um identificador, e os sistemas e usuários existentes continuam como estavam

### Requirement: Containers identificados com a instalação

Sob o driver Docker, todo container que o portal cria para um sistema (o do sistema e os sidecars) SHALL carregar o identificador da instalação e o identificador do sistema.

#### Scenario: Container de sistema leva a instalação

- **WHEN** o portal provisiona um sistema sob o driver Docker
- **THEN** o container do sistema e os sidecars dele carregam o identificador desta instalação e o do sistema

### Requirement: Provisionamento não adota container de outro dono

Ao provisionar ou recriar um sistema, se já existir um container com o nome que o sistema usaria e esse container pertencer a outro sistema ou a outra instalação, o portal SHALL recusar o provisionamento, deixar o sistema em erro com o motivo e SHALL NOT remover, parar nem reaproveitar aquele container. Um container sem identificador de instalação (criado antes desta versão) SHALL ser tratado como deste portal só se o identificador de sistema dele for o do sistema em questão.

#### Scenario: Nome ocupado por container de outra instalação

- **GIVEN** um container com o nome do sistema "vendas", criado por outra instalação
- **WHEN** este portal provisiona o seu sistema "vendas"
- **THEN** o provisionamento é recusado, o sistema fica em erro explicando que o nome está em uso por outra instalação, e o outro container continua rodando

#### Scenario: Container antigo do próprio sistema

- **GIVEN** um container sem identificador de instalação cujo identificador de sistema é o do sistema "vendas" deste portal
- **WHEN** o portal recria o sistema "vendas"
- **THEN** o container é substituído normalmente e o novo leva o identificador desta instalação

### Requirement: Portal de produção exige host Docker próprio

Sob o driver Docker e com papel de produção, o portal SHALL recusar subir quando o host Docker tiver containers gerenciados de outra instalação: com outro identificador de instalação ou, sem identificador, com um identificador de sistema que não existe no banco deste portal. A mensagem SHALL listar os containers encontrados e pedir um host próprio. Um portal de desenvolvimento SHALL subir normalmente nesse caso.

#### Scenario: Produção num host com containers de homologação

- **GIVEN** um host Docker com containers de sistema criados por um portal de homologação
- **WHEN** um portal de produção sobe nesse host sem a exceção
- **THEN** o portal não sobe, e a mensagem lista os containers da outra instalação e pede um host próprio

#### Scenario: Produção num host só dela

- **GIVEN** um host Docker só com containers desta instalação
- **WHEN** o portal de produção sobe
- **THEN** o portal sobe normalmente

#### Scenario: Portal de desenvolvimento não é bloqueado

- **GIVEN** um host Docker com containers de outra instalação
- **WHEN** um portal de desenvolvimento sobe
- **THEN** o portal sobe normalmente

### Requirement: Exceção de host compartilhado só para testes

Uma configuração de exceção, documentada como só para testes e desligada por padrão, SHALL permitir que o portal de produção suba num host Docker com containers de outra instalação, registrando um aviso a cada subida.

#### Scenario: Exceção ligada na stack de testes

- **GIVEN** um host Docker com containers de outra instalação e a exceção ligada
- **WHEN** o portal de produção sobe
- **THEN** o portal sobe e registra um aviso de que o host é compartilhado

### Requirement: Chart Helm instala um portal de produção

O chart Helm do portal SHALL aceitar como valores o papel da instalação, o endereço do portal visto pelo GitLab para o webhook e os parâmetros de implantação (intervalo da consulta periódica, prazo e intervalo das checagens de saúde), e SHALL passá-los ao portal como as configurações correspondentes. Com o papel padrão, o resultado SHALL ser o mesmo de antes desta versão, exceto pelo endereço interno do portal e pelo controlador de entrada (requisitos seguintes).

#### Scenario: Valores de produção chegam ao portal

- **WHEN** o chart é renderizado com papel de produção, endereço de webhook e intervalo de consulta definidos
- **THEN** o portal recebe o papel de produção, o endereço de webhook e o intervalo de consulta

#### Scenario: Instalação de desenvolvimento não muda

- **WHEN** o chart é renderizado com os valores padrão
- **THEN** o papel é desenvolvimento e o resultado é o mesmo da versão anterior do chart, exceto pelo endereço interno do portal com o nome completo do Service e pelo controlador de entrada

### Requirement: Endereço interno do portal alcançável de outros namespaces

O chart SHALL passar ao portal um endereço interno com o nome completo do Service no cluster, para que o forwardAuth das rotas `/apps/<slug>`, chamado pelo Traefik a partir do namespace dele, alcance o portal.

#### Scenario: App de sistema pela rota do Traefik

- **GIVEN** um portal instalado pelo chart e um sistema provisionado pelo driver Kubernetes
- **WHEN** um usuário com sessão abre `/apps/<slug>` pela entrada do Traefik
- **THEN** a app responde, e sem sessão o usuário é mandado ao login

### Requirement: Migrações aplicadas antes de o portal subir no cluster

O chart SHALL oferecer, desligada por padrão, a aplicação das migrações do banco com a imagem do portal que vai subir, antes de o portal começar a atender. O exemplo de valores de produção SHALL deixá-la ligada.

#### Scenario: Instalação nova de produção

- **WHEN** o chart é instalado com os valores de produção num banco vazio
- **THEN** as migrações são aplicadas até a mais recente antes de o portal subir

#### Scenario: Atualização sem migração pendente

- **GIVEN** uma instalação com o banco na migração mais recente
- **WHEN** o chart é atualizado
- **THEN** a etapa de migração não muda nada e o portal sobe normalmente

### Requirement: Guardas do chart para produção

Com papel de produção, o chart SHALL recusar renderizar, explicando o motivo, quando o admin de demonstração estiver ligado ou quando os segredos não vierem de um Secret criado fora do Helm.

#### Scenario: Produção com admin de demonstração é recusada

- **WHEN** o chart é renderizado com papel de produção e o admin de demonstração ligado
- **THEN** a renderização falha explicando que produção não pode semear o admin de demonstração

#### Scenario: Produção sem Secret externo é recusada

- **WHEN** o chart é renderizado com papel de produção sem `secrets.existingSecret`
- **THEN** a renderização falha explicando que produção exige um Secret criado fora do Helm

### Requirement: Rota do próprio portal no chart

O chart SHALL oferecer, desligada por padrão, uma rota de entrada para o próprio portal, no modo de roteamento da instalação, com host configurável e TLS opcional, para que usuários e o webhook do GitLab alcancem o portal. No modo `ingressroute`, os entrypoints SHALL ser configuráveis; no modo `gateway`, a rota SHALL ficar ligada ao `Gateway` da instalação. Em qualquer modo, a rota SHALL NOT capturar o tráfego das rotas `/apps/{slug}` dos sistemas no mesmo host.

#### Scenario: Rota ligada

- **WHEN** o chart é renderizado com a rota do portal ligada, um host e o modo `ingressroute` (padrão)
- **THEN** existe uma rota daquele host para o serviço do portal, com prioridade menor que a das rotas de sistema

#### Scenario: Rota ligada no modo gateway

- **WHEN** o chart é renderizado com a rota do portal ligada, um host e o modo `gateway`
- **THEN** existe uma rota daquele host para o serviço do portal, ligada ao `Gateway` da instalação, e o portal recebe esse host para as rotas dos sistemas

#### Scenario: Rota ligada com TLS

- **WHEN** o chart é renderizado com a rota do portal ligada, um host e um Secret TLS, em qualquer um dos dois modos
- **THEN** aquele host é atendido por HTTPS com o certificado do Secret

#### Scenario: Rota ligada sem host é recusada

- **WHEN** o chart é renderizado com a rota do portal ligada e sem host
- **THEN** a renderização falha explicando que o host é obrigatório

#### Scenario: Rota desligada por padrão

- **WHEN** o chart é renderizado com os valores padrão
- **THEN** nenhuma rota para o próprio portal é criada

### Requirement: Compose do portal de produção

O projeto SHALL fornecer um arquivo compose para um portal de produção sob o driver Docker, com só o banco do portal, o Traefik e o portal, sem broker de inferência, LiteLLM, banco de demonstração ou observabilidade. Nele o papel SHALL ser produção, a chave secreta e a senha do banco SHALL ser obrigatórias (o compose recusa subir sem elas), o admin de demonstração SHALL estar desligado, e o endereço do webhook, o host público e a porta do Traefik SHALL ser configuráveis.

#### Scenario: Compose sobe um portal de produção

- **GIVEN** a chave secreta, a senha do banco e o admin de emergência definidos
- **WHEN** o compose de produção sobe
- **THEN** o portal responde na saúde, o papel é produção, criar sistema com agente é recusado e o admin de emergência consegue entrar

#### Scenario: Compose sem chave secreta não sobe

- **WHEN** o compose de produção sobe sem a chave secreta definida
- **THEN** o compose recusa subir explicando que a variável é obrigatória

### Requirement: Controlador de entrada instalado pelo chart por padrão
O chart Helm do portal SHALL instalar, por padrão, o controlador de entrada (Traefik), capaz de
atender os dois modos de roteamento, e, no modo `gateway`, um `Gateway` para as rotas do portal e
dos sistemas. Um valor do chart SHALL desligar essa instalação; no modo `gateway`, o chart SHALL
então ligar as rotas a um `Gateway` existente, informado nos valores.

#### Scenario: Valores padrão instalam o controlador sem Gateway
- **WHEN** o chart é renderizado com os valores padrão
- **THEN** o resultado inclui o controlador de entrada e nenhum `Gateway`

#### Scenario: Modo gateway com controlador cria o Gateway
- **WHEN** o chart é renderizado com o modo `gateway` e o controlador ligado
- **THEN** o resultado inclui um `Gateway` que aceita as rotas do portal e as rotas dos sistemas no
  namespace dos sistemas

#### Scenario: Modo gateway sem controlador usa Gateway existente
- **WHEN** o chart é renderizado com o modo `gateway`, o controlador desligado e o nome e o
  namespace de um `Gateway` existente
- **THEN** o resultado não inclui controlador nem `Gateway`, e as rotas do chart e as que o driver
  cria ficam ligadas ao `Gateway` informado

#### Scenario: Modo gateway sem controlador nem Gateway informado é recusado
- **WHEN** o chart é renderizado com o modo `gateway`, o controlador desligado e sem `Gateway`
  existente informado
- **THEN** a renderização falha explicando que é preciso informar o `Gateway` a usar

#### Scenario: Modo ingressroute sem controlador
- **WHEN** o chart é renderizado com o modo `ingressroute` e o controlador desligado
- **THEN** o resultado não inclui controlador nem `Gateway`, e nenhum `Gateway` existente é exigido

### Requirement: Modo de roteamento escolhido no chart
O chart SHALL aceitar o modo de roteamento da instalação, `ingressroute` (padrão) ou `gateway`, e
SHALL passá-lo ao portal. Um valor diferente desses SHALL fazer a renderização falhar com mensagem
que nomeie os modos aceitos.

#### Scenario: Modo padrão
- **WHEN** o chart é renderizado com os valores padrão
- **THEN** o portal recebe o modo de roteamento `ingressroute`

#### Scenario: Modo gateway escolhido
- **WHEN** o chart é renderizado com o modo de roteamento `gateway`
- **THEN** o portal recebe o modo de roteamento `gateway`

#### Scenario: Modo inválido
- **WHEN** o chart é renderizado com um modo de roteamento que não é `ingressroute` nem `gateway`
- **THEN** a renderização falha, e a mensagem diz quais modos são aceitos

### Requirement: Versão única da instalação
O portal, o chart e as imagens padrão dos sistemas SHALL levar a mesma versão, igual à da release que os publicou. O portal SHALL informar essa versão no endpoint de saúde e na telemetria, salvo quando o operador a define por `OTEL_RESOURCE_ATTRIBUTES`. Sem imagem configurada pelo operador, os sistemas SHALL usar as imagens da plataforma com a tag dessa versão. Uma imagem configurada pelo operador SHALL prevalecer.

#### Scenario: Versão no endpoint de saúde
- **WHEN** o operador consulta o endpoint de saúde de um portal da release 1.11.0
- **THEN** a resposta informa a versão `1.11.0`

#### Scenario: Chart da mesma release
- **WHEN** o operador instala o chart da release 1.11.0 sem definir a tag da imagem do portal
- **THEN** o portal sobe com a imagem de tag `1.11.0`, e a telemetria dele chega com `service.version=1.11.0`

#### Scenario: Imagem padrão de um sistema novo
- **WHEN** um sistema é criado num portal da release 1.11.0 sem imagem de sistema configurada
- **THEN** o container do sistema usa `appaiforge/base:1.11.0`, ou `appaiforge/claude-code:1.11.0` com o perfil de agente `claude-code`

#### Scenario: Imagem fixada pelo operador
- **WHEN** o operador configura a imagem base dos sistemas com uma tag própria
- **THEN** os sistemas usam essa imagem, qualquer que seja a versão do portal

### Requirement: Portal do chart com contexto de segurança restrito
O chart SHALL instalar o portal e o initContainer das migrações sem nenhuma capability, sem escalada de privilégio, com perfil seccomp `RuntimeDefault` e raiz somente leitura. Tudo o que o portal grava SHALL ficar em volumes.

#### Scenario: Portal sem capabilities e sem escrita na raiz
- **WHEN** o chart é instalado com os valores padrão
- **THEN** o container do portal roda sem capabilities, sem escalada de privilégio e com a raiz somente leitura, e responde no endpoint de saúde

#### Scenario: Sistema criado e chat com o portal endurecido
- **WHEN** um sistema é criado pelo portal instalado pelo chart e o agente fake atende um pedido no chat
- **THEN** a execução termina sem erro e o checkpoint dela aparece no sistema

### Requirement: Postgres do chart com contexto de segurança restrito
O chart SHALL instalar o Postgres do portal sem escalada de privilégio, com perfil seccomp `RuntimeDefault`, raiz somente leitura e só as capabilities de que o entrypoint da imagem oficial precisa: `CHOWN`, `DAC_OVERRIDE`, `FOWNER`, `SETGID` e `SETUID`. Um upgrade de uma instalação anterior SHALL preservar o banco.

#### Scenario: Upgrade preserva o banco
- **WHEN** uma instalação feita com o chart anterior é atualizada para esta versão
- **THEN** o Postgres sobe com o contexto restrito sobre a mesma PVC, os dados gravados antes continuam lá e as migrações rodam no initContainer

### Requirement: Chart publicado como OCI a cada release

Cada release publicada SHALL enviar o chart do portal ao GHCR como artefato OCI, em
`ghcr.io/<owner>/appaiforge/charts/appaiforge-portal`, com a versão da release. O chart SHALL ser
enviado só depois das imagens da mesma release e só se a versão do chart for igual à da release.

#### Scenario: Chart da release no GHCR
- **WHEN** a release 1.17.0 é publicada e as imagens dela são enviadas
- **THEN** o chart `appaiforge-portal` na versão 1.17.0 fica disponível em
  `oci://ghcr.io/<owner>/appaiforge/charts/appaiforge-portal`

#### Scenario: Falha ao publicar as imagens
- **WHEN** a publicação de alguma imagem de uma release falha
- **THEN** o chart dessa release não é enviado ao GHCR

#### Scenario: Versão do chart diferente da release
- **WHEN** a versão no chart da tag difere da versão da tag
- **THEN** o chart não é enviado e a publicação falha explicando a diferença

### Requirement: Chart publicado usa as imagens da mesma release

No chart publicado, a imagem do portal e as imagens padrão dos sistemas (`base` e `claude-code`)
SHALL apontar para as imagens da mesma release no GHCR. Uma imagem definida pelo operador SHALL
prevalecer. O chart do repositório SHALL manter os nomes locais das imagens.

#### Scenario: Instalação a partir do GHCR
- **WHEN** o operador instala o chart do GHCR na versão 1.17.0 sem definir imagens
- **THEN** o portal sobe com `ghcr.io/<owner>/appaiforge/portal:1.17.0`, e os sistemas novos
  usam `ghcr.io/<owner>/appaiforge/base:1.17.0`, ou
  `ghcr.io/<owner>/appaiforge/claude-code:1.17.0` com o perfil de agente `claude-code`

#### Scenario: Atualização para uma versão nova
- **WHEN** o operador roda `helm upgrade` do chart do GHCR da versão 1.17.0 para a 1.18.0, com os
  mesmos valores
- **THEN** o portal e os sistemas provisionados depois da atualização passam a usar as imagens
  1.18.0

#### Scenario: Imagem definida pelo operador
- **WHEN** o operador instala o chart do GHCR definindo a imagem do portal e a imagem base dos
  sistemas com o próprio registro
- **THEN** o portal e os sistemas usam as imagens do operador

#### Scenario: Chart do repositório não muda
- **WHEN** o chart é renderizado a partir do repositório com os valores padrão
- **THEN** as imagens continuam com os nomes locais (`appaiforge/portal:<versão>` e o padrão do
  portal para os sistemas)

### Requirement: Script de atualização do compose de produção

O projeto SHALL fornecer um script que atualiza para uma versão pedida um portal instalado pelo compose de produção. A ordem SHALL ser: backup do banco do portal, checkout da tag da versão, imagens dos sistemas, imagem do portal, migrações, subida do compose e conferência da versão no endpoint de saúde. O script SHALL parar no primeiro passo que falhar, sem rodar os seguintes, e SHALL ter um modo de ensaio que não muda nada.

#### Scenario: Atualização completa

- **GIVEN** um portal do compose de produção no ar na versão 1.17.0
- **WHEN** o operador roda o script pedindo a versão 1.17.1
- **THEN** há um backup do banco feito antes da migração, as migrações rodam antes de o portal novo subir, e o script termina com sucesso só depois de o endpoint de saúde informar a versão `1.17.1`

#### Scenario: Migração falha

- **WHEN** as migrações falham durante a atualização
- **THEN** o script para sem subir o portal novo, sai com erro e mostra o caminho do backup e a versão de onde partiu

#### Scenario: Ensaio sem mudanças

- **WHEN** o operador roda o script no modo de ensaio
- **THEN** o script mostra os comandos de cada passo, na ordem, sem alterar banco, checkout, imagens ou containers

### Requirement: Atualização recusada antes de qualquer mudança

O script de atualização SHALL recusar, antes de qualquer mudança, uma versão mais antiga que a do portal no ar, uma versão sem tag de release, e um checkout com alterações não commitadas em arquivos versionados.

#### Scenario: Versão mais antiga é recusada

- **GIVEN** um portal no ar na versão 1.17.1
- **WHEN** o operador roda o script pedindo a versão 1.17.0
- **THEN** o script recusa, sem fazer backup, checkout ou qualquer outra mudança

#### Scenario: Checkout com alterações locais é recusado

- **GIVEN** um checkout com alterações não commitadas em arquivos versionados
- **WHEN** o operador roda o script
- **THEN** o script recusa antes de qualquer mudança e diz quais arquivos estão alterados

### Requirement: Imagens dos sistemas na atualização do compose

Na atualização pelo script, as imagens dos sistemas `appaiforge/base:<versão>` e `appaiforge/claude-code:<versão>` SHALL existir no host antes de o portal novo subir. Por padrão elas SHALL vir do GHCR, da mesma release, com o nome local que o portal usa. O operador SHALL poder pedir que sejam construídas do checkout.

#### Scenario: Imagens do GHCR por padrão

- **WHEN** o operador atualiza para a versão 1.17.1 sem pedir construção
- **THEN** as imagens `appaiforge/base:1.17.1` e `appaiforge/claude-code:1.17.1` existem no host com o conteúdo das imagens da release 1.17.1 publicadas no GHCR

#### Scenario: Imagens dos sistemas construídas do checkout

- **WHEN** o operador roda o script pedindo que as imagens dos sistemas sejam construídas
- **THEN** as imagens `appaiforge/base:<versão>` e `appaiforge/claude-code:<versão>` são construídas do checkout da versão, sem baixar nada do GHCR

### Requirement: Portal de produção recusa segredos de exemplo
Um portal com papel `production` SHALL recusar subir quando a chave mestra está vazia ou quando a chave mestra ou um token de serviço é igual a um valor de exemplo publicado no repositório, e a mensagem SHALL nomear as variáveis a trocar. Token de serviço vazio SHALL continuar aceito. Sem endereço público em `https://`, o boot SHALL registrar um aviso.

#### Scenario: Token de serviço de exemplo
- **WHEN** um portal de produção sobe com `APPAIFORGE_DB_GATE_PROXY_SERVICE_TOKEN=troque-este-token`
- **THEN** a subida é recusada e a mensagem cita essa variável

#### Scenario: Desenvolvimento aceita os valores de exemplo
- **WHEN** um portal com papel `development` sobe com os valores de exemplo
- **THEN** o portal sobe normalmente

### Requirement: Dependências do portal sem orjson
As dependências resolvidas do portal SHALL NOT incluir o `orjson` enquanto não houver versão sem as vulnerabilidades conhecidas; a interface SHALL funcionar com o `json` da biblioteca padrão.

#### Scenario: Imagem do portal
- **WHEN** a imagem do portal é construída a partir do lock
- **THEN** o pacote `orjson` não é instalado e a página de login responde

### Requirement: Chart concede ao portal a gestão da política de rede dos sistemas
O chart SHALL conceder ao portal, no namespace dos sistemas, só `create`, `update` e `delete` em `networkpolicies`, e SHALL informar ao portal os Pods do próprio portal, o controlador de entrada, o DNS do cluster e as faixas de endereço negadas na saída.

#### Scenario: Permissão mínima
- **WHEN** o chart é renderizado com os valores padrão
- **THEN** a `Role` do portal tem `create`, `update` e `delete` em `networkpolicies`, e nenhum outro verbo nesse recurso

#### Scenario: Controlador de entrada do subchart
- **WHEN** o chart é renderizado com o Traefik do subchart
- **THEN** o portal recebe o namespace da release e os rótulos do Traefik como controlador de entrada

#### Scenario: Controlador de entrada de fora do chart
- **WHEN** o chart é renderizado com `traefik.enabled=false` e o namespace do controlador informado
- **THEN** o portal recebe esse namespace como o do controlador de entrada

### Requirement: Pod de sistema sem política própria fica sem rede
O chart SHALL criar, no namespace dos sistemas, uma política de rede que nega toda entrada e toda saída aos Pods de sistema, selecionados pelo rótulo `appaiforge.managed`, sem selecionar o portal, o Postgres nem o controlador de entrada.

#### Scenario: Namespace dos sistemas separado
- **WHEN** o chart é renderizado com um namespace de sistemas diferente do da release
- **THEN** a política que nega tudo é criada no namespace dos sistemas

#### Scenario: Portal e sistemas no mesmo namespace
- **WHEN** o chart é instalado com os sistemas no namespace da release
- **THEN** o portal, o Postgres e o controlador de entrada não são selecionados pela política que nega tudo

### Requirement: Postgres do portal acessível só ao portal
O chart SHALL criar uma política de rede que libera a entrada no Postgres do portal só aos Pods do portal, na porta 5432.

#### Scenario: Portal conecta ao banco
- **WHEN** o portal, ou o initContainer das migrações, abre conexão com o Postgres do portal
- **THEN** a conexão é estabelecida

#### Scenario: Pod de sistema não conecta ao banco do portal
- **WHEN** um processo no Pod de um sistema abre conexão para a 5432 do Postgres do portal
- **THEN** a conexão não é estabelecida

### Requirement: Isolamento de rede desligável só fora de produção
O chart SHALL permitir desligar o isolamento de rede, deixando de criar as políticas dele e avisando o portal para não criar as dos sistemas. Com papel de produção, o chart SHALL recusar renderizar com o isolamento desligado, explicando o motivo.

#### Scenario: Desligado em desenvolvimento
- **WHEN** o chart é renderizado com `networkPolicy.enabled=false` e papel de desenvolvimento
- **THEN** nenhuma política de rede é criada e o portal recebe a política desligada

#### Scenario: Produção com o isolamento desligado é recusada
- **WHEN** o chart é renderizado com papel de produção e `networkPolicy.enabled=false`
- **THEN** a renderização falha explicando que produção exige o isolamento de rede

### Requirement: Portal de produção exige endereço público em https
Um portal com papel `production` MUST recusar subir quando `APPAIFORGE_PUBLIC_BASE_URL` não começa com `https://`, e o chart MUST recusar renderizar nessa condição. `APPAIFORGE_ALLOW_INSECURE_PUBLIC_URL` MUST liberar a subida com um aviso no log, para ambiente de teste. No chart, a mesma exceção MUST ser a opção `auth.allowInsecurePublicUrl`, desligada por padrão, que MUST NOT dispensar as outras travas de produção.

#### Scenario: Produção em http
- **WHEN** um portal de produção sobe com endereço público em `http://`
- **THEN** o boot falha com uma mensagem que cita o https

#### Scenario: Desenvolvimento em http
- **WHEN** um portal com papel `development` sobe com endereço público em `http://`
- **THEN** ele sobe normalmente

#### Scenario: Exceção explícita no chart
- **WHEN** o chart é renderizado com papel de produção, endereço em `http://` e `auth.allowInsecurePublicUrl=true`
- **THEN** a renderização funciona e o portal recebe `APPAIFORGE_ALLOW_INSECURE_PUBLIC_URL`

### Requirement: Chart gera os segredos que vêm vazios
Sem `secrets.existingSecret`, o chart MUST gerar um valor aleatório para `secretKey`, `dbGateProxyServiceToken` e `postgresPassword` quando o valor vem vazio, e MUST manter nos upgrades o valor que o Secret já tem no cluster. O padrão do chart MUST NOT conter um segredo conhecido.

#### Scenario: Instalação nova
- **WHEN** o chart é instalado sem informar os segredos
- **THEN** o Secret nasce com valores aleatórios, diferentes entre si

#### Scenario: Valor informado
- **WHEN** o chart é instalado com `secrets.secretKey` informado
- **THEN** o Secret usa esse valor

### Requirement: Admin de demonstração sem senha fixa
O admin de demonstração MUST nascer com a senha de `APPAIFORGE_DEMO_ADMIN_PASSWORD` ou, sem ela, com uma senha aleatória registrada uma única vez no log do portal. O código MUST NOT conter uma senha padrão.

#### Scenario: Sem senha informada
- **WHEN** o portal semeia o admin de demonstração sem `APPAIFORGE_DEMO_ADMIN_PASSWORD`
- **THEN** a senha é aleatória e aparece no log dessa subida

### Requirement: Compose de desenvolvimento escuta só na própria máquina
O compose de desenvolvimento MUST publicar suas portas em `127.0.0.1` por padrão. `APPAIFORGE_BIND_ADDRESS` MUST permitir outro endereço.

#### Scenario: Padrão
- **WHEN** o compose de desenvolvimento sobe sem `APPAIFORGE_BIND_ADDRESS`
- **THEN** o portal não é alcançável de outra máquina da rede

### Requirement: Endpoints internos fora da borda
Os endpoints `/internal/*` do portal, exceto o forwardAuth em `/internal/edge/`, MUST responder 404 a pedidos que chegam pelo proxy de borda.

#### Scenario: Pedido pela borda
- **WHEN** um pedido a `/internal/db-gate/audit` chega com `X-Forwarded-For`
- **THEN** o portal responde 404

#### Scenario: Sidecar
- **WHEN** o sidecar chama o mesmo endpoint direto no portal
- **THEN** o endpoint atende normalmente

### Requirement: Painel do Traefik desligado no chart
O chart MUST instalar o Traefik com o painel e a rota do painel desligados.

#### Scenario: Instalação padrão
- **WHEN** o chart é renderizado com os valores padrão
- **THEN** o Traefik recebe `--api.dashboard=false`

### Requirement: Token do gateway de segredos obrigatório no compose de produção
O compose de produção MUST recusar subir sem `APPAIFORGE_API_GATEWAY_SERVICE_TOKEN`.

#### Scenario: Variável ausente
- **WHEN** o compose de produção é iniciado sem a variável
- **THEN** o `docker compose` falha com a mensagem que diz como gerá-la

### Requirement: Imagem sem vulnerabilidade crítica corrigível
A CI MUST reprovar uma imagem que tenha vulnerabilidade crítica com correção disponível. Uma exceção MUST ter motivo e validade.

#### Scenario: Vulnerabilidade crítica com correção
- **WHEN** uma imagem construída tem vulnerabilidade crítica que já tem correção e nenhuma exceção vigente
- **THEN** o job de imagens falha

### Requirement: Socket do Docker só atrás de um filtro
Nos composes do projeto, o container do portal SHALL NOT montar o socket do Docker. Um filtro próprio, numa rede interna que os sistemas não alcançam, SHALL repassar só as operações que o portal usa, sobre a rede dos sistemas, as imagens do AIDB e os containers geridos, e SHALL recusar a criação de container privilegiado, com capacidade ou dispositivo extra, em namespace do host ou com pasta do host que não seja a de um sistema.

#### Scenario: Container com o disco do host
- **WHEN** chega ao filtro um pedido de criação de container que monta a raiz do host ou o próprio socket
- **THEN** o filtro recusa e o pedido não chega ao Docker

#### Scenario: Container de fora do AIDB
- **WHEN** chega ao filtro um pedido para inspecionar, parar ou executar comando num container sem a etiqueta de gerido
- **THEN** o filtro recusa

### Requirement: Imagens publicadas assinadas e de origem fixa
As imagens publicadas SHALL partir de uma imagem base fixada por digest, SHALL conferir por hash os binários baixados no build e SHALL ser assinadas na publicação com a identidade do workflow de release.

#### Scenario: Binário trocado na origem
- **WHEN** o arquivo baixado durante o build não corresponde ao hash registrado
- **THEN** o build falha

#### Scenario: Verificação por quem instala
- **WHEN** alguém verifica com `cosign` uma imagem publicada, informando a identidade do workflow
- **THEN** a assinatura é confirmada

### Requirement: Recursos declarados por padrão no chart
O chart SHALL declarar, por padrão, pedido de CPU e memória e limite de memória para o portal, o banco, o Traefik e a observabilidade, sem limite de CPU.

#### Scenario: Instalação sem ajuste de recursos
- **WHEN** o chart é instalado com os valores padrão
- **THEN** cada container desses componentes tem pedido de CPU e memória e limite de memória

### Requirement: Borda do chart descarta cabeçalhos com nome alternativo
O Traefik instalado pelo chart MUST descartar, em todos os entrypoints, os cabeçalhos de requisição cujo nome tem `_`, `.` ou outro caractere que não seja letra, número ou `-`, para que nenhum seja lido pela app como um cabeçalho que a borda preenche. O operador MUST poder voltar ao comportamento anterior por valor do chart.

#### Scenario: Instalação padrão
- **WHEN** o chart é renderizado com os valores padrão
- **THEN** o Traefik recebe `--global.aliasHeadersStrategy=delete`

#### Scenario: Valores de produção e do piloto
- **WHEN** o chart é renderizado com os valores de produção ou com os do Traefik do piloto
- **THEN** o Traefik recebe a mesma opção

#### Scenario: Operador precisa desses cabeçalhos
- **WHEN** o chart é renderizado com `traefik.global.aliasHeadersStrategy=keep`
- **THEN** o Traefik recebe `--global.aliasHeadersStrategy=keep`
