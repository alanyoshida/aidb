# Guia de uso

← [README](../README.md)

## Criar um sistema (fluxo do usuário)

1. Login como **editor** → "Novo sistema" → nome + slug. O provedor de LLM só aparece para admins; para os demais vale o padrão do portal.
2. Aguarde o estado **ativo** (container provisionado, app em `/apps/<slug>` mostrando "ainda não gerada").
3. No painel **Sua app → Bancos de dados**, ligue um dos bancos autorizados para a app (ver [Bancos de dados](#bancos-de-dados-db-manager)). Sem nenhum banco autorizado, peça a quem gere os bancos.
4. **Converse com o agente**: peça em português ("crie um CRUD da tabela clientes com busca e formulário"). Acompanhe a resposta, interrompa se preciso (detalhes em *Conversa* abaixo).
5. Ao concluir, uma versão é guardada e a app reinicia em `/apps/<slug>`; "Abrir app" entra com a sua identidade.
6. **Sua app → Versões** → "Restaurar" volta o código a qualquer versão (a app reinicia no estado restaurado).
7. **Sua app → Publicação** → "Enviar para aprovação" quando a app estiver pronta (ver [Publicação](#publicação)).

## Lista de sistemas e capa

Cada sistema aparece na lista como um card com **capa**, estado e duas ações: **Abrir app** (abre
`/apps/<slug>` em nova aba; só funciona com o sistema ativo) e **Editar** (abre a tela do sistema;
só para o dono e admins). Clicar no resto do card também abre a tela do sistema.

- **Capa padrão**: sem imagem, o card mostra um gradiente suave na cor de destaque do tema (muda com o tema escolhido) com o nome do sistema ao centro.
- **Imagem de capa**: no lápis ao lado do nome, na tela da app, envie um PNG, JPEG ou WebP de até
  2 MB (SVG não é aceito); "Remover capa" volta ao gradiente. A imagem só é entregue a quem
  enxerga o sistema.

## Tela da app

A **conversa com o agente** ocupa a tela, e o painel **Sua app**, ao lado, reúne o que o dono usa:

- **Bancos de dados**: liga e desliga os bancos e as APIs externas autorizados;
- **Publicação**: envia as versões para aprovação e mostra a situação;
- **Versões**: guarda uma versão agora e restaura uma anterior.

Abaixo de 1024 px de largura o painel fica fechado e abre pelo botão **Sua app**. O **lápis** ao lado do
nome muda o nome e a capa. O botão **Conversas** abre a lista de conversas.

### Ajustes técnicos (só admins)

Admins veem também o botão **Ajustes técnicos**, com seis seções: Git e branches, Modelo de LLM, Rede e
domínios, Código, Auditoria, e Arquivar e excluir. Escolher uma troca a conversa por ela, e **Voltar à
conversa** desfaz. A seção aberta vai para o endereço (`?tab=`), então recarregar a página a reabre. Um link
desses aberto por quem não é admin mostra a conversa. Quem pode o quê está em
[Segurança](seguranca.md#quem-pode-o-quê-em-cada-app).

## Bancos de dados (DB Manager)

As conexões de banco ficam num **catálogo único**, gerido por quem tem a capacidade de **DB Manager**
(ou por um admin). A capacidade se soma ao tipo do usuário: um editor pode ser também DB Manager.
No modo local o admin a concede em *Administração* → *Usuários*; no modo SSO ela vem do papel
`db_manager` do IdP (ver [Autenticação](autenticacao.md)). Quem a tem vê a engrenagem
na barra superior com o grupo **Banco de dados**.

- **Catálogo**: *Nova conexão* → tipo, nome, endereço e credencial, testados antes de salvar.
  - **PostgreSQL / MySQL**: host, porta, banco, usuário, senha e o modo de **TLS com o banco**: *Sem TLS*
    (padrão), *Exigir TLS* ou *Exigir TLS e validar o certificado*, este com uma CA própria opcional. Ver
    [TLS entre o sistema e o banco](seguranca.md#tls-entre-o-sistema-e-o-banco).
  - **BigQuery**: projeto, dataset e JSON de Service Account (guardado cifrado). A chave nunca vai
    para o container do sistema: a app gerada fala com o BigQuery por um gateway local do sidecar,
    usando o helper `portal_templates/bigquery_client.py`. Apps antigas que montavam o
    cliente com `credentials_base64` deixam de conectar depois do reprovisionamento; peça ao agente
    para trocar o cliente pelo helper. Recomenda-se rotacionar no GCP a chave das Service Accounts
    que já foram usadas nesses sistemas.
  - Editar endereço ou credencial vale na hora para todo sistema em que a conexão está ativa (eles
    são reiniciados). O tipo não muda depois do cadastro. Renomear no catálogo não afeta ninguém.
  - Excluir uma conexão em uso pede confirmação, lista os sistemas afetados e revoga todos na hora.
- **Autorizações**: em cada conexão, *Autorizar para o sistema* escolhe o sistema (nome, slug e dono),
  o **alias** (já preenchido com uma sugestão) e o **modo de acesso**. O alias vira `DATABASE_URL_<ALIAS>`
  na app e o nome das ferramentas de banco do agente. Ele é único dentro da app e só muda com a conexão
  desligada. Autorizar não liga nada: o dono ainda precisa ligar.
- **Modos de acesso**, em ordem: *Somente leitura*, *Leitura e escrita* e *Leitura, escrita e DDL*
  (`schema_admin`). O último libera `CREATE`/`ALTER`/`DROP` e DML em massa **só para o agente**,
  para criar e reestruturar tabelas; a app gerada nunca executa DDL. Enquanto estiver ligado, o
  sistema e o catálogo mostram "DDL liberada desde <data>"; o rebaixamento é manual. Conceder esse
  modo numa conexão usada por outros sistemas pede confirmação, porque uma DDL pode afetá-los.
  BigQuery não tem esse modo. Detalhes e limites em [Segurança](seguranca.md#modos-de-acesso-por-sistema-e-schema_admin).
- **Revogar** ou **mudar o modo** vale na hora: se a conexão estiver ligada, a app é reiniciada. Ao revogar
  ou reduzir o modo, o dono vê um aviso no painel, com data e autor, até dispensar. No BigQuery também: a
  chave fica só no sidecar, e a app perde o acesso na hora. Só um sistema antigo, que recebeu a chave
  antes do gateway, exige rotacioná-la no GCP.
- **Conexões degradadas**: a outra página do grupo **Banco de dados**, com as conexões que falharam na checagem periódica e
  os sistemas que as usam.

Em **Sua app → Bancos de dados**, o dono vê de cada banco autorizado o nome, a descrição, o tipo, a saúde
e o que a app pode fazer nele, nunca host, porta, banco ou usuário. Uma chave liga e desliga cada um. A app
reinicia, por isso o portal pede confirmação antes.

## Conversa

- **Conversas**: cada pessoa mantém várias conversas por app (criadas na primeira mensagem, renomeáveis, com troca na lista aberta por **Conversas**). O agente mantém o contexto dentro da conversa; se ele for reiniciado (container recriado, sessão inválida) a tela avisa.
- **Mensagens**: data e hora ao lado do nome de quem enviou, no fuso `APPAIFORGE_DISPLAY_TIMEZONE`. Os marcadores de execução (iniciada, concluída, interrompida, erro) aparecem em português.
- **Disponibilidade**: abaixo da conversa, uma bolinha verde indica agente livre e uma amarela pulsando indica trabalho em curso (sem animação se o sistema operacional pede movimento reduzido).
- **Debug**: comandos executados e arquivos alterados só aparecem com a chave **Debug** ligada; ligar e desligar não perde histórico.
- **Artifacts**: o agente pode responder com blocos ` ```echart `, ` ```table ` e ` ```html `, que o chat renderiza como gráfico, tabela interativa e HTML em sandbox.
- **Alterações não salvas**: se a app tem alterações que ainda não viraram versão e o GitLab tem novidades, o agente não começa. A conversa mostra um aviso com **Guardar** e **Descartar**, e o pedido volta ao campo de mensagem.
- **Comandos do agente (`/`)**: digitar `/` no início da mensagem abre a lista dos comandos que o agente daquele sistema reconhece, com descrição; o texto filtra a lista, setas navegam, Enter ou Tab completam o comando (sem enviar) e Esc fecha. Todo sistema vem com o OpenSpec 1.15.0 configurado no workspace (`openspec/` e `.opencode/`, artefatos em PT-BR): `/opsx-propose <descrição>` cria uma change com proposta, specs, design e tarefas; `/opsx-explore` ajuda a pensar antes de decidir; `/opsx-apply <change>` implementa; `/opsx-archive <change>` arquiva. Os arquivos da change entram no checkpoint da execução. Se o agente não responder à listagem, o chat só não mostra sugestões — a mensagem é enviada normalmente.

## Versões

Cada pedido atendido na conversa vira uma versão. **Guardar versão agora** cria uma na hora e avisa quando
não há nada novo. **Restaurar** volta a app àquela versão sem apagar as outras: a restauração entra na lista
como uma versão nova. Só admins excluem uma versão do histórico.

## Publicação

O cartão **Publicação** leva as versões da app para aprovação no GitLab, sem que o dono precise saber de git:

- **Publicação ainda não disponível**: a app não está ligada ao GitLab. **Pedir ao administrador** registra
  um pedido, que aparece na engrenagem de todos os admins e se encerra sozinho quando a ligação é feita.
- **Versões novas**: **Enviar para aprovação** abre o pedido de aprovação (merge request).
- **Aguardando aprovação**: mostra a data do envio e o link do pedido. Versões novas entram no mesmo pedido.
- **Aprovado** ou **O envio não foi aprovado**: neste caso, ajuste a app e envie de novo.
- **Um administrador precisa resolver**: o GitLab tem alterações que não combinam com as da app. A conversa
  continua funcionando. **Avisar o administrador** registra o pedido.

A situação é consultada ao abrir a tela e a cada minuto. Se o admin não cadastrou um token de API, o envio
mostra um link para concluir o pedido no GitLab, e a situação não é acompanhada.

## Código (só admins)

Em **Ajustes técnicos → Código**. Mostra, à esquerda, a árvore de arquivos da pasta onde o agente gera o projeto (`<workspace>/app`, sem `.venv`/`__pycache__`/`.git`/caches do NiceGUI) e, à direita, o conteúdo do arquivo selecionado com destaque de sintaxe pela extensão. **Somente leitura**: nada feito ali grava no workspace. A árvore reflete o estado atual do workspace (não uma versão específica) e se atualiza sozinha a cada 2s. Um arquivo binário ou ilegível como texto mostra um aviso no lugar do conteúdo.

## Git e branches (só admins)

Em **Ajustes técnicos → Git e branches**. Liga a app a um projeto do GitLab para que as mudanças passem por
merge request, revisão e pipelines (preparação do projeto em [Preparar um projeto no GitLab](gitlab.md)).
Quando o dono pede a ligação, o pedido na engrenagem abre esta seção.

1. Copie a **chave pública** e cadastre-a no GitLab como chave de implantação com escrita.
2. Informe o **endereço SSH** (`git@gitlab.exemplo.com:time/app.git`), a **branch de trabalho**
   (padrão `homolog`), a **de destino** (padrão `main`) e, se o HTTP do GitLab não for
   `https://<host>`, o **endereço da API**. **Salvar**.
3. **Testar conexão**: confira a impressão digital do servidor e confirme. Se o servidor mudar de
   chave depois, nada é enviado até uma nova confirmação.
4. **Ativar vínculo**: o primeiro envio cria a branch de trabalho.

A partir daí:

- **Cada versão** (da conversa, guardada na hora ou restaurada) é enviada à branch de trabalho, com o editor
  como autor. Se o GitLab estiver fora do ar, o estado fica **envio pendente** e o envio sai no
  envio da versão seguinte, em **Enviar agora** ou quando o dono envia para aprovação.
- **Antes de cada execução** o portal traz o que foi mergeado na branch de trabalho por outras
  pessoas (aparece em Versões como "Alterações recebidas do GitLab"). **Sincronizar agora** faz o mesmo sob
  demanda.
- **Alterações não salvas**: o dono decide na própria conversa. O admin também pode, aqui, em
  **Salvar como checkpoint** ou **Descartar alterações não salvas**.
- **Divergente**: se o GitLab e o sistema alteraram os mesmos trechos, os envios param, o dono é avisado
  no cartão Publicação e a seção lista os arquivos. **Resolver no workspace** coloca as marcas de conflito nos arquivos para o agente
  resolver pelo chat — o próximo checkpoint sem marcas conclui; **Cancelar resolução** desfaz.
  **Adotar a versão do remoto** descarta o trabalho local não enviado (os checkpoints continuam
  restauráveis).
- **Token de API**: com ele, "Enviar para aprovação" abre o merge request da branch de trabalho para a de
  destino e acompanha a situação. Prefira um token de projeto.
- **Desativar vínculo** para envios e sincronizações sem mexer no workspace nem no GitLab.

## Sistema só implantação

Para o portal de produção, que só roda versões aprovadas. O sistema **só implantação** não tem
agente, chat nem checkpoints e não recebe credencial de LLM. Ele implanta tags de versão de um
repositório GitLab. Num portal de produção (`APPAIFORGE_INSTALLATION_ROLE=production`) é o único
tipo: a criação já vem com ele escolhido e sem provedor de LLM. Num portal de desenvolvimento,
escolha **Só implantação** em **Novo sistema**. O tipo não muda depois de criado. Até a primeira
versão ser implantada, a app em `/apps/<slug>` mostra "nenhuma versão implantada".

Um admin liga a app ao repositório, em **Ajustes técnicos → Repositório e implantação automática**:

1. Copie a **chave pública** e cadastre-a no GitLab como chave de implantação **sem escrita**
   ([Portal de produção](gitlab.md#7-portal-de-produção-sistema-só-implantação)).
2. Informe o **endereço SSH**, a **branch de destino** (padrão `main`) e o **padrão de tags**
   (padrão `v*`). **Salvar** e **Testar conexão**, conferindo a impressão digital do servidor.

O **dono** implanta, na tela da app, também em produção. No lugar da conversa ficam as versões:

3. **Versões** lista as tags do padrão da mais nova para a mais antiga (`v1.0.10` antes de
   `v1.0.2`), marcando a **atual** e as **já implantadas**. **Implantar** em qualquer linha:
   - a versão só é aceita se o commit da tag estiver na branch de destino;
   - os bancos que a versão exige (manifesto `.aidb/manifest.json`, gravado pela homologação a
     cada versão) precisam estar autorizados com o mesmo alias e ligados no painel. Faltando algum,
     a implantação é recusada listando-os. Versão sem manifesto implanta com um aviso;
   - quando o `app/uv.lock` muda, as dependências são instaladas antes de o código trocar. Se a
     instalação falha, nada muda;
   - se a app da versão nova não responder em três checagens seguidas dentro do prazo, o portal
     volta à versão anterior e o histórico mostra **voltou à anterior** com o motivo.
4. **Voltar a uma versão anterior** é implantar a tag dela.
5. **Implantação automática** (configurada pelo admin): ligada, implanta a tag mais nova do padrão desde que ela nunca tenha
   sido implantada neste sistema. Um rollback manual permanece até sair uma tag nova, e uma tag que
   falhou não é tentada de novo. A **detecção** é por **consulta periódica** ou por **webhook do
   GitLab**, com o endereço e o segredo mostrados nos ajustes técnicos (**Trocar segredo** invalida o anterior).
6. **Histórico de implantações**: tag, commit, origem (manual, consulta periódica ou webhook),
   momento e resultado. Cada implantação também aparece na Auditoria.

## APIs externas (segredos)

Para uma app chamar uma API de terceiros autenticada, um admin cadastra a chave em **Administração →
Segredos externos** (nome, destino HTTPS, cabeçalho e valor; o valor não volta a ser exibido) e a
autoriza para o sistema com um alias e um limite de chamadas por minuto. O dono liga em
**Sua app → Bancos de dados → APIs externas**: a app passa a receber `EXTERNAL_API_<ALIAS>` com um
endereço local e usa esse valor como URL base, sem enviar cabeçalho de autenticação. O agente recebe
essas instruções no contexto dele e nunca vê a chave. Cada chamada aparece em **Ajustes técnicos → Auditoria →
Chamadas a APIs externas**. Revogar a autorização, trocar o
valor ou mudar o limite vale em até 5 segundos, sem reiniciar a app. Já ligar ou desligar uma API reinicia a
app e o agente. A ativação exige que o sistema rode com o agente confinado (`sandboxed`) ou seja só
implantação.

Um destino em `http` ou na rede interna, como um LiteLLM da empresa, só é aceito se quem instalou o portal o
declarou ([Destinos internos](operacao.md#destinos-internos)).

## Estados no portal

Todo estado aparece como um **círculo colorido com a palavra ao lado**: verde para ativo, saudável,
sincronizado, sucesso e chave configurada; âmbar para provisionando, em andamento e envio pendente;
vermelho para erro, degradada e falha; cinza para neutro ou ainda não verificado; e um ícone amarelo
para arquivado. A palavra sempre acompanha a cor. Tipo de banco, modo de acesso e capacidades de
usuário continuam como etiquetas comuns.

## Engrenagem e barra lateral

A **engrenagem** na barra superior abre o menu com dois grupos: **Administração** (só admins) e **Banco de
dados** (admins e DB Managers). Quem não tem nenhuma das permissões não vê a engrenagem. Para admins, um
contador mostra os **pedidos** abertos dos donos de apps, listados no topo do menu; cada um abre a
configuração da app e pode ser dispensado.

As páginas ficam numa **barra lateral** com os mesmos dois grupos. Abrir um fecha o outro, e o grupo da
página atual começa aberto. O botão de hambúrguer a recolhe numa coluna de ícones, preferência lembrada no
navegador; em telas estreitas ela abre sobre o conteúdo. A página aberta vai para o endereço
(`/admin?tab=<página>`, `/databases?tab=<página>`).

## Modelos de cada provedor de LLM

Em **Administração → Provedores de LLM**, os modelos de cada provedor aparecem como uma lista, um por
linha, numa área de altura fixa com rolagem; o título mostra o total e a **caixa de busca** filtra pelas
palavras digitadas (todas ao mesmo tempo), com o contador "N de M".

## Auditoria em formato de log

A seção **Auditoria** do sistema (Gate de destrutivas e Ações de gestão) e a **Auditoria de gestão**
da Administração mostram cada registro como uma linha de log: horário, etiqueta (`[bloqueada]`,
`[system.rename]`…), descrição e autor ou origem, com uma marca lateral por gravidade. A lista rola
numa área de altura fixa (a página não cresce) e a **caixa de busca** filtra pelas palavras digitadas,
todas ao mesmo tempo, com o contador "N de M". Até 500 registros de gestão e 200 decisões do gate são
carregados; o rodapé avisa quando o limite é atingido. A atualização automática não move a rolagem.

## Marca do portal

Em **Administração → Marca**, um admin define o **nome da marca** (até 40 caracteres; padrão
"AIDB") e envia um **logo** (PNG, JPEG ou WebP de até 1 MB). Com logo, a imagem substitui o texto na
barra superior e na tela de login (o nome vira o texto alternativo e o clique leva à lista de
sistemas); sem logo, aparece o nome. A página mostra o logo sobre fundo claro e escuro, porque a imagem
não muda com o tema. O logo é servido sem sessão (a tela de login precisa dele); nada mais é público.

## Aparência

Na topbar o usuário escolhe o modo (Light, Dark ou Pastel) e a cor de destaque (Índigo, Teal, Âmbar ou Violeta). A preferência fica salva por usuário e é aplicada ao portal inteiro sem flash. Todas as 12 combinações respeitam contraste WCAG AA; ao criar componentes novos, use os tokens de `portal/appaiforge/ui/theme.py` em vez de cores fixas.
