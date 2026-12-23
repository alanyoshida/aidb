# portal-identity Specification

## Purpose

Controla quem entra no portal e o que cada usuário pode fazer: autenticação local por e-mail e senha, tipos globais de usuário (admin, editor, app_user) e grupos que concedem acesso a sistemas.

## Requirements

### Requirement: Autenticação por e-mail e senha
No modo `local`, o portal SHALL autenticar usuários com e-mail e senha locais, com senhas armazenadas apenas em forma de hash. No modo `oidc`, a autenticação dos usuários SHALL ser feita pelo IdP conforme a capability `oidc-authentication`, e e-mail e senha locais valem apenas para o admin break-glass. Nos dois modos, o login local SHALL recusar e-mail ou senha em branco, mesmo que exista uma conta cadastrada assim.

#### Scenario: Login com credenciais válidas
- **WHEN** no modo `local` um usuário ativo informa e-mail e senha corretos
- **THEN** o portal inicia sua sessão e o leva à área autenticada

#### Scenario: Login com credenciais inválidas
- **WHEN** no modo `local` um usuário informa e-mail inexistente, senha errada ou conta desativada
- **THEN** o portal rejeita o login com mensagem genérica, sem revelar qual campo falhou

#### Scenario: Página de login no modo OIDC
- **WHEN** no modo `oidc` um usuário não autenticado acessa o portal
- **THEN** o portal oferece a entrada pelo IdP e não exibe formulário de e-mail e senha

#### Scenario: Login em branco
- **GIVEN** uma conta antiga cadastrada com e-mail e senha vazios
- **WHEN** alguém envia o formulário de login em branco
- **THEN** o portal recusa com a mesma mensagem genérica e não inicia sessão

### Requirement: Sessão autenticada e logout
O portal SHALL manter a sessão do usuário autenticado até o logout ou expiração.

#### Scenario: Acesso contínuo durante a sessão
- **WHEN** um usuário autenticado navega pelo portal dentro da validade da sessão
- **THEN** permanece autenticado sem novo login

#### Scenario: Logout
- **WHEN** o usuário encerra a sessão
- **THEN** requisições posteriores com aquela sessão são recusadas e exigem novo login

### Requirement: Tipos globais de usuário
O portal SHALL atribuir a cada usuário exatamente um tipo global — `admin`, `editor` ou `app_user` — que define suas capacidades no portal inteiro. No modo `local` o tipo é atribuído pelo admin; no modo `oidc` o tipo é derivado dos papéis do token conforme a capability `oidc-authentication`.

#### Scenario: Editor cria sistema
- **WHEN** um usuário do tipo `editor` solicita a criação de um sistema
- **THEN** o portal permite e o registra como dono do sistema criado

#### Scenario: app_user não cria sistema
- **WHEN** um usuário do tipo `app_user` tenta criar um sistema ou acessar o chat de geração
- **THEN** o portal recusa com mensagem de permissão insuficiente

#### Scenario: Admin tem acesso total
- **WHEN** um usuário do tipo `admin` acessa qualquer área administrativa ou sistema
- **THEN** o portal permite o acesso

#### Scenario: Tipo vem do IdP no modo OIDC
- **WHEN** no modo `oidc` um usuário entra com o papel `editor` no token
- **THEN** ele tem o tipo `editor` no portal, sem ação do admin

### Requirement: Administração de usuários pelo admin
No modo `local`, o portal SHALL restringir a gestão de usuários (criar, editar tipo, desativar) a administradores, e criar um usuário SHALL exigir e-mail e senha preenchidos, na tela e na linha de comando. No modo `oidc`, o portal SHALL NOT oferecer criação de usuários, edição de tipo nem desativação — essas decisões pertencem ao IdP — e a lista de usuários SHALL ser somente leitura.

#### Scenario: Admin cria usuário com tipo
- **WHEN** no modo `local` um admin cria um usuário informando e-mail, senha inicial e tipo
- **THEN** o usuário é criado com aquele tipo e pode autenticar-se

#### Scenario: Não-admin tenta gerenciar usuários
- **WHEN** um usuário `editor` ou `app_user` tenta criar ou alterar usuários
- **THEN** o portal recusa a operação

#### Scenario: Gestão de usuários indisponível no modo OIDC
- **WHEN** no modo `oidc` um admin abre a administração de usuários
- **THEN** vê os usuários que já entraram, com tipo e último login, sem ações de criar, alterar tipo ou desativar

#### Scenario: Criação com campo em branco
- **WHEN** no modo `local` um admin tenta criar um usuário sem e-mail ou sem senha, ou com só espaços
- **THEN** o portal recusa, diz o que falta e nenhum usuário é criado

### Requirement: Grupos concedem acesso a sistemas
O portal SHALL permitir que administradores criem grupos e vinculem grupos a sistemas, de modo que membros de um grupo vinculado podem acessar os sistemas do grupo conforme seu tipo global. No modo `local`, a pertença a grupos é definida pelo admin no portal; no modo `oidc`, a pertença vem do claim de grupos do token, casando pelo nome exato do grupo cadastrado, conforme a capability `oidc-authentication`.

#### Scenario: Membro de grupo acessa sistema vinculado
- **WHEN** um `app_user` pertence a um grupo vinculado ao sistema X
- **THEN** ele pode usar a app gerada do sistema X

#### Scenario: Usuário sem vínculo não vê o sistema
- **WHEN** um usuário não é dono, não é admin e não pertence a grupo vinculado ao sistema X
- **THEN** o sistema X não aparece em suas listas e o acesso direto é recusado

#### Scenario: Admin cadastra grupo com nome do IdP
- **WHEN** no modo `oidc` um admin cadastra o grupo `financeiro` e o vincula ao sistema X
- **THEN** usuários cujo token traz o grupo `financeiro` passam a acessar o sistema X

#### Scenario: Sugestão de nomes vistos
- **WHEN** no modo `oidc` um admin vai cadastrar um grupo
- **THEN** o portal sugere nomes de grupos já vistos em tokens que ainda não estão cadastrados e aceita também um nome nunca visto, avisando que nenhum usuário com esse grupo entrou ainda

### Requirement: Exclusão de usuário pelo admin
No modo `local`, o portal SHALL permitir que o admin exclua um usuário após confirmação, removendo seus vínculos de grupo e transferindo a posse dos sistemas dele conforme a capability system-management. O histórico do usuário SHALL NOT impedir a exclusão, seja qual for a ação registrada. O portal SHALL recusar que o admin exclua a própria conta. No modo `oidc`, a exclusão de usuários pelo portal SHALL NOT estar disponível.

#### Scenario: Admin exclui usuário
- **WHEN** no modo `local` um admin confirma a exclusão de um usuário
- **THEN** o usuário é removido, seus vínculos de grupo são apagados e a posse de seus sistemas é transferida

#### Scenario: Histórico permanece após a exclusão
- **WHEN** um admin exclui um usuário que possui histórico (execuções, uso de tokens, checkpoints, decisões e pedidos do gate, implantações e domínios liberados)
- **THEN** o usuário é excluído e o histórico permanece, sem depender da referência à tabela de usuários, com o e-mail do usuário excluído nos registros que guardam autoria e na auditoria

#### Scenario: Exclusão indisponível no modo OIDC
- **WHEN** no modo `oidc` um admin consulta um usuário
- **THEN** não há ação de exclusão disponível

#### Scenario: Admin tenta excluir a própria conta
- **WHEN** no modo `local` um admin confirma a exclusão da própria conta
- **THEN** o portal recusa com o motivo, e a conta e a posse de seus sistemas não mudam

### Requirement: Gestão de grupos pelo admin
O portal SHALL permitir que o admin renomeie e exclua grupos e desvincule sistemas de um grupo, nos dois modos. Remover membros de um grupo SHALL estar disponível apenas no modo `local`; no modo `oidc` a lista de membros não é gerenciada pelo portal. Excluir um grupo remove seus vínculos sem excluir sistemas ou usuários. No modo `oidc`, renomear um grupo SHALL exibir aviso de que o novo nome precisa coincidir com o nome do grupo no IdP.

#### Scenario: Admin renomeia grupo
- **WHEN** um admin altera o nome de um grupo
- **THEN** o grupo passa a ter o novo nome

#### Scenario: Aviso ao renomear no modo OIDC
- **WHEN** no modo `oidc` um admin vai renomear um grupo
- **THEN** o portal avisa que usuários só casarão com o grupo se o novo nome for idêntico ao do IdP

#### Scenario: Admin remove membro
- **WHEN** no modo `local` um admin remove um usuário de um grupo
- **THEN** o usuário deixa de ser membro do grupo

#### Scenario: Admin desvincula sistema
- **WHEN** um admin desvincula um sistema de um grupo
- **THEN** os membros do grupo deixam de acessar aquele sistema

#### Scenario: Admin exclui grupo
- **WHEN** um admin confirma a exclusão de um grupo
- **THEN** o grupo e seus vínculos são removidos, preservando os sistemas e usuários

### Requirement: Modo de autenticação fixado na instalação
O portal SHALL operar em exatamente um modo de autenticação, `local` ou `oidc`, definido por configuração de implantação. O modo SHALL ser registrado no primeiro início do portal e o portal SHALL recusar-se a iniciar, com mensagem explicando a divergência, se o modo configurado for diferente do registrado. Trocar o modo de uma instalação existente não é suportado.

#### Scenario: Primeiro início registra o modo
- **WHEN** o portal inicia pela primeira vez com o modo `oidc`
- **THEN** o modo `oidc` fica registrado e o login passa a ser feito pelo IdP

#### Scenario: Modo divergente impede o início
- **WHEN** uma instalação registrada como `local` é iniciada com o modo `oidc`
- **THEN** o portal não inicia e informa que o modo configurado diverge do registrado na instalação

#### Scenario: Configuração OIDC incompleta
- **WHEN** o portal é iniciado no modo `oidc` sem emissor, client ou segredo do client configurados
- **THEN** o portal não inicia e informa qual configuração está faltando

### Requirement: Admin break-glass
O portal SHALL suportar um administrador de emergência (break-glass) definido exclusivamente pela configuração de implantação (e-mail e hash de senha), disponível nos dois modos de autenticação por uma rota de login local própria. O break-glass SHALL ter sempre o tipo `admin`, SHALL NOT pertencer a grupos e SHALL NOT poder ser editado, desativado ou excluído pela interface do portal. Sem a configuração, não há break-glass.

#### Scenario: Break-glass entra no modo OIDC
- **WHEN** no modo `oidc` o break-glass informa suas credenciais na rota de login local
- **THEN** ele entra como `admin`

#### Scenario: Break-glass removido da configuração
- **WHEN** a configuração do break-glass é removida e o portal é reiniciado
- **THEN** o login do break-glass deixa de ser aceito e suas sessões abertas são recusadas

#### Scenario: Break-glass não é gerenciável pela UI
- **WHEN** um admin tenta alterar o tipo, desativar ou excluir o break-glass pela interface
- **THEN** o portal recusa a operação

### Requirement: Proteções da sessão de emergência
O portal SHALL registrar na trilha de auditoria de gestão cada tentativa de login do break-glass, bem-sucedida ou não; SHALL exibir aviso permanente de sessão de emergência enquanto ele estiver logado; SHALL limitar a sessão do break-glass a no máximo 8 horas; e SHALL limitar por taxa as tentativas na rota de login local.

#### Scenario: Login de emergência auditado e sinalizado
- **WHEN** o break-glass entra com sucesso
- **THEN** a trilha de auditoria registra o login e a interface mostra o aviso de sessão de emergência em todas as páginas

#### Scenario: Break-glass com senha errada
- **WHEN** alguém informa o e-mail do break-glass com senha errada
- **THEN** o login é recusado com mensagem genérica e a tentativa é auditada

#### Scenario: Sessão de emergência expira
- **WHEN** passam 8 horas desde o login do break-glass
- **THEN** a sessão é encerrada e um novo login é exigido

#### Scenario: Excesso de tentativas
- **WHEN** a rota de login local recebe tentativas falhas em sequência acima do limite configurado
- **THEN** novas tentativas são recusadas temporariamente, mesmo com a senha correta

### Requirement: Retorno ao destino após o login
O portal SHALL, ao exigir login para uma página ou app do próprio portal, levar o usuário de volta a esse destino depois do login bem-sucedido, nos dois modos. Destinos fora do portal SHALL ser ignorados, levando o usuário à área autenticada.

#### Scenario: Volta à página pedida
- **WHEN** um usuário não autenticado abre uma página interna do portal, é levado ao login e entra
- **THEN** ele chega à página que tinha pedido

#### Scenario: Destino externo é ignorado
- **WHEN** o login é iniciado com destino apontando para outro site
- **THEN** depois de entrar o usuário é levado à área autenticada do portal, não ao outro site

### Requirement: Capacidade de DB Manager acumulável ao tipo
O portal SHALL suportar a capacidade de DB Manager como atributo do usuário independente do tipo global, de modo que um usuário de qualquer tipo possa tê-la sem perder as capacidades do seu tipo. Quem tem a capacidade SHALL poder gerir o catálogo de conexões de banco e as autorizações por sistema. O tipo `admin` SHALL ter essas mesmas permissões sem precisar da capacidade.

#### Scenario: Editor que também é DB Manager
- **WHEN** um usuário do tipo `editor` com a capacidade de DB Manager usa o portal
- **THEN** ele cria e gerencia sistemas como editor e também gere o catálogo de conexões

#### Scenario: DB Manager que não é editor
- **WHEN** um usuário do tipo `app_user` com a capacidade de DB Manager usa o portal
- **THEN** ele gere o catálogo de conexões e as autorizações, e continua sem poder criar sistemas nem acessar o chat de geração

#### Scenario: Admin gere o catálogo sem a capacidade
- **WHEN** um usuário do tipo `admin` sem a capacidade de DB Manager abre o catálogo de conexões
- **THEN** o portal permite todas as ações do catálogo

#### Scenario: Usuário sem a capacidade
- **WHEN** um `editor` ou `app_user` sem a capacidade de DB Manager tenta abrir o catálogo de conexões
- **THEN** o portal recusa com mensagem de permissão insuficiente, e o catálogo não aparece no seu menu

### Requirement: Concessão de DB Manager pelo admin no modo local
No modo `local`, o portal SHALL permitir que administradores concedam e retirem a capacidade de DB Manager de um usuário, ao criá-lo ou depois. No modo `oidc`, o portal SHALL NOT oferecer essa ação — a capacidade vem do IdP conforme a capability `oidc-authentication` — e SHALL apenas exibi-la na lista de usuários.

#### Scenario: Admin concede a capacidade
- **WHEN** no modo `local` um admin marca um usuário `editor` como DB Manager
- **THEN** o usuário passa a gerir o catálogo de conexões, mantendo o tipo `editor`

#### Scenario: Admin retira a capacidade
- **WHEN** no modo `local` um admin retira a capacidade de DB Manager de um usuário
- **THEN** o usuário deixa de acessar o catálogo, e as conexões e autorizações que ele criou permanecem

#### Scenario: Não-admin não concede
- **WHEN** um DB Manager que não é admin tenta conceder a capacidade a outro usuário
- **THEN** o portal recusa a operação

#### Scenario: Somente leitura no modo OIDC
- **WHEN** no modo `oidc` um admin abre a administração de usuários
- **THEN** vê quais usuários são DB Managers, sem ação para conceder ou retirar a capacidade

### Requirement: Configuração técnica da app restrita ao admin
O portal SHALL permitir somente a admins, em qualquer app: configurar o repositório git, seu token e suas branches, resolver conflitos com ele, escolher provedor e modelo de LLM, revogar o acesso ao LLM, controlar a rede e os domínios, ver o código gerado, a auditoria e o uso de tokens, excluir versões do histórico, arquivar e excluir a app.

#### Scenario: Admin configura app de outra pessoa
- **WHEN** um admin abre uma app da qual não é dono
- **THEN** tem acesso a toda a configuração técnica dela

#### Scenario: Dono não vê a configuração técnica
- **WHEN** um editor que não é admin abre uma app da qual é dono
- **THEN** a tela não oferece nenhuma dessas ações nem mostra seus dados

#### Scenario: DB Manager não ganha configuração técnica
- **WHEN** um editor com a capacidade de DB Manager abre uma app da qual é dono
- **THEN** a tela não oferece a configuração técnica

### Requirement: Ações do dono da app
O portal SHALL permitir ao dono de uma app, e a admins: conversar com o agente, mudar nome e capa, criar e restaurar versões, ligar e desligar bancos e APIs externas autorizados, guardar ou descartar alterações não salvas, enviar para aprovação, implantar versões de uma app só implantação e fazer pedidos ao administrador.

#### Scenario: Dono usa as ações do dia a dia
- **WHEN** um editor abre uma app da qual é dono
- **THEN** consegue conversar, ligar um banco autorizado, restaurar uma versão e enviar para aprovação

#### Scenario: Membro de grupo não gerencia
- **WHEN** um usuário com acesso à app só por grupo tenta uma dessas ações
- **THEN** o portal recusa com mensagem de permissão insuficiente

### Requirement: Permissão conferida além da tela
Toda ação de gestão de uma app SHALL ter a permissão de quem a pede conferida no momento em que é executada, independentemente do que a tela ofereceu. Uma ação sem permissão SHALL ser recusada sem efeito, e a falta de identificação de quem pede SHALL ser tratada como falta de permissão. Operações automáticas do próprio portal SHALL continuar funcionando sem uma pessoa.

#### Scenario: Permissão perdida com a tela aberta
- **WHEN** um admin deixa de ser admin com os ajustes técnicos de uma app abertos e aciona o arquivamento
- **THEN** o portal recusa e a app continua ativa

#### Scenario: Ação técnica pedida pelo dono
- **WHEN** um pedido para mudar a rede de uma app chega em nome do dono, que não é admin
- **THEN** o portal recusa e a configuração não muda

#### Scenario: Envio automático continua
- **WHEN** uma execução do agente pedida pelo dono termina numa app com repositório ativo
- **THEN** a versão é registrada e enviada ao repositório sem exigir permissão de admin

### Requirement: Login não revela contas pelo tempo de resposta
O login local SHALL calcular o hash da senha também quando o e-mail não corresponde a nenhuma conta, de modo que o tempo de resposta não distinga conta existente de inexistente.

#### Scenario: E-mail inexistente
- **WHEN** alguém tenta entrar com um e-mail que não existe
- **THEN** o portal calcula um hash de descarte antes de recusar, com a mesma mensagem genérica

### Requirement: Respostas do portal endurecidas
Toda resposta do portal SHALL levar `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN` e `Referrer-Policy: same-origin`, e `Strict-Transport-Security` quando o endereço público é HTTPS. O portal SHALL NOT publicar a documentação automática da API (`/docs`, `/redoc`, `/openapi.json`).

#### Scenario: Página de login
- **WHEN** um visitante sem sessão abre `/login`
- **THEN** a resposta traz os três cabeçalhos

#### Scenario: Documentação da API
- **WHEN** alguém acessa `/openapi.json`
- **THEN** o portal responde 404

### Requirement: Conversa só abre para o dono
A tela de chat SHALL conferir que a conversa pertence ao sistema aberto e ao usuário da sessão ao trocar de conversa e ao renomear, mesmo quando o identificador chega pelo navegador.

#### Scenario: Identificador de conversa de outro usuário
- **WHEN** o navegador envia o identificador de uma conversa de outro usuário
- **THEN** a tela não carrega o histórico nem altera o título

### Requirement: Logout só por POST
`/auth/logout` MUST aceitar apenas POST e MUST responder a GET com 405, sem encerrar a sessão.

#### Scenario: Link para o logout em outra página
- **WHEN** o navegador de um usuário logado abre `/auth/logout` por GET
- **THEN** a sessão continua válida

### Requirement: Permissão de administrador conferida na hora
As operações de administração de usuários e grupos MUST conferir no banco, no momento da operação, que o autor está ativo e é administrador.

#### Scenario: Administrador rebaixado com a tela aberta
- **WHEN** um administrador rebaixado a editor tenta criar um usuário numa tela aberta antes do rebaixamento
- **THEN** a operação é recusada

### Requirement: Custo do hash de senha
O portal MUST gerar hashes de senha com scrypt N=2^17, r=8, p=1. Hashes de custo menor MUST continuar valendo e MUST ser regravados no custo atual no próximo login bem-sucedido da conta, exceto o do admin de emergência.

#### Scenario: Login com hash antigo
- **WHEN** uma conta com hash de custo menor entra com a senha certa
- **THEN** o login é aceito e o hash da conta passa ao custo atual

#### Scenario: Senha errada
- **WHEN** a senha informada está errada
- **THEN** o hash da conta não muda

### Requirement: Sessão expira por inatividade
Uma sessão MUST deixar de valer depois de 12 horas sem uso, valor configurável, mesmo dentro do prazo total. O limite MUST valer também para a identidade guardada em uma tela aberta.

#### Scenario: Sessão parada
- **WHEN** uma sessão fica mais de 12 horas sem uso
- **THEN** o próximo pedido com ela é tratado como não autenticado

#### Scenario: Sessão em uso
- **WHEN** uma sessão é usada antes do limite
- **THEN** a contagem de inatividade recomeça

### Requirement: Troca periódica do token de sessão
O portal SHALL trocar o token do cookie de sessão a cada 24 horas (configurável, `0` desliga), quando o navegador abre uma página, sem estender o prazo total da sessão. O token anterior SHALL valer por mais 12 horas, para as abas já abertas, e depois disso SHALL ser recusado.

#### Scenario: Página aberta depois do prazo
- **WHEN** o usuário abre uma página do portal com um token de mais de 24 horas
- **THEN** a resposta traz um cookie novo, e o usuário segue na mesma sessão

#### Scenario: Token antigo depois da tolerância
- **WHEN** alguém apresenta o token anterior mais de 12 horas depois da troca
- **THEN** o portal o recusa

#### Scenario: Sair com uma aba antiga
- **WHEN** o usuário sai do portal numa aba que ainda usa o token anterior
- **THEN** a sessão é encerrada para os dois tokens

### Requirement: Política de conteúdo nas páginas do portal
O portal SHALL enviar em toda resposta uma política de conteúdo que só permite carregar recursos, conectar e enviar formulários para a própria origem.

#### Scenario: Imagem externa numa resposta do agente
- **WHEN** uma mensagem do chat contém uma imagem hospedada em outro site
- **THEN** o navegador não a busca
