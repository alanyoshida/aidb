# Gateway com credencial sob demanda (etapa 1, Docker): plano de implementação

> **Para quem executa:** use superpowers:subagent-driven-development (recomendado) ou superpowers:executing-plans,
> tarefa por tarefa. Os passos usam caixas (`- [ ]`).

**Objetivo:** o gateway de saída busca configuração e credencial no portal, em vez de recebê-las no ambiente.

**Arquitetura:** três rotas internas no portal, com pedido e resposta selados por uma chave própria de cada sistema. No
sidecar, um cliente do portal e um estado em memória alimentam o `Gateway` atual, que mantém a parte de HTTP.

**Tecnologias:** Python 3.12, FastAPI, SQLAlchemy, Alembic, httpx, `cryptography` (Fernet), Docker SDK, pytest.

**Desenho:** `docs/superpowers/specs/2026-12-30-credenciais-sob-demanda-design.md` e
`openspec/changes/gateway-credencial-sob-demanda/` (o `design.md` da change prevalece no D1).

## Restrições globais

- Conferir a configuração se a última conferência tiver mais de **5 s**; tolerância a portal fora do ar de **15 min**.
- Pedido selado vale **60 s**; consulta ao portal com limite de **3 s**; renovar com **20%** da validade restante.
- Depois de um 401 do destino, buscar a credencial de novo no máximo **1 vez por minuto por alias**.
- O valor e a chave do sistema nunca vão para log, exceção, registro, ambiente do sistema ou resposta sem selo.
- Kubernetes não muda: `supports_api_gateway` segue `False`.
- Textos, comentários, docs e commits em pt-BR. Commits terminam com `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`.
- Antes de editar um símbolo: `impact` do GitNexus. Antes de cada commit: `detect_changes`. Avisar em HIGH/CRITICAL.
- Entre as tarefas 4 e 5 a branch não roda de ponta a ponta: portal e imagem mudam juntos.

## Foco da revisão

1. Alias reaproveitado para outro segredo entre a configuração e a credencial: a chave nova não vai ao destino antigo (tarefa 3).
2. Muitas chamadas simultâneas com o portal lento ou fora: uma só consulta, e nenhuma chamada espera mais de 3 s a cada 5 s (tarefa 3).
3. Limite não zera quando a configuração é relida: a app não ganha fichas novas a cada 5 s (tarefa 4).
4. Revogação logo após atualizar o portal, com sidecar antigo ainda no ar: ele é trocado na hora (tarefa 5).
5. Troca da chave mestra com e sem a anterior no chaveiro: o gateway segue, ou é trocado pela reconciliação (tarefas 1 e 5).

## Arquivos

| Arquivo | Papel |
|---|---|
| `portal/appaiforge/api_gateway_key.py` (novo) | derivar, girar, identificar a chave; selar e abrir |
| `portal/appaiforge/services/gateway_delivery.py` (novo) | o que o gateway recebe: configuração e credencial |
| `portal/appaiforge/api_gateway_routes.py` | três rotas seladas; registro antigo por token |
| `base-image/apigateway/portal.py` (novo) | cliente selado do portal |
| `base-image/apigateway/state.py` (novo) | configuração e credenciais em memória |
| `base-image/apigateway/gateway.py`, `sidecar.py` | HTTP usando o estado |
| `portal/appaiforge/drivers/docker_driver.py`, `provisioning.py` | ambiente, rótulo e troca dos antigos |

---

### Task 1: chave do gateway por sistema

**Arquivos:** criar `portal/appaiforge/api_gateway_key.py`, `portal/migrations/versions/c3e4f5a6b7d8_api_gateway_key_version.py`,
`portal/tests/unit/test_api_gateway_key.py`; alterar `portal/appaiforge/master_key.py:27-29,107`, `portal/appaiforge/models.py:211`.

**Produz:**
- `master_key.PURPOSE_API_GATEWAY = "api-gateway"` (em `PURPOSES`) e `master_key.api_gateway_keys(keyring=None) -> tuple[bytes, ...]`, a atual primeiro, **sem** a chave mestra pura do esquema antigo (não há gateway antigo assim).
- `System.api_gateway_key_version: Mapped[int]`, padrão 0; migração com `down_revision = 'b2d3f4a5c6e7'`.
- `emit(system_id: str, version: int) -> str`: base64 urlsafe de `HMAC-SHA256(chave derivada, f"apigw:{system_id}:{version}")`, que é uma chave Fernet válida.
- `rotate(system_id: str) -> str`: soma 1 à versão no banco e devolve a chave nova; `ValueError` se o sistema não existe.
- `fingerprint(key: str) -> str`: `"v1-"` + 16 primeiros hex do SHA-256.
- `accepted_fingerprints(system_id: str) -> set[str]`: uma por chave mestra do chaveiro, com a versão do banco; vazio se o sistema não existe.
- `open_request(system_id: str, body: bytes) -> tuple[dict, str] | None`: tenta cada chave aceita com `ttl=60`; devolve o conteúdo e a chave que abriu; `None` para sistema inexistente, selo inválido, vencido ou conteúdo que não é objeto JSON.
- `seal(key: str, payload: dict) -> bytes`.

- [ ] **Passo 1: testes que falham**, com `clean_db` e um sistema criado como em `test_external_secrets.py`:

```python
def test_so_a_chave_do_proprio_sistema_abre(ctx):
    kx = key.rotate(ctx["x"].id)
    body = key.seal(kx, {"nonce": "n"})
    assert key.open_request(ctx["x"].id, body) == ({"nonce": "n"}, kx)
    assert key.open_request(ctx["y"].id, body) is None
    assert key.open_request("inexistente", body) is None
    assert key.open_request(ctx["x"].id, b"lixo") is None

def test_girar_invalida_a_anterior(ctx):
    velha = key.rotate(ctx["x"].id)
    nova = key.rotate(ctx["x"].id)
    assert velha != nova
    assert key.open_request(ctx["x"].id, key.seal(velha, {})) is None
    assert key.accepted_fingerprints(ctx["x"].id) == {key.fingerprint(nova)}

def test_pedido_com_mais_de_60_segundos_e_recusado(ctx):
    k = key.rotate(ctx["x"].id)
    antigo = Fernet(k).encrypt_at_time(b"{}", int(time.time()) - 61)
    assert key.open_request(ctx["x"].id, antigo) is None

def test_troca_da_chave_mestra(ctx, monkeypatch):
    k = key.rotate(ctx["x"].id)
    antiga = get_settings().secret_key
    # nova chave mestra com a anterior no chaveiro: abre e a impressão ainda é aceita
    # nova chave mestra sem a anterior: open_request é None e a impressão não é aceita
```

O último teste troca `APPAIFORGE_SECRET_KEY` e `APPAIFORGE_SECRET_KEY_PREVIOUS` por `monkeypatch.setenv` com `get_settings.cache_clear()`, e verifica as duas situações dos comentários com `open_request` e `accepted_fingerprints`.

- [ ] **Passo 2:** `cd portal && uv run pytest tests/unit/test_api_gateway_key.py -q`. Esperado: falha de importação.
- [ ] **Passo 3:** implementar as assinaturas acima, a coluna e a migração.
- [ ] **Passo 4:** repetir o comando, mais `tests/unit -k "migration or master_key or inference_token"`. Esperado: tudo passa.
- [ ] **Passo 5:** commit `Dar a cada gateway de saída uma chave própria do sistema`.

---

### Task 2: rotas seladas no portal

**Arquivos:** criar `portal/appaiforge/services/gateway_delivery.py`, `portal/tests/unit/test_gateway_delivery.py`; alterar
`portal/appaiforge/api_gateway_routes.py`, `portal/appaiforge/services/external_secrets.py:606-640,741-744`,
`portal/appaiforge/ui/external_apis_system.py:11-13`.

**Consome:** `api_gateway_key.open_request`, `seal`.

**Produz:**
- `_ActiveApi` ganha `secret_id: str` e `value_updated_at: datetime`.
- `credential_revision(api) -> str`: `f"{secret_id}:{value_updated_at.isoformat()}"`.
- `config_for(system_id: str) -> dict | None`: `{"revision", "internet_enabled", "routes": [{"alias", "secret_name", "base_url", "header_name", "header_prefix", "max_rpm", "credential_revision"}]}`; `alias` é `alias_key.lower()`; `revision` é o SHA-256 do restante em JSON ordenado; `None` se o sistema não existe.
- `credential_for(system_id: str, alias: str) -> dict | None`: `{"value", "revision", "expires_in": None}`; `None` se o alias não está ativo.
- Rotas `POST /internal/api-gateway/v1/{config,credential,calls}`: cabeçalho `x-aidb-apigw-system`, corpo selado de até 1 MiB. Todo pedido traz `nonce` e `op` (`config`, `credential` ou `calls`), e o portal recusa com 401 se `op` não é a da rota. A resposta selada repete o `nonce` e traz `reply` com a operação, nunca `op`: assim um pedido devolvido ao gateway não passa por resposta. Os exemplos abaixo omitem `op` e `reply`.
  - `config`: pedido `{"nonce", "known"}`; se `known` é a revisão atual, responde só `{"nonce", "unchanged": true}`; senão, a configuração.
  - `credential`: pedido `{"nonce", "alias"}`; alias inativo responde **200** selado com `{"nonce", "unavailable": true}`.
  - `calls`: pedido `{"nonce", "calls"}`; grava no sistema do cabeçalho validado, ignorando qualquer `system_id` do corpo.
  - Selo inválido: 401. Corpo grande demais: 413. Banco fora: 5xx normal do FastAPI.
- `POST /internal/api-gateway/calls` (token global) continua como está, para sidecars antigos.
- Desfecho novo `credential_unavailable`, com o rótulo `recusada: sem credencial`.

- [ ] **Passo 1: testes que falham** (`TestClient` com o roteador, como em `test_external_secrets.py:595`; auxiliar `post(rota, system, chave, payload)` que sela, envia e abre):

```python
def test_config_traz_rotas_sem_valor(...):      # VALOR não aparece no conteúdo aberto; prefixo "Bearer " aparece
def test_config_conhecida_responde_sem_mudanca(...):   # {"nonce": ..., "unchanged": True}
def test_revisao_muda_com_valor_limite_destino_e_internet(...):  # quatro mudanças, quatro revisões distintas
def test_credencial_so_de_alias_ativo_do_proprio_sistema(...):   # ativo -> VALOR; revogado -> unavailable; alias de outro sistema -> unavailable
def test_pedido_selado_por_outro_sistema_e_401(...):
def test_corpo_da_resposta_nao_contem_valor_nem_chave(...):      # VALOR e chave ausentes de response.content
def test_registro_vai_para_o_sistema_da_chave(...):   # corpo cita system_id de Y; grava em X
def test_corpo_acima_de_1_mib_e_413(...):
def test_pedido_de_uma_operacao_nao_vale_em_outra_rota(...):     # op=config enviado a /credential -> 401
def test_resposta_traz_reply_e_nao_op(...):
```

- [ ] **Passo 2:** `uv run pytest tests/unit/test_gateway_delivery.py -q`. Esperado: falha.
- [ ] **Passo 3:** implementar. As rotas são `async` e chamam o banco por `run_in_threadpool`, para não travar o portal.
- [ ] **Passo 4:** repetir, mais `tests/unit/test_external_secrets.py`. Esperado: tudo passa.
- [ ] **Passo 5:** commit `Entregar ao gateway configuração e credencial seladas`.

---

### Task 3: cliente do portal e estado no gateway

**Arquivos:** criar `base-image/apigateway/portal.py`, `base-image/apigateway/state.py`, `base-image/apigateway/test_state.py`.

**Consome:** o contrato das rotas da tarefa 2.

**Produz:**
- `portal.py`: `PortalUnavailable`, `PortalDenied` (ambas `Exception`); `PortalClient(url, system_id, key, *, timeout=3.0)` com `async call(op: str, payload: dict) -> dict` e `async aclose()`. Gera o `nonce`, sela com `op`, envia e confere o `nonce` e `reply == op` da resposta. 401: `PortalDenied`. Qualquer outra falha (rede, tempo esgotado, outro status, selo, `nonce` ou `reply` errado, campo obrigatório ausente): `PortalUnavailable`.
- `state.py`: `RouteConfig` (dataclass congelada com os campos de `routes[]`); `Credential(value: str, revision: str)`;
  `CredentialUnavailable(Exception)`; e

```python
class PortalState:
    def __init__(self, portal, *, clock=time.monotonic, log=lambda *a: None): ...
    routes: dict[str, RouteConfig]
    internet_enabled: bool
    async def refresh(self, *, force: bool = False) -> None   # CredentialUnavailable se não há configuração utilizável
    async def credential(self, alias: str) -> Credential      # CredentialUnavailable se não há valor utilizável
    def rejected(self, alias: str) -> None                    # o destino respondeu 401
```

Regras que os testes fixam:
- `refresh` consulta se passaram mais de 5 s da última **tentativa**, com trava: chamadas simultâneas aproveitam a mesma consulta. Sucesso (inclusive `unchanged`) renova o prazo de 15 min. `PortalDenied` limpa tudo e recusa.
- `credential` reaproveita o valor se a revisão é a da rota. Senão, busca, com uma trava por alias. Revisão recebida diferente da rota: `refresh(force=True)` e uma segunda tentativa; se ainda diferir, `CredentialUnavailable`.
- Busca de credencial que falhou (`PortalUnavailable`) ou veio sem valor: nova tentativa do mesmo alias só depois de 5 s, ou antes se a revisão da rota mudar. Quem espera na trava aproveita o resultado, inclusive a falha.
- Portal fora com a **mesma** revisão em memória e não vencida: usa a que tem. Revisão mudou e não deu para buscar: recusa, porque a anterior pode ter sido trocada por vazamento.
- `expires_in` numérico define o vencimento; com 20% restantes, a chamada usa o valor atual e dispara uma renovação em segundo plano.
- `rejected` marca para nova busca, no máximo uma vez a cada 60 s por alias; se a busca falhar, segue com o valor atual.
- Ao reler a configuração, credenciais de aliases que sumiram são descartadas.

- [ ] **Passo 1: testes que falham**, com `FakePortal` (respostas programadas, contador por operação, `asyncio.Event` para segurar respostas) e relógio controlado:

```python
def test_primeira_chamada_busca_e_a_segunda_reaproveita():          # 1 config, 1 credential
def test_confere_de_novo_so_depois_de_5_segundos():                 # t=4.9 -> 1 config; t=5.1 -> 2
def test_revogacao_some_com_a_rota_e_descarta_o_valor():
def test_portal_fora_segue_por_15_minutos_e_depois_recusa():        # t=899 atende; t=901 recusa
def test_portal_fora_no_inicio_recusa_e_depois_atende():
def test_recusa_do_portal_bloqueia_na_hora():
def test_valor_trocado_com_portal_fora_nao_usa_o_anterior():
def test_credencial_vencida_nao_e_usada_nem_com_portal_fora():
def test_renova_em_segundo_plano_com_20_por_cento_restantes():      # expires_in=100: t=79 nada; t=81 renova sem esperar
def test_401_do_destino_busca_no_maximo_uma_vez_por_minuto():
def test_alias_reaproveitado_nao_entrega_a_chave_nova_a_rota_antiga():
def test_cem_chamadas_simultaneas_fazem_uma_consulta():             # portal preso; config == 1, credential == 1
def test_portal_lento_nao_e_consultado_a_cada_chamada():            # falha em t=0; t=1..4 sem nova tentativa
```

Para `PortalClient`, com um servidor HTTP local: `test_trafego_nao_contem_chave_nem_valor`, `test_resposta_repetida_e_recusada` (nonce antigo), `test_pedido_refletido_nao_passa_por_resposta` e `test_401_e_5xx_viram_erros_distintos`.

- [ ] **Passo 2:** `cd base-image/apigateway && ../../portal/.venv/bin/python -m pytest -q -p no:cacheprovider test_state.py`. Esperado: falha de importação.
- [ ] **Passo 3:** implementar os dois arquivos.
- [ ] **Passo 4:** repetir o comando. Esperado: 17 passam.
- [ ] **Passo 5:** commit `Buscar no portal a configuração e a credencial do gateway`.

---

### Task 4: gateway e sidecar usando o estado

**Arquivos:** alterar `base-image/apigateway/gateway.py`, `sidecar.py`, `test_gateway.py`, `base-image/Dockerfile:89`.

**Consome:** `PortalState`, `PortalClient`, `CredentialUnavailable`.

**Produz:**
- `Route` troca `header_value` por `header_prefix` e `credential_revision`, e perde `secret_markers`. Função `secret_markers(value: str, prefix: str) -> list[bytes]`: valor e cabeçalho inteiro, só os com 8 ou mais caracteres.
- `Gateway(state, **opções atuais menos internet_enabled)`. Ordem em `_serve`: `state.refresh()`, rota (404), `build_target`, internet, limite, destino, credencial, releitura da rota, envio. `credential()` pode reler a configuração: se `state.routes[alias]` já não é a rota usada para montar o endereço e conferir o destino, recomeça a partir da rota uma única vez, sem gastar outra ficha; se mudar de novo, 503 `credential_unavailable`. `refresh()` roda em toda requisição, antes de ler qualquer campo do estado. `CredentialUnavailable` vira `GatewayError(503, "a credencial desta API não está disponível agora", "credential_unavailable")`.
- Limite: um `TokenBucket` por alias, criado sob demanda. Mudou `max_rpm`: capacidade e reposição novas, fichas = `min(atuais, nova capacidade)`. Alias que sumiu perde o balde.
- Status 401 do destino chama `state.rejected(alias)`; a resposta segue para a app.
- `PortalRecorder(portal: PortalClient, *, interval, batch, log)` envia por `portal.call("calls", {"calls": [...]})`; falha perde só o lote, como hoje.
- `sidecar.py` lê `SYSTEM_ID`, `APPAIFORGE_API_GATEWAY_KEY`, `APPAIFORGE_PORTAL_INTERNAL_URL`, `LISTEN_PORT`, `GATEWAY_ALLOW_PRIVATE_DESTINATIONS`, `GATEWAY_EXTRA_CA_PEM`. Somem `GATEWAY_ROUTES`, `INTERNET_ENABLED`, `routes_from_env`. Sem chave, sai com código 1 e mensagem que não a imprime. Ao encerrar, para de atender, depois `PortalState.aclose()`, depois `PortalClient.aclose()`.
- Dockerfile: `httpx==0.28.1 cryptography==51.0.1` na mesma linha (hoje ela vem só por dependência indireta).

- [ ] **Passo 1:** adaptar o `Harness` de `test_gateway.py` a um `FakeState` com uma rota e o valor `SECRET`, sem afrouxar nenhuma asserção existente, e acrescentar:

```python
def test_revogado_responde_404_sem_contatar_o_destino():
def test_sem_credencial_responde_503_e_registra_credential_unavailable():
def test_reler_a_configuracao_nao_devolve_fichas():      # max_rpm=2: 2 chamadas, releitura, 3ª -> 429
def test_reduzir_o_limite_vale_na_proxima_chamada():
def test_401_do_destino_chega_a_app_e_marca_a_credencial():
def test_chamada_em_fluxo_termina_mesmo_com_revogacao():
def test_destino_trocado_durante_a_busca_nao_recebe_a_chave_nova():   # PortalState real + FakePortal; o destino antigo não recebe nada
def test_sidecar_sem_chave_sai_com_erro_sem_imprimir_ambiente():
```

- [ ] **Passo 2:** `../../portal/.venv/bin/python -m pytest -q -p no:cacheprovider`. Esperado: os novos falham.
- [ ] **Passo 3:** implementar.
- [ ] **Passo 4:** repetir. Esperado: tudo passa.
- [ ] **Passo 5:** commit `Tirar o segredo do ambiente do gateway de saída`.

---

### Task 5: driver Docker e mudanças sem recriar

**Arquivos:** alterar `portal/appaiforge/provisioning.py:690-727`, `drivers/docker_driver.py:179,308-362`, `drivers/base.py:91`,
`services/external_secrets.py` (docstring, `delete_secret:359`, `gateway_routes:653`, `refresh_gateways:707`), `tests/unit/test_external_secrets.py`.

**Consome:** `api_gateway_key.rotate`, `fingerprint`, `accepted_fingerprints`.

**Produz:**
- `api_gateway_sidecar_env(system, key: str) -> dict[str, str]`: as variáveis lidas na tarefa 4, sem rotas nem token global.
- `_provision_apigateway_sidecar`: sem API ativa, só remove o que houver; com API, `rotate`, ambiente e rótulo `appaiforge.apigw-key` com a impressão.
- `_apigateway_is_current(sidecar, system_id) -> bool`: rótulo em `accepted_fingerprints(system_id)`.
- `_reconcile_apigateway_sidecar`: sidecar nosso e não vigente é recriado; de outro dono, não é tocado; vigente, `_revive_sidecar` como hoje.
- `refresh_api_gateway(system)`: **só troca sidecar não vigente ou ausente**; vigente, não faz nada. Os chamadores atuais (`update_secret`, `revoke_grant`, `set_limit`, internet) ficam como estão, e é isso que fecha a janela logo após a atualização.
- `delete_secret` chama `refresh_gateways(affected)` em vez de `_refresh_systems(affected)`.
- `gateway_routes` é removida; os testes que a usavam passam a `gateway_delivery`.

- [ ] **Passo 1: testes que falham** (cliente Docker falso, no padrão de reconciliação de `test_external_secrets.py`, seção 5.3):

```python
def test_ambiente_e_rotulo_do_sidecar_sem_o_valor(...):
def test_reconciliacao_troca_o_sidecar_sem_rotulo(...):        # modelo antigo; container do sistema intocado
def test_reconciliacao_mantem_o_vigente(...):
def test_reconciliacao_aceita_chave_mestra_anterior_do_chaveiro(...):
def test_reconciliacao_troca_quando_a_chave_mestra_anterior_sai(...):
def test_reconciliacao_nao_toca_sidecar_de_outro_dono(...):
def test_revogar_troca_o_sidecar_antigo_e_nao_toca_o_vigente(...):
def test_excluir_segredo_nao_recria_o_sistema(...):            # refreshes["systems"] == []; gateways == [[x]]
```

- [ ] **Passo 2:** `uv run pytest tests/unit/test_external_secrets.py -q`. Esperado: os novos falham.
- [ ] **Passo 3:** implementar.
- [ ] **Passo 4:** `uv run pytest -n auto -p no:cacheprovider tests/unit tests/bdd`. Esperado: tudo passa.
- [ ] **Passo 5:** commit `Trocar chave, limite e acesso sem recriar o gateway`.

---

### Task 6: configuração e documentação

**Arquivos:** `deploy/docker-compose.yml:109-111`, `deploy/docker-compose.e2e.yml:100`, `deploy/docker-compose.production.yml:89`,
`deploy/production.env.example:12`, `portal/appaiforge/api_gateway_routes.py`, `portal/appaiforge/main.py:49`,
`docs/{configuracao,operacao,seguranca,guia-de-uso,driver-kubernetes}.md`, `docs/adr/0039-gateway-busca-a-credencial-no-portal.md`, `docs/adr/README.md`.

- [ ] **Passo 1:** remover `warn_missing_service_token`, a chamada em `main.py` e o teste `test_aviso_de_token_ausente_so_onde_ha_gateway`.
- [ ] **Passo 2:** tirar o token dos compose de dev e E2E. No de produção, `${APPAIFORGE_API_GATEWAY_SERVICE_TOKEN:-}`; no exemplo, comentado, com a nota "só durante a atualização de versões anteriores". `installation.py` segue recusando o valor de exemplo.
- [ ] **Passo 3:** docs. `configuracao.md` e `operacao.md`: token opcional. `seguranca.md`: como a chave é entregue, os 5 s, os 15 min e o que cada prazo implica. `driver-kubernetes.md`: tirar a menção ao token. ADR 0039: decisão, motivo e alternativas do desenho, marcando o 0037 como alterado em parte.
- [ ] **Passo 4:** `grep -rn "API_GATEWAY_SERVICE_TOKEN" docs deploy portal/appaiforge`: só as menções de compatibilidade. Depois `uv run pytest -q tests/unit/test_portal_hardening.py tests/unit/test_version_alignment.py tests/unit/test_container_hygiene.py` e `docker compose -f deploy/docker-compose.production.yml config -q` com as demais variáveis obrigatórias. Esperado: passa.
- [ ] **Passo 5:** commit `Documentar o gateway que busca a credencial no portal`.

---

### Task 7: prova com Docker real e entrega

**Arquivos:** `portal/tests/integration/test_api_gateway.py`, `portal/tests/integration/conftest.py`, `portal/tests/e2e/test_segredos_externos.py`.

- [ ] **Passo 1:** nos testes de integração, o sidecar precisa alcançar um portal real: subir o app do portal num servidor na rede do Docker, com `uvicorn` numa thread em `0.0.0.0`, alcançado pelo IP do gateway da rede, e apontar `APPAIFORGE_PORTAL_INTERNAL_URL` para ele. Conferir antes o que `test_db_gate_proxy.py` já faz com essa variável e reaproveitar.
- [ ] **Passo 2:** no teste existente, acrescentar: `VALOR` ausente de `gateway.attrs["Config"]["Env"]`. Novos testes, cada um guardando o `id` do container do sistema e o do gateway e conferindo que não mudaram:

```python
def test_trocar_o_valor_vale_em_5_segundos_sem_recriar(...):    # espera 6 s; auth_sha do valor novo
def test_revogar_vale_em_5_segundos_sem_recriar(...):           # 404 depois de 6 s
def test_portal_fora_do_ar_nao_derruba_as_chamadas(...):        # derruba o servidor, espera 6 s, status 200
def test_sidecar_do_modelo_antigo_e_trocado(...):               # container sem rótulo; reconcile_one; app intocada
```

- [ ] **Passo 3:** no E2E, o prazo da espera pela revogação cai de 60 s para 15 s, e o teste confere que o `id` do container da app não mudou.
- [ ] **Passo 4:** construir `appaiforge/base:<versão>` com as mudanças e rodar, em paralelo onde não dividem recursos: unitários e BDD; componentes da imagem base; `tests/integration/test_api_gateway.py`. Depois a integração Docker completa e o E2E. Esperado: tudo passa.
- [ ] **Passo 5:** `openspec validate --all --strict`, `detect_changes`, `openspec archive gateway-credencial-sob-demanda --yes`, e trocar "a revogação imediata" por "a revogação em até 5 segundos" no Purpose de `openspec/specs/external-secret-access/spec.md`.
- [ ] **Passo 6:** commit `Provar o gateway sob demanda com Docker real e arquivar a change`. O PR só é aberto com o seu pedido.
