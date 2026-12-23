# Proposal

## Why

O editor é uma pessoa não técnica, mas a tela da app lhe entrega as mesmas 8 seções do admin, com chave SSH, token do GitLab, branches, rede e auditoria. Além disso, 17 ações de gestão dependem só da tela para barrar quem não pode, o que deixa de bastar quando dois perfis usam a mesma tela.

## What Changes

**Permissões**

- **BREAKING** A configuração técnica de uma app passa a ser só do admin: Git (endereço, chave, token, branches, envio manual, conflitos), provedor e modelo de LLM, rede e domínios, código gerado, auditoria e uso de tokens, revogação do acesso ao LLM, exclusão de versões e arquivamento.
- O editor dono continua a criar apps, conversar, dar nome e capa, criar e restaurar versões, ligar e desligar bancos e APIs externas autorizados e enviar para aprovação.
- **BREAKING** O alias e o modo de acesso de um banco passam a ser definidos por quem gere o catálogo, ao autorizar. O alias de uma API externa passa a ser definido pelo admin. O dono só liga e desliga. O teto de modo, separado do modo vigente, deixa de existir.
- Numa app só implantação, o dono continua a implantar e a voltar versões. A ligação ao repositório, o webhook e o modo automático ficam com o admin.
- Toda ação de gestão de uma app passa a conferir a permissão no serviço, não só na tela.

**Tela da app (opção A, "Conversa em foco")**

- A tela da app perde a barra lateral: fica a conversa e, ao lado, o painel "Sua app" com bancos, publicação e versões.
- O admin vê também "Ajustes técnicos", que reúne o que saiu do editor.
- "Solicitar promoção" vira "Enviar para aprovação", com o estado do merge request na tela. Sem Git configurado, o editor pede a ligação ao administrador por um botão.
- A escolha entre guardar e descartar alterações não salvas passa para dentro da conversa.

**Navegação da administração**

- O botão "Administração" da barra superior dá lugar a uma engrenagem, com um menu que lista as páginas de Administração e de Banco de dados e os pedidos dos editores.
- A barra lateral mostra sempre os dois grupos, Administração e Banco de dados, em acordeão, inclusive na página de bancos.

Fora de escopo: uma capacidade técnica separada do admin, visão de todas as apps numa página ("Apps e Git"), desarquivar uma app, transferir a posse de uma app, aviso por e-mail e mudanças na tela de quem só consome apps.

## Capabilities

### New Capabilities
- `admin-requests`: pedidos do dono de uma app ao administrador, com contador na navegação e encerramento quando o motivo deixa de existir.

### Modified Capabilities
- `portal-identity`: configuração técnica só do admin, ações do dono e conferência da permissão no serviço.
- `system-navigation`: a barra lateral da app dá lugar à conversa com o painel "Sua app" e aos "Ajustes técnicos".
- `portal-navigation`: engrenagem na barra superior e barra lateral com dois grupos em acordeão.
- `system-git-remote`: configuração e conflitos só do admin, envio para aprovação pelo dono, estado da aprovação e alterações não salvas decididas na conversa.
- `db-connection-access`: alias e modo definidos na autorização, e ativação por uma chave.
- `db-connections`: dados que o dono vê de cada conexão, sem o teto.
- `db-bigquery`: modos aceitos na autorização, sem o teto.
- `external-secret-access`: alias definido pelo admin e preservado ao desligar.
- `deploy-only-system`: ligação ao repositório e modo automático só do admin; o dono implanta e volta versões.
- `system-management`: provedor e modelo de LLM escolhidos só pelo admin.
- `container-lifecycle`: arquivamento só pelo admin, com confirmação.
- `https-forward-proxy`: controles de rede só do admin.
- `workspace-viewer`: código gerado visível só ao admin, nos "Ajustes técnicos".
- `management-audit`: trilha de cada app visível só ao admin, sem o teto de modo.
- `destructive-gate`: histórico do gate visível só ao admin.
- `agent-harness`: uso de tokens visível só ao admin.

## Impact

- **Código do portal:** `rbac.py`; `git_sync.py`, `checkpoints.py`, `deploy.py`, `provisioning.py`; `services/` (`git_remote`, `connections`, `external_secrets`, `network_policy`, `systems`); `ui/` (`system_detail`, `chat`, `deploy_tab`, `external_apis_system`, `external_secrets_admin`, `databases`, `admin`, `sidebar`, `common`, `system_create`, `theme`).
- **Dados:** uma migração Alembic com a tabela de pedidos, os campos do estado da aprovação, o alias das autorizações nunca ativadas e o teto igualado ao modo.
- **Quem já usa:** Git configurado, bancos ativos, aliases e variáveis de ambiente continuam iguais. Editores técnicos perdem o acesso a Git, código, rede e auditoria das próprias apps.
- **Endereços:** `/admin?tab=` e `/databases` continuam valendo. Um link antigo para uma seção técnica abre a conversa para quem não é admin.
- **Testes e documentação:** E2E de GitLab, bancos, menu e sistemas; unitários de RBAC e de seções; `docs/gitlab.md`, `guia-de-uso.md`, `seguranca.md`, `operacao.md` e a ADR 0038.
