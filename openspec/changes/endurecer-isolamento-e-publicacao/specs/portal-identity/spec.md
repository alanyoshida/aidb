## ADDED Requirements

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
