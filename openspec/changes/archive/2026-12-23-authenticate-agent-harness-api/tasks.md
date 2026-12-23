# Tasks

## 1. Portal: token por sistema e envio

- [x] 1.1 Migração e coluna `systems.harness_token_encrypted`; módulo `portal/appaiforge/harness_auth.py` com `harness_token(slug)` (gera na primeira leitura, guarda cifrado) e `auth_headers(system)`. Teste unitário: token estável entre leituras, diferente por sistema, cifrado no banco. Verificar rodando o teste.
- [x] 1.2 `OpencodeHarness` e `ClaudeCodeHarness` enviam `Authorization: Bearer` em toda chamada HTTP (resolvedor injetado, como o de `base_url`); `agent_queue` injeta `harness_auth.auth_headers`. Teste unitário com servidor HTTP local que exige o token: 401 sem token, sucesso com token, em todas as rotas usadas. Verificar rodando o teste.
- [x] 1.3 `provisioning.provision_system` entrega `AIDB_HARNESS_TOKEN` na env de sistemas com agente (nunca nos só implantação); `write_agent_profile` grava `harness_auth`, `harness_backend_port` e `backend_password_env`, e `bind_tcp_ports` passa a ser a porta em que o agente de fato escuta. Teste unitário do perfil gravado e da env. Verificar rodando o teste.
- [x] 1.4 `agent_profiles`: `opencode` escuta em `127.0.0.1:4097` com `harness_auth: supervisor-proxy`; `claude-code` com `harness_auth: token-env`. Atualizar `test_agent_profiles.py`. Verificar rodando o teste.

## 2. Imagem base: supervisor, proxy e shim

- [x] 2.1 `afsupervisor/harness_auth.py`: proxy autenticador (Bearer com `hmac.compare_digest`, troca pelo Basic interno, corpo em streaming) e `set_non_dumpable()`. Teste unitário com backend falso: 401 sem token e com token errado, sucesso com token, cabeçalho interno repassado, SSE repassado em streaming. Verificar rodando o teste.
- [x] 2.2 `Supervisor`: retira o token do ambiente, falha fechado sem token ou sem `harness_auth`, sobe o proxy no modo `supervisor-proxy` e entrega o token só ao agente no modo `token-env`; a app nunca recebe o token. Testes em `test_supervisor.py`. Verificar rodando o teste.
- [x] 2.3 `sandbox.apply_app_net_deny` e uso em `Supervisor.start_app` no modo `sandboxed` (falha não sobe a app). Teste unitário real de Landlock (pulado sem suporte): porta negada, outra porta livre, ambiente de processo de fora ilegível. Verificar rodando o teste.
- [x] 2.4 Shim: confere o token em toda rota, recusa subir sem token, não repassa o token à CLI, `PR_SET_DUMPABLE=0`, escuta conforme o perfil. Testes em `base-image/claude-code-shim/test_shim.py`: 401 sem token e com token errado em POST e GET, sucesso com token. Verificar rodando o teste.

## 3. Driver Kubernetes

- [x] 3.1 `publish` não inclui a porta `harness` no `Service` de sistema só implantação. Teste unitário com API falsa. Verificar rodando o teste.

## 4. Documentação

- [x] 4.1 `docs/seguranca.md`: autenticação da API do agente, o que cada modo de execução garante e os limites conhecidos. Verificar lendo a seção.

## 5. Verificação

- [x] 5.1 Rodar `portal/tests/unit` e os testes da imagem base tocados e verificar que passam.
- [x] 5.2 Validar com o opencode 1.19.5 real: proxy do supervisor na frente de um `opencode serve` local com senha, 401 sem token e 200 com token em `/session` e `/event`.
- [x] 5.3 Rodar `detect_changes` do GitNexus e conferir os fluxos afetados.

## Workflow follow-up

- Arquivar a change (`openspec archive`) antes de abrir o PR.
