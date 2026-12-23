## ADDED Requirements

### Requirement: Entrada da app sem token na URL
`/entry/<slug>` MUST conferir login e acesso ao sistema e redirecionar para `/apps/<slug>/` sem nenhum token de identidade na URL. A identidade MUST chegar à app apenas pelo cabeçalho que o edge injeta.

#### Scenario: Usuário com acesso abre a app
- **WHEN** um usuário logado com acesso ao sistema abre `/entry/erp`
- **THEN** é redirecionado para `/apps/erp/`, sem parâmetros na URL

#### Scenario: Usuário sem sessão
- **WHEN** alguém sem sessão abre `/entry/erp`
- **THEN** é redirecionado para o login
