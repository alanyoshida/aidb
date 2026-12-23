## MODIFIED Requirements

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
