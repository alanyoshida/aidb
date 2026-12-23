# Design

## Context

`security._fernet()` monta a chave Fernet como `base64(SHA-256(APPAIFORGE_SECRET_KEY))` e `inference_token` assina com `HMAC-SHA256(APPAIFORGE_SECRET_KEY, ...)`. São nove colunas cifradas em sete tabelas (`sessions`, `external_secrets`, `db_connections`, `system_git_remotes`, `deploy_settings`, `provider_keys` e `systems`, esta com o token do harness da change `authenticate-agent-harness-api`), todas passando por `encrypt_secret`/`decrypt_secret`. O token de inferência é derivado, não armazenado: o portal o recalcula ao provisionar e o broker o recalcula ao validar; o container o recebe numa variável de ambiente fixada na criação.

Restrições:

- Instalações existentes têm segredos no esquema atual e containers rodando com tokens do esquema atual. A atualização não pode exigir passo manual nem derrubar nada.
- O broker pode rodar em outro processo que o portal (compose de desenvolvimento). Os dois precisam do mesmo chaveiro.
- `cryptography` já é dependência; não entra biblioteca nova.

## Goals / Non-Goals

**Goals:**

- Uma chave por uso, de modo que conhecer a de um uso não dê a de outro nem a chave mestra.
- Trocar `APPAIFORGE_SECRET_KEY` sem perder segredos e sem derrubar os agentes em execução.
- Atualização segura para quem já tem dados: leitura do esquema antigo por padrão, escrita só no novo.
- Um caminho para o operador encerrar o esquema antigo e as chaves anteriores, sabendo o que ainda depende deles.

**Non-Goals:**

- Alongamento de chave (KDF com custo). Ver "Risks".
- KMS, HSM ou cofre externo.
- Mudar o token de identidade das apps.
- Recifrar automaticamente na subida do portal.

## Decisions

### D1 — HKDF-SHA256 com um contexto por uso

`master_key.derive_key(mestra, uso)` devolve 32 bytes de `HKDF-SHA256(ikm=mestra, salt=vazio, info="appaiforge/v1/<uso>")`. Usos: `secrets-encryption` (vira a chave Fernet) e `inference-token` (chave do HMAC). Um uso fora da lista é erro, para ninguém derivar uma chave ad hoc sem registrar o contexto.

O `v1` no contexto versiona o esquema: uma mudança futura de derivação usa `v2` e convive com esta no chaveiro, do mesmo jeito que o esquema antigo convive agora.

Sem salt: o salt do HKDF serve para extrair entropia de material não uniforme e para separar instalações. A chave mestra documentada é `openssl rand -hex 32`, já uniforme; e um salt por instalação teria de ficar no banco, ao lado dos dados que protege, e passaria a ser mais um item a não perder no backup. O ganho não paga o risco operacional.

Alternativas descartadas: `HMAC(mestra, uso)` direto (equivale ao passo de expansão do HKDF, mas sem ser a construção padrão que um revisor reconhece); scrypt/Argon2 sobre a chave mestra (custo em toda subida de processo e, sem salt, continua pré-computável; o problema certo a resolver é a chave fraca, não a derivação).

### D2 — Chaveiro: a atual escreve, todas leem

`APPAIFORGE_SECRET_KEY` é a chave atual. `APPAIFORGE_SECRET_KEY_PREVIOUS` lista chaves anteriores separadas por vírgula, a mais recente primeiro. O chaveiro é a atual seguida das anteriores, sem repetição.

- **Cifra de segredos:** `MultiFernet` com, nesta ordem, a chave derivada de cada chave mestra e depois, se o esquema antigo for aceito, a chave antiga (`SHA-256`) de cada uma. `MultiFernet` cifra sempre com a primeira e tenta todas ao decifrar; a autenticação do Fernet garante que só a chave certa decifra.
- **Token de inferência:** emitido com a chave derivada da chave atual; validado contra a derivada de cada chave mestra e, se o esquema antigo for aceito, contra a assinatura antiga de cada uma. A comparação percorre todas as chaves em tempo constante, sem sair na primeira que confere.

Vírgula como separador porque a variável vai em arquivo `.env`, em valor de Secret e em linha de comando, onde JSON é incômodo. Consequência: uma chave mestra que contenha vírgula não pode ser listada como anterior. As geradas como a documentação manda (`openssl rand -hex 32`) nunca contêm.

### D3 — Migração: esquema antigo lido por padrão

`APPAIFORGE_SECRET_KEY_ACCEPT_LEGACY` vale `true` por padrão. Com isso, logo depois da atualização, sem o operador tocar em nada:

- todo segredo já gravado é lido pela chave antiga do chaveiro;
- todo token de inferência já entregue a um container continua válido;
- todo segredo gravado e todo token emitido dali em diante usa a chave derivada.

A migração dos dados é então gradual (cada segredo editado sai do esquema antigo) e pode ser concluída de uma vez com `appaiforge reencrypt-secrets`. Os tokens de inferência saem do esquema antigo quando o container é recriado.

O esquema antigo fica ligado por padrão, e não por um prazo, porque o portal não sabe quando o operador recifrou nem quando o último container antigo foi recriado; desligar sozinho derrubaria agentes ou esconderia segredos. Desligar é decisão do operador, com um comando que diz se ainda há o que migrar.

Aceitar o esquema antigo não deixa a chave mais fácil de adivinhar do que antes: testar uma candidata custa um SHA-256 no esquema antigo e um HKDF no novo, a mesma ordem de grandeza.

Alternativas descartadas: migração Alembic que recifra tudo (a migração precisaria da chave mestra, que hoje ela não usa, e uma falha no meio deixaria o banco meio migrado num passo que o operador não controla); recifrar na subida do portal (mesmo problema, mais a disputa entre réplicas).

### D4 — `appaiforge reencrypt-secrets`

Percorre uma lista explícita das colunas cifradas (`secret_rekey.ENCRYPTED_COLUMNS`). Para cada valor não nulo:

1. se a chave atual sozinha decifra, o valor já está em dia e não é tocado;
2. senão, decifra com o chaveiro e regrava com a chave atual;
3. se nenhuma chave decifra, o valor fica como está e é reportado por tabela, coluna e começo do identificador — nunca o valor.

O comando é idempotente, tem `--dry-run` (só conta) e sai com código 1 se algum valor ficou ilegível, para o operador não remover uma chave anterior achando que acabou. Cada coluna é recifrada numa transação própria.

Um teste compara a lista com os modelos (toda coluna terminada em `_encrypted` ou `_enc`): uma coluna cifrada nova fora da lista quebra o teste em vez de ser esquecida numa rotação.

O identificador aparece truncado porque o de `sessions` é a própria credencial da sessão.

### D5 — Token de identidade fica como está

O token de identidade e o JWT entregue às apps são assinados com `System.identity_secret`, um valor aleatório por sistema que a app também recebe para verificar. Ele não deriva da chave mestra, então já é separado dos outros usos por construção, e derivá-lo dela pioraria: uma troca da chave mestra passaria a invalidar a identidade em todas as apps. Não há contexto de HKDF para ele.

### D6 — Rotação da chave mestra

Procedimento do operador (detalhado em `docs/operacao.md`):

1. Gerar a chave nova. Pôr a atual em `APPAIFORGE_SECRET_KEY_PREVIOUS` e a nova em `APPAIFORGE_SECRET_KEY`. Reiniciar portal e broker. A partir daqui tudo é lido pela anterior e gravado pela nova.
2. `appaiforge reencrypt-secrets --dry-run`, depois sem `--dry-run`. Saída sem ilegíveis e código 0: o banco não depende mais da chave anterior.
3. Recriar os containers dos sistemas com agente (revogar o acesso de inferência de cada um, ou remover o container/Pod e deixar a reconciliação recriar), para receberem o token da chave nova. Portais de produção não têm agente e pulam este passo.
4. Remover a chave anterior de `APPAIFORGE_SECRET_KEY_PREVIOUS` e reiniciar.

Em caso de vazamento da chave, os passos são os mesmos, mas o 3 e o 4 são urgentes: enquanto a chave vazada estiver no chaveiro, um token de inferência forjado com ela ainda valida. Os segredos que a chave protegia (senhas de banco, chaves de provedor) também devem ser trocados na origem, porque recifrar não desfaz uma cópia já lida.

Voltar atrás no meio: recolocar a chave antiga como atual e a nova como anterior. Nenhum passo apaga dado.

## Risks / Trade-offs

- **Chave mestra fraca continua fraca.** HKDF não alonga. → A documentação manda gerar com `openssl rand -hex 32`, o compose de produção recusa subir sem a variável, e a recusa de chave de exemplo em produção é de outra change.
- **O esquema antigo fica aceito até o operador desligar.** → É o preço de não exigir passo manual; o comando de recifra e a documentação dão o caminho, e desligar é uma variável.
- **Operador remove a chave anterior cedo demais.** → Segredos não recifrados ficam ilegíveis (a conexão fica degradada com aviso no log, como já acontece hoje) e containers antigos perdem a inferência. Nada é apagado: recolocar a chave em `APPAIFORGE_SECRET_KEY_PREVIOUS` recupera. O comando sai com erro enquanto houver ilegível.
- **Portal e broker com chaveiros diferentes.** → No compose os dois leem as mesmas variáveis; a documentação diz para reiniciar os dois.
- **Sessões OIDC com token ilegível.** → Já tratado hoje: a revalidação falha e o usuário entra de novo.

## Migration Plan

1. Atualizar o portal. Nenhuma variável nova é obrigatória; nenhuma migração de schema.
2. Opcional, quando quiser encerrar o esquema antigo: `appaiforge reencrypt-secrets`, recriar os containers dos sistemas com agente, e então `APPAIFORGE_SECRET_KEY_ACCEPT_LEGACY=false`.

Rollback para a versão anterior do portal: segredos gravados depois da atualização (e os recifrados) estão no esquema novo, que a versão anterior não lê. Antes de rodar `reencrypt-secrets`, o rollback só perde o que foi gravado no intervalo; depois, exige restaurar o backup do banco feito antes da atualização. A documentação avisa para só recifrar quando não houver mais intenção de voltar.

## Open Questions

Nenhuma.
