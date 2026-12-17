# Guia de uso

← [README](../README.md)

## Criar um sistema (fluxo do usuário)

1. Login como **editor** → "Novo sistema" → nome + slug.
2. Aguarde o badge **ativo** (container provisionado, app em `/apps/<slug>` mostrando "ainda não gerada").
3. Na página do sistema: **Conexões** → ative um dos bancos que um DB Manager autorizou para o sistema (ver [Bancos de dados](#bancos-de-dados-db-manager)). Ao ativar, escolha o **alias** (vira `DATABASE_URL_<ALIAS>` da app e o nome das ferramentas MCP de banco do agente, o único caminho dele até os dados) e o **modo de acesso**, até o teto autorizado. Sem nenhum banco autorizado, peça ao DB Manager.
4. **Chat de geração**: peça em PT-BR ("crie um CRUD da tabela clientes com busca e formulário"). Acompanhe o streaming, interrompa se preciso (detalhes em *Chat* abaixo).
5. Ao concluir: checkpoint criado, app reiniciada e servida em `/apps/<slug>`; "Abrir app" entra com sua identidade (SSO por token HMAC).
6. **Checkpoints** → "Restaurar" para voltar o código a qualquer ponto (a app reinicia no estado restaurado).

## Lista de sistemas e capa

Cada sistema aparece na lista como um card com **capa**, estado e duas ações: **Abrir app** (abre
`/apps/<slug>` em nova aba; só funciona com o sistema ativo) e **Editar** (abre a tela do sistema;
só para o dono e admins). Clicar no resto do card também abre a tela do sistema.

- **Capa padrão**: sem imagem, o card mostra um gradiente suave na cor de destaque do tema (muda com o tema escolhido) com o nome do sistema ao centro.
- **Imagem de capa**: em *Configurações* → "Capa do sistema", envie um PNG, JPEG ou WebP de até
  2 MB (SVG não é aceito); "Remover capa" volta ao gradiente. A imagem só é entregue a quem
  enxerga o sistema.

## Navegação dentro do sistema

As seções do sistema (Chat, Editor, Conexões, Domínios, Checkpoints, Repositório, Configurações e
Auditoria; Implantação no lugar de Chat, Repositório e Checkpoints num sistema só implantação)
ficam numa **barra lateral** à esquerda. O botão de hambúrguer na barra superior a recolhe numa
coluna de ícones (o nome aparece ao passar o mouse) e a expande de volta; em telas estreitas ela abre
sobre o conteúdo e fecha ao escolher uma seção. O estado recolhido fica salvo no navegador, e a seção
aberta vai para o endereço (`?tab=`), então recarregar a página, ou trocar o tema, reabre a mesma seção.

## Bancos de dados (DB Manager)

As conexões de banco ficam num **catálogo único**, gerido por quem tem a capacidade de **DB Manager**
(ou por um admin). A capacidade se soma ao tipo do usuário: um editor pode ser também DB Manager.
No modo local o admin a concede em *Administração* → *Usuários*; no modo SSO ela vem do papel
`db_manager` do IdP (ver [Autenticação](autenticacao.md)). Quem a tem vê o item **Bancos de dados**
no topo da página.

- **Catálogo**: *Nova conexão* → tipo, nome, endereço e credencial, testados antes de salvar.
  - **PostgreSQL / MySQL**: host, porta, banco, usuário e senha.
  - **BigQuery**: projeto, dataset e JSON de Service Account (guardado cifrado). A chave nunca vai
    para o container do sistema: a app gerada fala com o BigQuery por um gateway local do sidecar,
    usando o helper `portal_templates/bigquery_client.py`. Apps antigas que montavam o
    cliente com `credentials_base64` deixam de conectar depois do reprovisionamento; peça ao agente
    para trocar o cliente pelo helper. Recomenda-se rotacionar no GCP a chave das Service Accounts
    que já foram usadas nesses sistemas.
  - Editar endereço ou credencial vale na hora para todo sistema em que a conexão está ativa (eles
    são reiniciados). O tipo não muda depois do cadastro. Renomear no catálogo não afeta ninguém.
  - Excluir uma conexão em uso pede confirmação, lista os sistemas afetados e revoga todos na hora.
- **Autorizações**: em cada conexão, *Autorizar para o sistema* escolhe o sistema (nome, slug e dono)
  e o **teto** do modo de acesso. Autorizar não entrega nada ao sistema: o dono ainda precisa ativar.
- **Modos de acesso**, em ordem: *Somente leitura*, *Leitura e escrita* e *Leitura, escrita e DDL*
  (`schema_admin`). O último libera `CREATE`/`ALTER`/`DROP` e DML em massa **só para o agente**,
  para criar e reestruturar tabelas; a app gerada nunca executa DDL. Enquanto estiver ligado, o
  sistema e o catálogo mostram "DDL liberada desde <data>"; o rebaixamento é manual. Conceder esse
  teto numa conexão usada por outros sistemas pede confirmação, porque uma DDL pode afetá-los.
  BigQuery não tem esse modo. Detalhes e limites em [Segurança](seguranca.md#modos-de-acesso-por-sistema-e-schema_admin).
- **Revogar** ou **rebaixar o teto** vale na hora: o sistema é reiniciado sem a conexão (ou no modo
  menor) e o dono vê um aviso na aba Conexões, com data e autor, até dispensar. Para BigQuery, a
  chave já entregue à app só deixa de valer quando for rotacionada no GCP.
- **Conexões degradadas**: aba da mesma página com as conexões que falharam na checagem periódica e
  os sistemas que as usam.

Na aba **Conexões** do sistema, o dono vê de cada banco autorizado só o nome, a descrição, o tipo, a
saúde, o teto e, se ativo, o alias e o modo — nunca host, porta, banco ou usuário. Ali ele ativa
(alias e modo), muda o modo, desativa e dispensa avisos. O alias não muda enquanto a conexão estiver
ativa; para trocá-lo, desative e ative de novo.

## Chat

- **Sessões**: cada editor mantém várias sessões nomeadas por sistema (criadas na primeira mensagem, renomeáveis, com troca na lista). O agente mantém o contexto dentro da sessão; se o contexto for reiniciado (container recriado, sessão inválida) o chat avisa.
- **Mensagens**: data e hora ao lado do nome de quem enviou, no fuso `APPAIFORGE_DISPLAY_TIMEZONE`. Os marcadores de execução (iniciada, concluída, interrompida, erro) aparecem em português.
- **Disponibilidade**: abaixo do chat, uma bolinha verde indica agente livre e uma amarela pulsando indica trabalho em curso (sem animação se o sistema operacional pede movimento reduzido).
- **Debug**: comandos executados e arquivos alterados só aparecem com a chave **Debug** ligada; ligar e desligar não perde histórico.
- **Artifacts**: o agente pode responder com blocos ` ```echart `, ` ```table ` e ` ```html `, que o chat renderiza como gráfico, tabela interativa e HTML em sandbox.
- **Checkpoint manual**: o botão informa se criou um checkpoint ou se não havia alteração a salvar.
- **Comandos do agente (`/`)**: digitar `/` no início da mensagem abre a lista dos comandos que o agente daquele sistema reconhece, com descrição; o texto filtra a lista, setas navegam, Enter ou Tab completam o comando (sem enviar) e Esc fecha. Todo sistema vem com o OpenSpec 1.15.0 configurado no workspace (`openspec/` e `.opencode/`, artefatos em PT-BR): `/opsx-propose <descrição>` cria uma change com proposta, specs, design e tarefas; `/opsx-explore` ajuda a pensar antes de decidir; `/opsx-apply <change>` implementa; `/opsx-archive <change>` arquiva. Os arquivos da change entram no checkpoint da execução. Se o agente não responder à listagem, o chat só não mostra sugestões — a mensagem é enviada normalmente.

## Editor

Aba ao lado do Chat, visível para quem gerencia o sistema (mesmo acesso das demais abas). Mostra, à esquerda, a árvore de arquivos da pasta onde o agente gera o projeto (`<workspace>/app`, sem `.venv`/`__pycache__`/`.git`/caches do NiceGUI) e, à direita, o conteúdo do arquivo selecionado com destaque de sintaxe pela extensão. **Somente leitura**: o painel nunca aceita edição, e nada feito nessa aba grava no workspace. A árvore reflete o estado atual do workspace (não um checkpoint específico) e se atualiza sozinha a cada 2s, então o editor vê o resultado de uma geração sem precisar trocar de aba e voltar. Um arquivo binário ou ilegível como texto mostra um aviso no lugar do conteúdo, em vez de falhar.

## Repositório

Aba visível para quem gerencia o sistema. Liga o sistema a um projeto do GitLab para que as
mudanças passem por merge request, revisão e pipelines (preparação do projeto em
[Preparar um projeto no GitLab](gitlab.md)).

1. Copie a **chave pública** e cadastre-a no GitLab como chave de implantação com escrita.
2. Informe o **endereço SSH** (`git@gitlab.exemplo.com:time/app.git`), a **branch de trabalho**
   (padrão `homolog`), a **de destino** (padrão `main`) e, se o HTTP do GitLab não for
   `https://<host>`, o **endereço da API**. **Salvar**.
3. **Testar conexão**: confira a impressão digital do servidor e confirme. Se o servidor mudar de
   chave depois, nada é enviado até uma nova confirmação.
4. **Ativar vínculo**: o primeiro envio cria a branch de trabalho.

A partir daí:

- **Cada checkpoint** (execução, manual ou restauração) é enviado à branch de trabalho, com o editor
  como autor. Se o GitLab estiver fora do ar, o estado fica **envio pendente** e o envio sai no
  checkpoint seguinte ou em **Enviar agora**.
- **Antes de cada execução** o portal traz o que foi mergeado na branch de trabalho por outras
  pessoas (aparece em Checkpoints como "repositório remoto"). **Sincronizar agora** faz o mesmo sob
  demanda.
- **Alterações não salvas**: se o workspace tem alterações sem checkpoint e o GitLab tem novidades,
  a execução não começa e o chat explica. Na aba, escolha **Salvar como checkpoint** ou **Descartar**.
- **Divergente**: se o GitLab e o sistema alteraram os mesmos trechos, os envios param e a aba lista
  os arquivos. **Resolver no workspace** coloca as marcas de conflito nos arquivos para o agente
  resolver pelo chat — o próximo checkpoint sem marcas conclui; **Cancelar resolução** desfaz.
  **Adotar a versão do remoto** descarta o trabalho local não enviado (os checkpoints continuam
  restauráveis).
- **Solicitar promoção** abre o merge request da branch de trabalho para a de destino (ou mostra o
  que já está aberto) usando o **token de API**; sem token, mostra o link de criação.
- **Desativar vínculo** para envios e sincronizações sem mexer no workspace nem no GitLab.

## Sistema só implantação

Para o portal de produção, que só roda versões aprovadas. O sistema **só implantação** não tem
agente, chat nem checkpoints e não recebe credencial de LLM. Ele implanta tags de versão de um
repositório GitLab. Num portal de produção (`APPAIFORGE_INSTALLATION_ROLE=production`) é o único
tipo: a criação já vem com ele escolhido e sem provedor de LLM. Num portal de desenvolvimento,
escolha **Só implantação** em **Novo sistema**. O tipo não muda depois de criado. Até a primeira
versão ser implantada, a app em `/apps/<slug>` mostra "nenhuma versão implantada" e aponta para a
aba **Implantação**.

A página do sistema tem as abas **Implantação**, Editor, Conexões, Domínios, Configurações e
Auditoria. Na aba **Implantação**:

1. Copie a **chave pública** e cadastre-a no GitLab como chave de implantação **sem escrita**
   ([Portal de produção](gitlab.md#7-portal-de-produção-sistema-só-implantação)).
2. Informe o **endereço SSH**, a **branch de destino** (padrão `main`) e o **padrão de tags**
   (padrão `v*`). **Salvar** e **Testar conexão**, conferindo a impressão digital do servidor.
3. **Versões** lista as tags do padrão da mais nova para a mais antiga (`v1.0.10` antes de
   `v1.0.2`), marcando a **atual** e as **já implantadas**. **Implantar** em qualquer linha:
   - a versão só é aceita se o commit da tag estiver na branch de destino;
   - as conexões que a versão exige (manifesto `.aidb/manifest.json`, gravado pela homologação a
     cada checkpoint) precisam estar cadastradas na aba Conexões com o mesmo nome. Faltando alguma,
     a implantação é recusada listando-as. Versão sem manifesto implanta com um aviso;
   - quando o `app/uv.lock` muda, as dependências são instaladas antes de o código trocar. Se a
     instalação falha, nada muda;
   - se a app da versão nova não responder em três checagens seguidas dentro do prazo, o portal
     volta à versão anterior e o histórico mostra **voltou à anterior** com o motivo.
4. **Voltar a uma versão anterior** é implantar a tag dela.
5. **Implantação automática**: ligada, implanta a tag mais nova do padrão desde que ela nunca tenha
   sido implantada neste sistema. Um rollback manual permanece até sair uma tag nova, e uma tag que
   falhou não é tentada de novo. A **detecção** é por **consulta periódica** ou por **webhook do
   GitLab**, com o endereço e o segredo mostrados na aba (**Trocar segredo** invalida o anterior).
6. **Histórico de implantações**: tag, commit, origem (manual, consulta periódica ou webhook),
   momento e resultado. Cada implantação também aparece na Auditoria.

## APIs externas (segredos)

Para uma app chamar uma API de terceiros autenticada, um admin cadastra a chave em **Administração →
Segredos externos** (nome, destino HTTPS, cabeçalho e valor; o valor não volta a ser exibido) e a
autoriza para o sistema com um limite de chamadas por minuto. O dono do sistema ativa em
**Conexões → APIs externas**, escolhendo um alias: a app passa a receber `EXTERNAL_API_<ALIAS>` com um
endereço local e usa esse valor como URL base, sem enviar cabeçalho de autenticação. O agente recebe
essas instruções no contexto dele e nunca vê a chave. Cada chamada aparece em **Auditoria → Chamadas a
APIs externas**. A ativação exige que o sistema rode com o agente confinado (`sandboxed`).

## Estados no portal

Todo estado aparece como um **círculo colorido com a palavra ao lado**: verde para ativo, saudável,
sincronizado, sucesso e chave configurada; âmbar para provisionando, em andamento e envio pendente;
vermelho para erro, degradada e falha; cinza para neutro ou ainda não verificado; e um ícone amarelo
para arquivado. A palavra sempre acompanha a cor. Tipo de banco, modo de acesso e capacidades de
usuário continuam como etiquetas comuns.

## Menu de Administração

Para admins, "Administração" na barra superior é um botão dividido: o rótulo abre a Administração e a
seta abre um menu com cada página (Usuários, Grupos, Provedores de LLM, Auditoria de gestão,
Guidelines e Marca) e **Bancos de dados**, que fica só dentro desse menu. Um DB Manager que não é
admin vê o botão "Bancos de dados" solto na barra e não vê a Administração. As páginas da
Administração ficam numa barra lateral retrátil, igual à do sistema (mesmo hambúrguer, modo só
ícones e preferência lembrada), e a página aberta vai para o endereço (`/admin?tab=<página>`).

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
sistemas); sem logo, aparece o nome. A aba mostra o logo sobre fundo claro e escuro, porque a imagem
não muda com o tema. O logo é servido sem sessão (a tela de login precisa dele); nada mais é público.

## Aparência

Na topbar o usuário escolhe o modo (Light, Dark ou Pastel) e a cor de destaque (Índigo, Teal, Âmbar ou Violeta). A preferência fica salva por usuário e é aplicada ao portal inteiro sem flash. Todas as 12 combinações respeitam contraste WCAG AA; ao criar componentes novos, use os tokens de `portal/appaiforge/ui/theme.py` em vez de cores fixas.
