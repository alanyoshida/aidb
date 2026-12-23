# Design

## Context

A motivação está em `proposal.md`. O que molda a solução:

- `rbac.can_manage_system` (dono ou admin) é a única regra de gestão de uma app. O GitNexus a marca como CRITICAL: 12 usos diretos e 17 processos (índice 42 commits atrás do HEAD).
- Só parte dos serviços confere a permissão. Não conferem: 8 ações de `git_sync.py` (`push_now`, `sync_now`, `save_unsaved`, `discard_unsaved`, `resolve_in_workspace`, `cancel_resolution`, `adopt_remote`, `check_api_token`), 4 de `services/network_policy.py`, 3 de `checkpoints.py` (`record_checkpoint`, `delete_checkpoint`, `rollback`), `archive_system` e `delete_system`.
- `push_now` e `record_checkpoint` também são chamadas pela fila do agente, sem uma pessoa na tela.
- A configuração do Git pertence à app (`SystemGitRemote`), não a quem a cadastrou.
- `UnsavedChanges` impede a execução do agente e manda a pessoa à aba Repositório, que sai do editor.
- `external_secrets.deactivate` apaga o alias da autorização. `connections.deactivate` o preserva.
- O portal guarda `last_mr_url`, mas não o estado do merge request, e não envia e-mail.
- `ui/sidebar.py` atende a app e a Administração; `/databases` usa abas no topo.

## Goals / Non-Goals

**Goals:**
- Uma regra de permissão por tipo de ação, conferida no serviço.
- Nenhuma app para de funcionar na atualização, e nenhum editor fica preso num estado que só o admin resolve sem ter como avisar.

**Non-Goals:**
- Mudar o significado de `can_manage_system`.
- Mudar o que o agente e a app recebem no container.
- Refazer o conteúdo das telas técnicas: elas mudam de lugar e de público.

## Decisions

### D1. Uma regra nova, `can_configure_system`, ao lado da atual

`rbac.can_configure_system(user, system)` devolve verdadeiro só para admin. Recebe a app mesmo sem usá-la hoje, para que uma capacidade técnica futura caiba na mesma função. `can_manage_system` continua sendo dono ou admin.

- *Alternativa: mudar `can_manage_system` para só admin.* Tiraria do dono ações que ficam com ele e teria alcance crítico.
- *Alternativa: conferir `user.is_admin` em cada lugar.* Espalha a regra e dificulta criar a capacidade depois.

### D2. Conferência no serviço, com caminho interno separado

Cada ação de pessoa recebe `actor` obrigatório e confere a regra na primeira linha. Onde a mesma função serve à fila do agente, a parte sem conferência vira função interna (`_push`, `_record`) e só a ação pública confere. Um `actor` ausente não pode significar "permitido" nas ações novas.

| Regra | Ações |
|---|---|
| `can_configure_system` | `git_remote.*` (configuração), `git_sync.activate/push_now/sync_now/resolve_in_workspace/cancel_resolution/adopt_remote/check_api_token`, `network_policy.*` de escrita, `set_provider`, `revoke_inference_access`, `revoke_session_inference`, `delete_checkpoint`, `archive_system`, `delete_system`, `deploy.update_settings`, `deploy.rotate_webhook_secret` |
| `can_manage_system` | `rename_system`, capa, `record_checkpoint` manual, `rollback`, ligar e desligar bancos e APIs, dispensar avisos, `request_promotion`, `save_unsaved`, `discard_unsaved`, `deploy.deploy_by_user`, pedidos ao admin |
| `can_manage_catalog` | autorizar, definir alias e modo, revogar |

Um teste unitário percorre essa tabela com dono, admin, membro de grupo e terceiro.

### D3. Tela da app sem barra lateral

A área principal mostra a conversa; ao lado, o painel "Sua app" com os cartões "Bancos de dados", "Publicação" e "Versões". APIs externas autorizadas entram no primeiro cartão. Nome e capa abrem por um botão de lápis ao lado do nome.

- **Lista de conversas:** vira uma gaveta aberta pelo botão "Conversas", em qualquer largura. É o comportamento que o chat já tem abaixo de 700 px, e devolve à conversa a largura que o painel ocupa.
- **Abaixo de 1024 px:** o painel fica fechado e abre sobre a conversa pelo botão "Sua app".
- **App só implantação:** a área principal mostra as versões e o histórico de implantações, e o painel mostra só os bancos.

### D4. "Ajustes técnicos" na mesma página

O botão, só do admin, abre uma gaveta com seis entradas: Git e branches (ou Repositório e implantação automática), Modelo de LLM, Rede e domínios, Código, Auditoria, e Arquivar e excluir. Escolher uma troca a área principal por ela, com "Voltar à conversa". Código e auditoria precisam da largura toda, por isso não ficam dentro da gaveta.

A seção continua em `?tab=`. Os ids `repo`, `editor`, `net` e `audit` são mantidos; `model` e `lifecycle` são novos. Qualquer outro valor, ou um id técnico pedido por quem não é admin, abre a conversa. O servidor não monta a gaveta nem as seções para quem não é admin.

### D5. Alias e modo na autorização; o teto deixa de existir

Com a mesma pessoa definindo teto e modo, dois campos só gerariam dúvida. A autorização passa a ter um modo. `max_mode` continua na tabela, sempre igual a `mode`, para que voltar à versão anterior do portal funcione; a remoção da coluna fica para outra change.

- O alias passa a ser único entre todas as autorizações da app, ativas ou não. Senão o editor poderia ligar uma chave e receber um conflito que não consegue resolver.
- O alias não muda com a conexão ativa, como hoje.
- Mudar o modo vale na hora e reinicia a app quando a conexão está ativa. Reduzir avisa o dono, como hoje.
- `external_secrets.deactivate` deixa de apagar o alias.

*Alternativa: manter teto e modo na tela do catálogo.* Preserva os testes atuais, mas mantém uma distinção sem uso.

### D6. Estado da aprovação

`SystemGitRemote` ganha `mr_iid`, `mr_state`, `mr_sha`, `mr_sent_at` e `mr_checked_at`. O portal consulta o GitLab com o token da app quando a tela é aberta e a cada 60 segundos enquanto ela estiver visível, com no máximo uma consulta por minuto por app. A consulta roda fora da requisição da página: a tela mostra o último estado conhecido e se atualiza depois.

"Versões novas" são os checkpoints posteriores a `mr_sha` no histórico local. Contar commits que faltam na branch de destino falharia em merges com squash.

`request_promotion` passa a tentar o envio pendente antes de abrir o merge request, porque "Enviar agora" sai do editor. Sem token, ou com o token recusado, continua a devolver o link de criação, sem acompanhamento de estado.

### D7. Pedidos ao administrador

Tabela `admin_requests`: app, motivo (`git_setup` ou `git_conflict`), autor, data, encerramento e quem encerrou. Um índice único parcial permite só um pedido aberto por app e motivo.

- O pedido `git_setup` encerra quando o vínculo é ativado (ou, na app só implantação, quando a conexão é confirmada). O `git_conflict` encerra quando a divergência acaba. O admin também pode dispensar.
- O contador aparece na engrenagem e os pedidos no topo do menu, cada um com link para `?tab=repo` da app. A opção A não tem página "Apps e Git", então o menu é o lugar da lista.
- O contador é lido na montagem da página e atualizado a cada 60 segundos.

### D8. Engrenagem e barra lateral com dois grupos

`ADMIN_PAGES` passa a ser uma lista de grupos com páginas, usada pelo menu e pela barra lateral. `render_sidebar` recebe grupos. As páginas de Administração e de Banco de dados seguem em `/admin` e `/databases`, esta com `?tab=catalog` ou `?tab=degraded`; escolher uma página do outro grupo navega até a outra rota.

- Abrir um grupo fecha o outro. O grupo da página atual começa aberto.
- No modo só de ícones não há acordeão: os ícones dos dois grupos aparecem, separados por uma linha.
- Quem é DB Manager e não é admin vê a engrenagem e a barra lateral só com o grupo Banco de dados.

### D9. Guardar ou descartar dentro da conversa

Quando a execução é impedida por alterações não salvas, a conversa mostra um aviso com "Guardar" e "Descartar" (com confirmação). O aviso é desenhado a partir de `unsaved_blocked`, e não só da mensagem da execução, para sobreviver ao recarregamento. O pedido que foi impedido volta ao campo de mensagem.

### D10. ADR 0038

A divisão entre dono e admin e o fim do teto alteram as ADRs 0014 e 0036. A ADR 0038 registra as duas decisões. O texto do `AGENTS.md` que cita 0019 como o próximo número está desatualizado e é corrigido junto.

## Risks / Trade-offs

- [O admin vira gargalo para ligar apps ao GitLab] → pedido com contador (D7), e `can_configure_system` pronta para uma capacidade futura (D1).
- [Um portal com poucos admins e editores técnicos perde autonomia] → registrar nas notas da versão, com a lista do que muda.
- [Uma ação nova esquece a conferência] → teste unitário da tabela de D2.
- [A conversa perde largura para o painel] → lista de conversas em gaveta (D3) e verificação visual em 1280, 1024, 768 e 360 px.
- [Token pessoal de um editor deixa de valer se a conta sair do GitLab] → já acontece hoje; a documentação passa a recomendar token de projeto.
- [Consulta ao GitLab lenta ou fora do ar] → a tela usa o último estado e informa a hora da última consulta (D6).
- [`system_detail.py` e `chat.py` são grandes e muito alterados] → mover sem reescrever, em etapas com E2E verde entre elas.

## Migration Plan

1. Uma migração encadeada a `e3f4a5b6c7d8`:
   - cria `admin_requests` e as colunas de D6;
   - preenche `alias` e `alias_key` das autorizações de banco e de API externa que não têm alias, a partir do nome no catálogo, com sufixo numérico em caso de conflito na mesma app;
   - iguala `max_mode` a `mode` em todas as autorizações. O modo em vigor nas conexões ativas não muda.
2. Autorizações inativas que já tiveram alias o mantêm, mesmo repetido. A tela do catálogo aponta a repetição, e ligar a segunda é recusado com a orientação de falar com quem gere o catálogo.
3. Nenhum container é recriado pela migração.
4. Para voltar atrás: a migração reversa remove a tabela e as colunas novas. Aliases preenchidos e o teto igualado permanecem, e a versão anterior os aceita.
