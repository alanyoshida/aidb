# app-serving Specification

## Purpose

Define como a app gerada de cada sistema fica disponível dentro do portal: publicação em `/apps/{slug}` com reinício automático, controle de acesso pelos usuários do portal, propagação da identidade logada e sinalização de saúde.

## Requirements

### Requirement: Publicação da app em `/apps/{slug}`
O portal SHALL publicar a app gerada de cada sistema ativo no caminho `/apps/{slug}` assim que a app estiver sadia, mantendo o endereço estável enquanto o sistema existir.

#### Scenario: App no ar após geração
- **WHEN** o agente gera a primeira versão da app e ela fica sadia
- **THEN** a app passa a responder em `/apps/{slug}` do portal

#### Scenario: Reinício automático após edição
- **WHEN** o agente altera arquivos da app em uma execução
- **THEN** a app reinicia com o novo código e volta a responder no mesmo caminho

### Requirement: Acesso restrito a usuários com acesso ao sistema
O portal SHALL verificar, em cada requisição a `/apps/{slug}` (incluindo conexões WebSocket), se ela vem de uma sessão válida do portal com acesso ao sistema — dono, admins e membros de grupos vinculados —, nos dois modos de autenticação. Com sessão mas sem acesso, o portal SHALL recusar com mensagem de permissão insuficiente.

#### Scenario: app_user de grupo acessa a app
- **WHEN** um `app_user` membro de grupo vinculado abre `/apps/{slug}`
- **THEN** a app carrega com a identidade dele

#### Scenario: Usuário sem acesso é recusado
- **WHEN** um usuário logado sem vínculo com o sistema abre `/apps/{slug}`
- **THEN** o portal recusa com mensagem de permissão insuficiente

#### Scenario: Usuário não logado abre o link da app
- **WHEN** um usuário sem sessão abre `/apps/{slug}/relatorios`
- **THEN** é levado ao login e, depois de entrar com acesso ao sistema, chega a `/apps/{slug}/relatorios`

#### Scenario: Usuário logado entra direto
- **WHEN** um usuário já logado no portal, com acesso ao sistema, abre `/apps/{slug}` diretamente
- **THEN** a app carrega sem novo login e sem passar pela página do sistema no portal

#### Scenario: Logout alcança a app
- **WHEN** um usuário faz logout no portal e recarrega a app que estava aberta
- **THEN** a app não carrega e ele é levado ao login

#### Scenario: Acesso revogado alcança a app
- **WHEN** o grupo que dava acesso ao sistema é desvinculado ou deixa de constar para o usuário
- **THEN** a próxima requisição dele à app é recusada

### Requirement: Identidade do usuário propagada à app
O portal SHALL entregar à app gerada, em cada requisição autorizada, a identidade do usuário como um JWT assinado com segredo exclusivo daquele sistema e com audiência restrita àquela app, contendo identificador, e-mail, tipo global e grupos do usuário, com validade curta.

#### Scenario: App identifica o usuário
- **WHEN** um usuário com acesso abre a app do sistema
- **THEN** a app o reconhece pelo identificador, tipo e grupos recebidos do portal

#### Scenario: Identidade de outra app
- **WHEN** chega à app do sistema X uma identidade emitida para o sistema Y
- **THEN** a app recusa a identidade

#### Scenario: Token de identidade inválido
- **WHEN** uma requisição chega à app com identidade inválida, expirada ou ausente
- **THEN** a app recusa a requisição

#### Scenario: Cliente tenta forjar a identidade
- **WHEN** um cliente envia à `/apps/{slug}` uma identidade forjada junto da requisição
- **THEN** a app recebe apenas a identidade emitida pelo portal para a sessão verificada, ou a requisição é recusada

### Requirement: Saúde da app visível no portal
O portal SHALL monitorar a saúde da app de cada sistema e exibir seu estado (rodando, fora do ar, com erro) na página do sistema, incluindo reinício com backoff em caso de falha.

#### Scenario: App fora do ar sinalizada
- **WHEN** a app de um sistema não responde ao health check
- **THEN** o sistema exibe estado de erro na página do sistema

#### Scenario: Recuperação automática
- **WHEN** a app falha e volta a responder após reinício com backoff
- **THEN** o estado do sistema volta a "rodando" sem intervenção

### Requirement: Login a partir do link da app
Sem sessão válida, o usuário SHALL ser levado ao login e, depois de entrar, de volta ao endereço da app que pediu.

#### Scenario: Usuário sem sessão abre a página inicial da app
- **WHEN** um usuário sem sessão abre `/apps/{slug}`
- **THEN** é levado ao login e, depois de entrar com acesso ao sistema, volta a `/apps/{slug}`

### Requirement: Fim da sessão e do acesso alcança a app
Encerrar a sessão no portal ou perder o acesso ao sistema SHALL refletir-se na app já na requisição seguinte.

#### Scenario: Conexão em tempo real depois do logout
- **WHEN** um usuário faz logout no portal e a app aberta tenta abrir uma nova conexão WebSocket
- **THEN** a conexão é recusada

### Requirement: Identidade validada pela app
A app SHALL validar assinatura, audiência e validade a cada requisição e tratar a identidade validada como o usuário da requisição, sem manter sessão própria que sobreviva ao fim da sessão no portal. Uma identidade emitida para uma app SHALL NOT ser aceita por outra app.

#### Scenario: Cada requisição com o seu usuário
- **WHEN** dois usuários com acesso usam a mesma app ao mesmo tempo
- **THEN** a app trata cada requisição como do usuário da identidade validada que a acompanha

### Requirement: Identidade do cliente não chega à app
Identidade enviada pelo cliente SHALL NOT chegar à app sem ter sido emitida pelo portal para aquela requisição.

#### Scenario: Identidade enviada sem sessão
- **WHEN** um cliente sem sessão do portal envia uma identidade junto da requisição a `/apps/{slug}`
- **THEN** a requisição não chega à app e o usuário é levado ao login

### Requirement: Rota da app casa o caminho por segmento
A rota de uma app MUST atender `/apps/<slug>` e o que vem depois de `/apps/<slug>/`, e MUST NOT atender caminhos de outro slug que apenas comecem com o mesmo texto.

#### Scenario: Slugs com prefixo em comum
- **WHEN** existem as apps `pets` e `pets-prod` e chega um pedido para `/apps/pets-prod/`
- **THEN** só a rota de `pets-prod` o atende

### Requirement: Entrada da app sem token na URL
`/entry/<slug>` MUST conferir login e acesso ao sistema e redirecionar para `/apps/<slug>/` sem nenhum token de identidade na URL. A identidade MUST chegar à app apenas pelo cabeçalho que o edge injeta.

#### Scenario: Usuário com acesso abre a app
- **WHEN** um usuário logado com acesso ao sistema abre `/entry/erp`
- **THEN** é redirecionado para `/apps/erp/`, sem parâmetros na URL

#### Scenario: Usuário sem sessão
- **WHEN** alguém sem sessão abre `/entry/erp`
- **THEN** é redirecionado para o login

### Requirement: Cabeçalhos de segurança nas respostas das apps
A borda SHALL acrescentar a toda resposta de `/apps/<slug>` os cabeçalhos que impedem o navegador de adivinhar o tipo do conteúdo, de abrir a app em moldura de outro site e de enviar o endereço completo a outros sites, nos dois drivers e nos dois modos de roteamento, qualquer que seja a resposta da app.

#### Scenario: Resposta da app sem os cabeçalhos
- **WHEN** a app gerada responde sem definir esses cabeçalhos
- **THEN** a resposta que chega ao navegador os contém
