# Tasks

## 1. Derivação e chaveiro

- [x] 1.1 Criar `portal/appaiforge/master_key.py` com `derive_key` (HKDF-SHA256, contexto `appaiforge/v1/<uso>`, uso desconhecido recusado), `build_keyring`/`current_keyring` (atual + anteriores, sem repetição) e os chaveiros da cifra (`MultiFernet`) e do token de inferência. Verificar: testes de separação entre os usos e de derivação estável em `tests/unit/test_master_key.py`.
- [x] 1.2 `config.py`: `secret_key_previous` (`APPAIFORGE_SECRET_KEY_PREVIOUS`) e `secret_key_accept_legacy` (`APPAIFORGE_SECRET_KEY_ACCEPT_LEGACY`, padrão `true`). Verificar: teste que lê a lista com vazios, espaços e repetição.

## 2. Cifra de segredos

- [x] 2.1 `security._fernet` passa a devolver o chaveiro; `encrypt_secret`/`decrypt_secret` mantêm a assinatura. Verificar: segredo cifrado pelo esquema antigo é lido sem configuração; segredo novo não é decifrado pela chave antiga; `tests/unit/test_security.py` segue verde.
- [x] 2.2 `security.reencrypt_secret`: `None` se já está na chave atual, valor recifrado caso contrário, `InvalidToken` se nenhuma chave decifra. Verificar: testes de rotação (lê com a anterior, cifra com a atual, dispensa a anterior depois de recifrar).

## 3. Token de inferência

- [x] 3.1 `inference_token`: emitir com a chave derivada da chave atual e validar contra todo o chaveiro, em tempo constante, incluindo a assinatura antiga enquanto aceita. Verificar: token do esquema antigo vale e é recusado quando desligado ou revogado; token atravessa a troca de chave e cai sem a chave anterior; `tests/unit/test_inference_token.py` e `test_broker.py` seguem verdes.

## 4. Recifra do banco

- [x] 4.1 `services/secret_rekey.py`: lista das colunas cifradas e `reencrypt_all(dry_run)` com relatório por coluna (recifrados, já atuais, ilegíveis). Verificar: teste que compara a lista com os modelos; testes com banco para esquema antigo, chave anterior, segunda execução, simulação e valor ilegível.
- [x] 4.2 Comando `appaiforge reencrypt-secrets [--dry-run]`, código 1 se houver ilegível, sem exibir valores. Verificar: testes do comando em `tests/unit/test_secret_rekey.py`.

## 5. Deploy

- [x] 5.1 Compose de desenvolvimento (portal e broker) e de produção entregam `APPAIFORGE_SECRET_KEY_PREVIOUS` e `APPAIFORGE_SECRET_KEY_ACCEPT_LEGACY`; `production.env.example` as documenta.
- [x] 5.2 Chart: `secrets.secretKeyPrevious` (chave opcional do Secret) e `portal.secretKeyAcceptLegacy`; README do chart. Verificar: teste em `tests/unit/test_helm_chart.py`.

## 6. Documentação e verificação final

- [x] 6.1 `docs/configuracao.md`: as três variáveis da chave mestra.
- [x] 6.2 `docs/operacao.md`: seção "Trocar a chave mestra" (rotação, vazamento, volta atrás) e "Encerrar o esquema antigo de chave".
- [x] 6.3 `uv run pytest tests/unit` e `openspec validate chaveiro-da-chave-mestra --strict`. Verificar: ambos sem falhas.

## Workflow follow-up

- Arquivar a change na mesma branch antes da PR.
