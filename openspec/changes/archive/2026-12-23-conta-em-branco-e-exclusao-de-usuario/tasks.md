## 1. Conta em branco

- [x] 1.1 Testes que reproduzem criação e login em branco
- [x] 1.2 Exigir e-mail e senha em `auth.create_user` e tratar o erro no `create-admin`
- [x] 1.3 Recusar e-mail ou senha em branco em `auth.authenticate`

## 2. Exclusão de usuário

- [x] 2.1 Testes que reproduzem a falha com histórico e com a própria conta
- [x] 2.2 Desvincular pelas chaves estrangeiras do modelo em `delete_user`
- [x] 2.3 Recusar a exclusão da própria conta e mostrar o motivo na tela

## 3. Verificação

- [x] 3.1 Suíte unitária e BDD, `openspec validate --strict` e `detect_changes`
- [x] 3.2 Conferir a tela de usuários no navegador
