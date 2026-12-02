# Design

## Context

- **Onde o segredo poderia vazar.** A app gerada é iniciada pelo supervisor com o ambiente inteiro do container (`base-image/afsupervisor/supervisor.py`: `env = {**os.environ, ...}`) e o agente, no mesmo container, é quem escreve o código dela. Qualquer valor no ambiente da app está ao alcance do agente. Por isso o segredo não pode entrar no container (ver proposal.md — Why).
- **Padrão que o projeto já usa.** A senha do banco vive só no sidecar `dbgate` (ADR 0021) e a chave de LLM, no broker (ADR 0020). Os sidecars rodam em container próprio com `network_mode: container:<id>` do sistema: compartilham só a rede, não processos nem arquivos. O código deles vem da imagem base (`base-image/dbproxy/`, `base-image/httpproxy/`) e a configuração chega por variável de ambiente do sidecar. O `dbgate` registra decisões no portal por uma rota interna com token de serviço (`base-image/dbproxy/portal_gate.py`).
- **Confinamento.** O agente é confinado por porta (Landlock; `connect_tcp_ports` montado em `provisioning.py`). A app gerada **não** é confinada: `docs/seguranca.md` registra que nenhuma camada de Landlock a cobre, e ela pode abrir conexões diretas. O proxy HTTP(S) de saída é obrigatório só para o agente; para a app ele vale por convenção (`HTTP_PROXY`/`HTTPS_PROXY`). Ele só faz túnel `CONNECT`, sem ver o conteúdo, então não consegue injetar cabeçalho.
- **Modelo de autorização existente.** O catálogo de conexões (`db_connections`, `db_connection_grants`, `system_connection_notices`; specs `db-connections` e `db-connection-access`) já implementa "catálogo central, autorização por sistema com teto, ativação pelo dono com alias, revogação imediata e aviso". `alias_key` é o alias normalizado para variável de ambiente, único entre as ativas.
- **Restrições.** Cifra por Fernet (`security.encrypt_secret`); a auditoria descarta chaves de `details` cujo nome contenha `secret`, `token`, `key`, `chave`, `senha`; cores e estados pelos componentes da PR alanyoshida/aidb#41 (`render_dot`, `render_log`, barra lateral, cabeçalho de página); todos os sistemas atuais estão em `sandboxed` ou são só implantação.

## Goals / Non-Goals

**Goals:**
- O valor do segredo nunca existir no container do sistema, e só sair para o destino cadastrado.
- Reaproveitar o modelo de autorização das conexões e o padrão de sidecar, sem inventar um terceiro.
- Efeito imediato de revogação, troca de valor e mudança de limite, sem reiniciar a app.

**Non-Goals:**
- Impedir que a app (código escrito pelo agente) **use** o segredo: ela é a usuária legítima. O controle sobre o uso é o destino preso, o limite por minuto, o registro e a revogação.
- Confinar a rede da app gerada (limite já aceito pelo projeto; fora desta change).
- Autenticações além de cabeçalho fixo; valor bruto para a app; Kubernetes; teste automático do segredo.

## Decisions

**D1 — Modelo de dados espelhando o das conexões.**
- `external_secrets`: `id`, `name` (único), `description`, `base_url`, `header_name`, `header_prefix`, `value_encrypted`, `value_updated_at`, `created_at`, `updated_at`.
- `external_secret_grants`: `id`, `secret_id`, `system_id` (único o par), `max_rpm`, `active`, `alias`, `alias_key` (único por sistema entre as ativas, índice parcial como `uq_grant_active_alias`), `created_at`.
- `external_secret_notices`: aviso ao dono (`system_id`, `kind`, `secret_name`, `alias`, `detail`, `created_at`), com nome e alias em texto porque a autorização pode não existir mais.
- `external_api_calls`: registro por chamada (`system_id`, `alias`, `secret_name`, `method`, `path`, `status`, `outcome`, `request_bytes`, `response_bytes`, `duration_ms`, `created_at`), índice por (`system_id`, `created_at`).
*Alternativa:* generalizar `db_connection_grants` e `system_connection_notices` para os dois tipos — descartada: mexeria em tabelas e specs recém-migradas (change `add-db-manager-role`) sem ganho para o usuário.

**D2 — Sidecar novo `<slug>-apigw`, separado do proxy de saída.** Container próprio (`appaiforge.role=apigateway-sidecar`, `network_mode: container:<id>`), código em `base-image/apigateway/` (asyncio + httpx, que a imagem base já traz). Sobe só quando o sistema tem ao menos um segredo ativo, como o `dbgate`. *Alternativa:* acrescentar a função ao sidecar `httpsproxy` — descartada: o agente fala com esse processo o tempo todo; misturar nele o processo que guarda segredos aumentaria o que um defeito ali poderia expor.

**D3 — Endereçamento: uma porta, um caminho por alias.** O gateway escuta em `127.0.0.1:15600` (constante `API_GATEWAY_PORT`, fora das faixas 15400 do gate de banco e 15500 do proxy). `EXTERNAL_API_<ALIAS_KEY>` = `http://127.0.0.1:15600/<alias_key>`; o restante do caminho e a query string são anexados ao `base_url`. A porta **não** entra em `connect_tcp_ports` do agente: é isso que realiza "só a app". Como essa garantia depende do Landlock por porta, a ativação exige `execution_mode == sandboxed` ou `kind == deploy_only`; fora disso é recusada (fail-closed).

**D3a — Loopback fora do proxy de saída nos sistemas com API externa.** O container do sistema tem `HTTP_PROXY`/`HTTPS_PROXY` apontando para o proxy de saída e `NO_PROXY` vazio; clientes HTTP comuns da app (urllib, requests, httpx) mandavam a chamada a `127.0.0.1:15600` pelo proxy, que a recusava (achado na verificação). Com ao menos uma API externa ativa, `NO_PROXY=127.0.0.1,localhost` — o design do proxy já previa "vazio ou loopback". Sistemas sem API externa ficam como antes. O agente não ganha nada com isso: o Landlock por porta continua sendo o que o impede de alcançar o gateway.

**D4 — Destino preso e saída direta do gateway.** O caminho pedido é normalizado (sem `..`, sem esquema ou host), anexado ao `base_url` e a URL final é conferida de novo contra host, porta e prefixo cadastrados. `Host` é reescrito; cabeçalhos hop-by-hop e o cabeçalho de autenticação vindo da app são removidos; redirecionamentos não são seguidos; TLS sempre verificado. O gateway conecta direto ao destino, sem passar pelo proxy de saída e sem depender da lista de Domínios: o destino foi aprovado pelo admin no catálogo. A validação do `base_url` no cadastro recusa loopback, redes privadas, link-local e metadados de nuvem; o gateway repete a checagem sobre o IP resolvido a cada conexão, para um DNS que passe a apontar para dentro não virar ponte (SSRF).

**D5 — `internet_enabled` desligado bloqueia; modo restrito não afeta.** O gateway recebe a flag na configuração e recusa tudo com ela desligada. É diferente do broker (interno, não afetado) porque o gateway fala com a internet. O modo restrito e a lista de Domínios não se aplicam (D4).

**D6 — Configuração por ambiente do sidecar; atualização sem tocar o container do sistema.** O portal entrega `GATEWAY_ROUTES` (JSON: por alias, `base_url`, cabeçalho já montado com o valor decifrado, `max_rpm`) e `INTERNET_ENABLED` só no ambiente do sidecar. Revogação, exclusão, troca de valor, edição do segredo, mudança de limite e do toggle de internet recriam **só o sidecar** (função `refresh_api_gateway`, com trava por sistema como `network_policy._sidecar_lock`); a app não reinicia. Ativar e desativar mudam `EXTERNAL_API_*` no ambiente da app, então recriam o container do sistema, como a ativação de conexão já faz.

**D7 — Limite por balde de fichas em memória.** Um balde por alias no sidecar, capacidade e reposição de `max_rpm` por minuto; excedente recebe 429 com `Retry-After`. Reiniciar o sidecar zera o balde — aceito: o limite protege contra laço e abuso, não é cobrança. Teto global de `max_rpm` em configuração (`APPAIFORGE_API_GATEWAY_MAX_RPM`, padrão 600).

**D8 — Streaming e tempos.** Requisição e resposta em fluxo (`httpx` stream nos dois sentidos), sem acumular o corpo; desconexão da app cancela a chamada ao destino. Tempo de conexão de 10 s; sem limite total (respostas de LLM são longas); 300 s sem nenhum byte encerra a chamada. Requisição limitada a 20 MB.

**D9 — Registro em lote por rota interna.** O sidecar acumula as chamadas e envia ao portal a cada 2 s, ou a cada 50, em `POST /internal/api-gateway/calls`, autenticado por `APPAIFORGE_API_GATEWAY_SERVICE_TOKEN` (comparação em tempo constante, mesmo padrão do gate de banco). O envio é desacoplado da chamada: falha no portal só perde linhas de registro. O portal guarda em `external_api_calls`, descarta registros com mais de 30 dias numa rotina periódica, e os mostra na Auditoria do sistema com o `render_log` da PR #41 (gravidade: atendida 2xx/3xx neutra, 4xx/5xx do destino em âmbar, recusas e falhas em vermelho). O caminho é gravado sem query string e truncado em 300 caracteres.

**D10 — Ações de gestão na auditoria existente.** `external_secret.create|update|rotate|delete`, `external_secret.grant|revoke|limit`, `external_secret.activate|deactivate`, com `resource_type="external_secret"`. As chaves de `details` usam `nome`, `destino`, `alias`, `limite` — nunca `secret*`, `key` ou `chave`, que o saneador da auditoria descartaria — e nunca o valor.

**D11 — Interface.**
- Administração: página "Segredos externos" (id `secrets`, ícone `vpn_lock`) em `ADMIN_PAGES`, depois de Provedores de LLM: lista do catálogo, cadastro e edição (campo do valor sempre vazio, com "valor definido em <data>"), autorizações por sistema com limite, revogar, excluir com confirmação listando os sistemas (reaproveita `ConfirmDialog` de `ui/databases.py`).
- Sistema: bloco "APIs externas" dentro da seção Conexões, abaixo dos bancos — autorizados, ativar com alias, desativar, estado com `render_dot`, nome da variável e um exemplo de uso; avisos do admin no mesmo lugar dos avisos de conexão. *Alternativa:* seção própria na barra lateral — descartada por ora: seriam nove seções e a spec `system-navigation` teria de mudar; o bloco convive bem com as conexões, que são o mesmo conceito ("o que este sistema pode alcançar").
- Auditoria do sistema: terceiro log, "Chamadas a APIs externas".

**D12 — Contexto do agente e guidelines.** O contexto de conexões entregue ao agente (requirement "Contexto da conexão exposto ao agente" de `db-connections`) ganha a lista de APIs externas ativas: alias, variável, destino e descrição. As guidelines de geração passam a instruir: usar `os.environ["EXTERNAL_API_<ALIAS>"]` como URL base, não enviar cabeçalho de autenticação, nunca pedir nem embutir chaves.

**D13 — Kubernetes fica para depois, fail-closed.** O protocolo `ProvisioningDriver` ganha `refresh_api_gateway(system)` e uma propriedade `supports_api_gateway`; o driver Docker implementa, o Kubernetes devolve `False` e a ativação é recusada com mensagem clara. O gateway no pod (container extra, segredo em `Secret`) é outra change.

## Risks / Trade-offs

- [A app, cujo código o agente escreve, pode usar o segredo à vontade e mandar as respostas para qualquer lugar, já que a rede da app não é confinada] → é o uso legítimo e não há como distinguir; os controles são destino preso (o valor em si não sai), limite por minuto, registro por chamada e revogação imediata. Fica documentado em `docs/seguranca.md` como limite aceito.
- [O agente vê `EXTERNAL_API_*` no ambiente] → é só um endereço local; a porta está fora das liberadas a ele (D3), e sem `sandboxed` a ativação é recusada.
- [SSRF pelo destino cadastrado ou por DNS que muda] → validação no cadastro e checagem do IP resolvido a cada conexão (D4); só admin cadastra.
- [Segredo em log] → o cabeçalho montado nunca é logado; testes procuram o valor em logs do sidecar, respostas de erro e registros.
- [Volume de `external_api_calls`] → envio em lote, índice por sistema e data, retenção de 30 dias; se pesar, agregar por minuto numa change futura.
- [Reiniciar o sidecar derruba chamadas em andamento (revogação, troca de valor)] → aceito: são ações raras e a app vê um erro de conexão comum; documentado.
- [Mais um container por sistema] → sobe só com segredo ativo (D2).
- [Dependência da PR #41] → aplicar depois do merge dela; a spec `portal-navigation` modificada só existe a partir dali.

## Migration Plan

1. Migração Alembic cria as quatro tabelas (só adiciona).
2. Imagem base nova com `base-image/apigateway/`; rebuild obrigatório, com a versão alinhada ao portal.
3. Portal sobe com a página e os serviços; nenhum sistema muda até um segredo ser ativado.
4. `APPAIFORGE_API_GATEWAY_SERVICE_TOKEN` definido em `deploy/.env` (e no `production.env.example`); sem ele, o registro de chamadas é recusado e o portal avisa no boot.

Rollback: revogar ou desativar os segredos remove os sidecars; `downgrade` remove as tabelas. Nada no fluxo atual depende delas.

## Open Questions

- Retenção do registro de chamadas (30 dias) e teto global do limite (600 por minuto) são padrões configuráveis; ajustar com o uso real não muda o desenho.
