## Why

O portal aceita criar uma conta com e-mail e senha vazios; se ela existir, basta enviar o formulário
de login em branco para entrar. E excluir um usuário que já implantou uma versão, liberou um domínio
ou decidiu um pedido do gate falha com erro do banco, porque a exclusão não desvincula essas tabelas.

## What Changes

- Criar conta exige e-mail e senha preenchidos, na tela de usuários e no `appaiforge create-admin`.
- O login recusa e-mail ou senha em branco, mesmo que uma conta assim tenha sido criada antes.
- Excluir um usuário desvincula toda referência opcional a ele, em qualquer tabela do histórico.
- O admin não exclui a própria conta: a operação já falhava com erro do banco e passa a ser recusada
  com mensagem clara.
- A tela de usuários mostra o motivo quando a exclusão é recusada.

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities

- `portal-identity`: e-mail e senha obrigatórios na criação e no login; exclusão cobre todo o
  histórico e não vale para a própria conta.

## Impact

- `portal/appaiforge/auth.py`, `cli.py`, `services/directory.py`, `ui/admin.py`. Sem migração.
- Contas em branco que já existam deixam de entrar e podem ser excluídas pela tela de usuários.
