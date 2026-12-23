## Context

`delete_user` listava à mão as tabelas a desvincular. `deployments`, `gate_requests` e
`allowed_domains` entraram no modelo depois e ficaram de fora.

## Goals / Non-Goals

**Goals:** fechar o acesso em branco; excluir qualquer usuário comum sem erro; não repetir o
esquecimento na próxima tabela.

**Non-Goals:** validar formato de e-mail ou força de senha; remover contas em branco sozinho.

## Decisions

- **D1 — Validação em `auth.create_user`.** É o ponto por onde passam a tela e a linha de comando.
  Validar só na tela deixaria o `create-admin` aberto.
- **D2 — Recusa também em `authenticate`.** Corrige as instalações que já tenham a conta. A resposta é
  a mesma de credencial inválida. Só a senha vazia é recusada; uma senha antiga feita de espaços
  continua valendo, para não trancar ninguém.
- **D3 — Desvincular pelas chaves estrangeiras do modelo.** Toda coluna opcional que aponta para
  `users` vira nula. As obrigatórias (grupos, sessões, conversas e posse de apps) seguem com
  tratamento próprio, e um teste falha se surgir outra.
- **D4 — Sem coluna nova de e-mail.** A autoria da implantação já está na auditoria (`deploy.run`),
  com o e-mail. O autor de um domínio liberado não é exibido em lugar nenhum.
- **D5 — Recusar a exclusão da própria conta.** As apps seriam transferidas para quem está sendo
  excluído, e a auditoria apontaria para um usuário que não existe mais.

## Risks / Trade-offs

- [Script que chama `create-admin` com senha vazia passa a falhar] → é o efeito desejado; a saída diz
  o que falta e o código de saída é 1.
