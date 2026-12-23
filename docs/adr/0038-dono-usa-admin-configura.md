# 0038 — O dono usa e publica a app; o admin cuida do que é técnico

* Status: aceito
* Data: 2026-12-22
* Decidida em: change `permissoes-e-conversa-em-foco`
* Relacionada: emenda a [ADR 0014](0014-rbac-com-tipos-globais-de-usuario.md) (o que o editor dono pode
  fazer) e a [ADR 0036](0036-catalogo-de-conexoes-autorizacao-e-ativacao.md) (quem define alias e modo);
  [ADR 0029](0029-repositorio-remoto-por-retransmissao-no-portal.md) (repositório remoto);
  [ADR 0030](0030-sistema-so-implantacao-no-portal-de-producao.md) (sistema só implantação)

## Contexto

O dono de uma app fazia tudo nela: chave de implantação, endereço e branches do GitLab, token de API,
domínios liberados, provedor de LLM, alias e modo de cada banco. Quem constrói apps pelo chat, na maior
parte, não conhece esses termos. A tela mostrava oito seções a quem usa duas ou três, e parte dos serviços
nem conferia a permissão, porque só a tela a aplicava.

## Decisão

**Duas regras, conferidas no serviço.** `can_manage_system` continua valendo para dono ou admin.
`can_configure_system` é nova e vale só para admin. Toda ação de uma pessoa recebe quem a fez e confere a
regra antes de qualquer efeito; sem autor, é recusada. A fila do agente usa caminhos internos, sem pessoa.

**Do dono:** conversar com o agente, ligar e desligar bancos e APIs já autorizados, guardar e restaurar
versões, enviar para aprovação, decidir sobre alterações não salvas, nome e capa, e implantar versões num
sistema só implantação, também em produção.

**Do admin:** repositório e token, sincronização e divergência, rede e domínios, provedor de LLM e
revogação de inferência, código, auditoria, excluir versões, arquivar e excluir a app, implantação
automática e webhook.

**O dono pede, o admin resolve.** Onde o dono depende de um admin (ligar ao GitLab, resolver um conflito),
o portal registra um pedido, um por app e motivo, que aparece na engrenagem dos admins e se encerra quando
a situação acaba.

**Quem autoriza define tudo; o teto deixa de existir.** O DB Manager (ou o admin, nas APIs externas) escolhe
o alias e o modo ao autorizar. O dono só liga e desliga. O alias é único entre todas as autorizações da app,
ligadas ou não, e só muda com a conexão desligada.

## Alternativas consideradas

- **Restringir `can_manage_system` a admin** — descartada: tiraria do dono ações que são dele.
- **Esconder na tela sem conferir no serviço** — descartada: o servidor continuaria aceitando a ação.
- **Capacidade "técnico" no usuário, como o DB Manager** — adiada: `can_configure_system` já recebe a app
  e é o único lugar a mudar se ela for necessária.
- **Manter teto e modo** — descartada: com a mesma pessoa definindo os dois, a distinção não tem uso.

## Consequências

- Editores técnicos perdem autonomia para configurar o Git, a rede e o LLM das próprias apps. Um portal com
  poucos admins pode sentir isso; o pedido com contador reduz a espera, não a elimina.
- A configuração do repositório pertence à app, então os vínculos já ativos seguem funcionando.
- A coluna `max_mode` continua no banco, sempre igual a `mode`, para que a versão anterior do portal
  funcione se for preciso voltar. Removê-la fica para outra change.
- Nada muda no que o agente e a app recebem no container.
