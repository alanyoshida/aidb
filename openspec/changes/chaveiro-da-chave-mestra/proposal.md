# Proposal

## Why

Todo segredo que o portal guarda (senhas de conexão, chaves de provedor de LLM, segredos externos, chaves de repositório, tokens do IdP) é cifrado com uma chave que sai de `APPAIFORGE_SECRET_KEY` por um único SHA-256. Três problemas vêm disso:

- **Uma chave para dois usos.** A mesma `APPAIFORGE_SECRET_KEY` cifra os segredos e assina o token de inferência dos sistemas. Não há separação: um defeito num dos usos alcança o outro.
- **Não há rotação.** Trocar `APPAIFORGE_SECRET_KEY` torna todos os segredos do banco ilegíveis e invalida todos os tokens de inferência. Na prática a chave nunca é trocada, nem depois de um vazamento.
- **A derivação não tem versão nem contexto.** Não há como evoluir o esquema sem quebrar o que já está gravado.

## What Changes

- Cada uso da chave mestra passa a ter **chave própria, derivada por HKDF-SHA256 com um contexto distinto**: uma para a cifra de segredos, outra para o token de inferência. A chave mestra não é mais usada diretamente em nenhuma operação.
- O portal passa a ter um **chaveiro**: a chave atual, que cifra e assina, e chaves anteriores (`APPAIFORGE_SECRET_KEY_PREVIOUS`), que só leem e validam. Trocar a chave mestra deixa de perder dados.
- Novo comando **`appaiforge reencrypt-secrets`** (com `--dry-run`): recifra com a chave atual tudo o que o banco guarda cifrado, para a chave anterior poder ser removida.
- **Migração sem passo manual**: depois da atualização, os segredos cifrados com o esquema antigo e os tokens de inferência já entregues aos containers continuam valendo. Tudo o que é gravado ou emitido a partir daí usa o esquema novo. `APPAIFORGE_SECRET_KEY_ACCEPT_LEGACY=false` desliga a leitura do esquema antigo, quando o operador quiser encerrá-lo.
- Compose e chart passam a entregar as duas variáveis novas ao portal (e ao broker, no compose de desenvolvimento).
- `docs/configuracao.md` e `docs/operacao.md` descrevem as variáveis e o procedimento de troca da chave.

Fora de escopo:

- O token de identidade das apps: ele é assinado com um segredo aleatório por sistema (`identity_secret`), não com a chave mestra, e por isso já é separado dos outros usos. Nada muda nele.
- Alongar uma chave mestra fraca (scrypt, Argon2). A proteção contra tentativa e erro continua sendo a chave ser aleatória; o portal de produção recusar uma chave de exemplo é tratado em outra change.
- Guardar a chave mestra num KMS ou cofre externo.
- Recriar automaticamente os containers para trocar o token de inferência.

## Capabilities

### New Capabilities
- `master-key`: como a chave mestra do portal é derivada em chaves por uso, como chaves anteriores continuam lendo o que já existe, e como o operador troca a chave e recifra os segredos.

### Modified Capabilities

## Impact

- Novo módulo `portal/appaiforge/master_key.py` (derivação e chaveiro) e `portal/appaiforge/services/secret_rekey.py` (recifra do banco).
- `portal/appaiforge/security.py`: `encrypt_secret`/`decrypt_secret` mantêm a assinatura e passam a usar o chaveiro; nova `reencrypt_secret`. Todos os chamadores (conexões, segredos externos, provedores de LLM, repositório, implantação, OIDC) seguem sem mudança.
- `portal/appaiforge/inference_token.py`: assina com a chave derivada e valida contra o chaveiro.
- `portal/appaiforge/config.py`: `secret_key_previous` e `secret_key_accept_legacy`.
- `portal/appaiforge/cli.py`: comando `reencrypt-secrets`.
- `deploy/docker-compose.yml`, `deploy/docker-compose.production.yml`, `deploy/production.env.example` e o chart (`secrets.secretKeyPrevious`, `portal.secretKeyAcceptLegacy`).
- Sem migração de schema: o formato do valor cifrado (Fernet) e o do token de inferência não mudam, só a chave.
