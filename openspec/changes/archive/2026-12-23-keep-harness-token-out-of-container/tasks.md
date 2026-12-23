# Tasks

## 1. Portal

- [x] 1.1 `harness_auth.py`: `TOKEN_DIGEST_ENV`, `token_digest` e `harness_token_digest`; remover `TOKEN_ENV`
- [x] 1.2 `provisioning.py`: a env entregue ao driver leva só `AIDB_HARNESS_TOKEN_SHA256`

## 2. Imagem base

- [x] 2.1 `afsupervisor/harness_auth.py`: `normalize_digest`, `bearer_matches` e `start_proxy` conferindo contra o resumo
- [x] 2.2 `afsupervisor/supervisor.py`: ler o resumo em `main`, falhar fechado sem resumo válido, entregar o resumo ao agente `token-env`
- [x] 2.3 `claude-code-shim/shim.py`: ler e conferir o resumo; recusar subir sem resumo válido

## 3. Testes

- [x] 3.1 A env entregue ao driver não contém o token e contém o resumo; sistema só implantação não recebe nada
- [x] 3.2 O supervisor recebe o resumo, confere com ele o token que o portal envia e recusa quem apresenta o resumo
- [x] 3.3 Resumo ausente ou malformado e variável antiga: o agente não sobe
- [x] 3.4 Shim: mesmas garantias (`base-image/claude-code-shim/test_shim.py`)
- [x] 3.5 `portal/tests/unit` passa
- [x] 3.6 Teste de integração `test_agent_db_mcp.py`: o exec no container não mostra o token; o teste passa a ler o token do portal (escrito, não executado aqui)

## 4. Documentação

- [x] 4.1 `docs/seguranca.md`: token fora do container; remover o limite dos comandos de exec

## 5. Verificação em ambiente real

- [x] 5.1 Docker, container descartável da imagem `appaiforge/base:1.18.1` com o `afsupervisor` desta change montado e um agente falso atrás do proxy: `docker exec env` sem o token; token aceito (200), resumo e token errado recusados (401); mesmo resultado depois de `docker restart` sem reprovisionar
- [x] 5.2 Docker, sistema provisionado pelo portal com a imagem base reconstruída e o opencode real (`portal/tests/integration/test_agent_db_mcp.py`)
- [x] 5.3 Kubernetes: mesmo roteiro com `kubectl exec` e reinício do container do Pod (cluster kind de desenvolvimento, portal 1.18.2: 401 sem token, com token errado e com o resumo; 200 com o token; igual depois de o kubelet reiniciar o container `agent` do mesmo Pod)
- [x] 5.4 Perfil `claude-code` (shim) num container real (`portal/tests/integration/test_claude_code_e2e.py` com a imagem `claude-code:1.18.2`)
