# Segurança

← [README](../README.md)

## Quem pode o quê em cada app

A regra é conferida no serviço, não só na tela: uma ação sem permissão é recusada sem efeito, e uma ação
sem autor também ([ADR 0038](adr/0038-dono-usa-admin-configura.md)).

| Quem | Pode |
|---|---|
| Usuário da app (`app_user`, ou membro de um grupo com acesso) | abrir a app |
| Dono (editor que criou a app) e admins | conversar com o agente; ligar e desligar bancos e APIs externas já autorizados; dispensar avisos; guardar e restaurar versões; guardar ou descartar alterações não salvas; enviar para aprovação; pedir ajuda ao administrador; mudar nome e capa; implantar versões num sistema só implantação, também no portal de produção |
| Só admins | repositório, chave, token de API, sincronização e divergência; rede e domínios; provedor de LLM e revogação de inferência; ver o código e a auditoria; excluir versões; arquivar e excluir a app; implantação automática e segredo do webhook; segredos externos |
| DB Manager e admins | catálogo de conexões; autorizar para uma app, com alias e modo; revogar |

O DB Manager soma essa capacidade ao próprio tipo e não ganha acesso às apps por causa dela. Quem não é
admin não recebe os ajustes técnicos nem no HTML da página, e um link antigo para eles abre a conversa.

## Gate de operações destrutivas

Toda SQL que toca os bancos das conexões passa pelo **gate** (classificador canônico com sqlglot — [ADR 0017](adr/0017-gate-de-operacoes-destrutivas-com-classificador-sql.md), spec `destructive-gate`):

| Classe | Exemplo | Comportamento |
|---|---|---|
| **normal** | `DELETE FROM clientes WHERE id = $1` (escopo por chave) | executa sem atrito |
| **confirmável** | `DELETE FROM clientes` ou `WHERE cidade = 'X'` | **sempre recusada** em `enforce` ([ADR 0023](adr/0023-confirmavel-recusado-direto-sem-pedir-aprovacao.md)) |
| **bloqueada** | DDL (`DROP`/`TRUNCATE`/`ALTER`/...) e comandos que o parser não interpreta (`CALL`, `PREPARE`/`EXECUTE`, DDL de MySQL como `MODIFY COLUMN`) | **sempre recusada** (exceto pelo agente em `schema_admin`, abaixo) |

Desde a etapa 4 do confinamento ([ADR 0021](adr/0021-gate-de-sql-no-data-plane-via-sidecar-proxy.md)), o gate roda no **data plane**: cada sistema com conexão Postgres/MySQL ganha um **sidecar** (`<slug>-dbgate`, mesmo network namespace do container do sistema) que fala o protocolo de fio do banco e classifica cada statement antes de repassá-la — não depende de reconhecer SQL dentro de texto de bash, e cobre tanto o agente quanto a app gerada. O container do sistema nunca vê a credencial real: `DATABASE_URL_<ALIAS>` recebe um DSN de loopback sem usuário/senha, e a configuração do agente só o endereço HTTP do MCP de banco, que o próprio sidecar serve; só o sidecar guarda o segredo e abre a conexão de verdade.

- **Pelo agente/app**: dois listeners por conexão (um para o MCP do agente, outro para a app gerada via `DATABASE_URL_<ALIAS>`) atribuem a origem sem ambiguidade. O agente não alcança nenhum dos dois: o MCP de banco roda no sidecar e é o único caminho dele até os dados. Em `enforce`, `bloqueada` e `confirmável` têm o **mesmo tratamento**: nenhuma das duas chega ao banco, nenhuma pede decisão de ninguém — o proxy recusa na hora (erro de protocolo ao cliente). Achado ao vivo que motivou isso ([ADR 0023](adr/0023-confirmavel-recusado-direto-sem-pedir-aprovacao.md)): segurar `confirmável` e pedir aprovação por um card genérico deixava passar um `DELETE` sem `WHERE` disfarçado, se alguém aprovasse por hábito. Quando há uma run ativa do agente, a recusa aparece no chat com a statement e o motivo.
- **Dois modos, por flag** (`DB_GATE_MODE`): `enforce` (default) torna o proxy o gate de verdade — `bloqueada`/`confirmável` são recusadas na hora e os globs de SQL somem do `permission.bash` do agente (ficam só os não-SQL); `shadow` classifica e **audita sem bloquear nada**, útil pra observar um sistema específico antes de confiar nele (`appaiforge compare-gate-decisions`, ver [roadmap](roadmap-confinamento-do-agente.md)). Trocar entre os dois é mudança de configuração, não de código.
- **Na app gerada**: a camada `dbgate.py` (obrigatória nas guidelines) dispara um diálogo com a contagem estimada de linhas antes de executar operações confirmáveis; DDL é recusada — cinto-e-suspensório com o proxy, que já classifica a mesma statement antes dela chegar ao banco. Essa confirmação é da interface da app pros usuários dela, sem relação com o chat agente↔editor acima.
- **Auditoria**: toda decisão (aprovada/recusada/bloqueada/sombra/liberada) fica na seção "Gate de destrutivas" da página do sistema, com autor, SQL, origem e data.
- Apps geradas **antes** desta mudança migram para a camada na próxima edição pelo agente.

### Modos de acesso por sistema e `schema_admin`

As conexões ficam num catálogo gerido pelo DB Manager, que autoriza cada uma para um sistema
com um alias e um **modo de acesso**; o dono do sistema só liga e desliga o que foi autorizado
([ADR 0036](adr/0036-catalogo-de-conexoes-autorizacao-e-ativacao.md) e
[ADR 0038](adr/0038-dono-usa-admin-configura.md)). Os modos, em ordem:

| Modo | Agente (só pelo MCP) | app gerada (pelo proxy) |
|---|---|---|
| `read_only` | só leitura; toda escrita recusada, também no proxy | gate normal |
| `read_write` | DML com gate normal + **DDL que só acrescenta** (`CREATE TABLE/SCHEMA/INDEX/VIEW/SEQUENCE`, `ALTER TABLE … ADD COLUMN`) | gate normal (DDL recusada) |
| `schema_admin` | **DDL e DML em massa liberados** | gate normal (DDL recusada) |

O agente lê com `read_query`, `list_tables` e `describe_table` e escreve com `execute_sql`. A
recusa volta como mensagem da ferramenta, com o motivo (ex.: "exige o modo DDL liberada").
`psql`, `mysql`, drivers e scripts no bash do agente não alcançam o banco: o Landlock de rede
libera ao agente só a porta do MCP, nunca as do proxy nem a do banco real.

- **`schema_admin` vale só para o agente.** O sidecar libera `bloqueada` e `confirmável` apenas
  no listener de origem `agente` de uma conexão nesse modo; o listener da app nunca recebe a
  liberação, e a camada `dbgate.py` da app continua recusando DDL. Serve para o agente criar e
  reestruturar tabelas no começo de um sistema.
- **Toda statement liberada é auditada** como decisão `liberada` no histórico do gate, com a
  classificação original (`bloqueada` ou `confirmável`). Não há aviso no chat: não é uma recusa.
- **O rebaixamento é manual.** Enquanto a conexão estiver em `schema_admin`, a página do sistema e
  a lista de autorizações do DB Manager mostram "DDL liberada desde <data>". O DB Manager pode
  mudar o modo a qualquer momento; se a conexão estiver ligada, o sistema é reprovisionado.
- **Banco compartilhado.** Uma DDL feita por um sistema pode quebrar outro que usa o mesmo banco.
  Ao conceder `schema_admin` numa conexão autorizada para outros sistemas, o portal lista esses
  sistemas e pede confirmação.
- **Em modo `shadow` o `schema_admin` não muda nada**, porque em sombra nada é recusado.
- **BigQuery não tem `schema_admin`** nem proxy de wire protocol: o MCP dele também roda no sidecar, e o `execute_sql` dele só aceita o que o modo permite.
- **A chave da Service Account do BigQuery fica só no sidecar.** A app recebe
  `DATABASE_URL_<ALIAS>=bigquery://<projeto>/<dataset>?user_supplied_client=True`, sem credencial, e
  `BIGQUERY_ENDPOINT_<ALIAS>`, um gateway HTTP em loopback servido pelo sidecar. O gateway repassa a API
  REST do BigQuery acrescentando o token da Service Account, descarta qualquer `Authorization` vindo da
  app e só aceita caminhos do projeto da conexão (o resto recebe 403). Antes, a chave ia inteira no
  ambiente da app, e o agente, no mesmo container, conseguia lê-la pelo `/proc` da app. O agente não
  alcança o gateway: o Landlock dele só libera a porta do MCP. A Storage Read API (gRPC) não passa
  pelo gateway.
- **O gate vale no gateway do BigQuery.** O SQL que a app envia (`jobs.query` e `jobs.insert`) é
  classificado no dialeto do BigQuery, com as mesmas classes do Postgres e do MySQL. O que a API REST
  faz sem SQL conta como bloqueado: jobs de carga, cópia e exportação, consulta com `WRITE_TRUNCATE`
  numa tabela de destino, upload de arquivo, e criar, alterar ou excluir dataset, tabela, rotina ou
  modelo. `EXPORT DATA`, `LOAD DATA` e `EXTERNAL_QUERY` também são bloqueados. Leitura, `insertAll`
  e DML com `WHERE` restritivo passam. Em `enforce` o pedido recusado recebe 403 sem chegar ao
  Google; em `shadow` passa e fica na auditoria. Consulta em SQL legado (`[projeto:dataset.tabela]`)
  não é interpretada e conta como bloqueada. O MCP do agente usa o mesmo dialeto.

**Limitação conhecida: em PostgreSQL/MySQL, `read_only` não bloqueia escrita da app gerada.** O
proxy recusa escrita do agente numa conexão `read_only`, mas o listener da app segue o gate normal: a
app ainda consegue escrever (DML escopado). Para isolamento real de leitura, cadastre no catálogo uma
conexão com um usuário de banco que só tenha permissão de leitura. No BigQuery, `read_only` vale
também para a app: o gateway pede o token com escopo `bigquery.readonly`, e o próprio Google recusa
a escrita.

## Autenticação da API do agente

O portal fala com o agente de cada sistema por HTTP (o `opencode serve` ou o shim do `claude-code`).
É por essa API que se criam sessões, se enviam prompts, se leem os eventos da conversa e se
**respondem os pedidos de permissão do agente**. Ela só atende quem apresenta o **token de serviço
do sistema** (`Authorization: Bearer`); sem token ou com token errado a resposta é 401, com
comparação em tempo constante.

- **Token**: aleatório (256 bits), um por sistema, gerado pelo portal e guardado cifrado. **Só o
  portal o conhece.** O container recebe apenas o resumo SHA-256 dele, na variável
  `AIDB_HARNESS_TOKEN_SHA256`; nem o token nem o resumo entram no arquivo de perfil.
- **Conferência pelo resumo**: quem atende a API calcula o SHA-256 do token apresentado e compara
  com o resumo. O resumo não abre a API (apresentá-lo como token dá 401) e não permite recuperar o
  token. Por isso pode ficar na env do container: um processo criado por `docker exec` ou pelo exec
  do Kubernetes herda essa env e não encontra nela credencial da API do agente. Vale também para os
  comandos que o portal executa no container, como a instalação de dependências de uma implantação.
- **Supervisor**: retira o resumo do próprio ambiente antes de criar qualquer processo e se marca
  como não inspecionável (`PR_SET_DUMPABLE=0`), o que protege a senha interna do agente. A app
  gerada não herda o resumo.
- **opencode**: quem atende a porta do harness (4096) é um proxy do supervisor, que confere o token
  e repassa ao `opencode serve`, agora só em loopback (`127.0.0.1:4097`). Esse trecho interno usa
  a autenticação nativa do opencode com uma senha gerada a cada boot. O token do sistema nunca
  chega ao container.
- **claude-code**: o shim recebe o resumo do supervisor, confere o token em toda rota, não repassa
  o resumo à CLI e também se marca como não inspecionável.
- **Sem resumo, sem agente**: container sem `AIDB_HARNESS_TOKEN_SHA256`, com um valor que não é um
  SHA-256, ou com um perfil que não declara a forma de autenticação, não sobe o agente. A app sobe
  normalmente. A variável antiga `AIDB_HARNESS_TOKEN` não é lida.
- **App gerada no modo `sandboxed`**: sobe com uma regra de rede (Landlock) que nega conexão TCP
  às portas do harness, e com um filtro que nega MPTCP e SCTP, que contornariam essa regra. Sem
  ela, a app falaria com o agente por `127.0.0.1`, já que os dois dividem
  o namespace de rede. Dentro desse domínio a app também deixa de ler o ambiente dos outros
  processos do container pelo `/proc`.

Limites conhecidos:

- **Modos `legacy` e `reduced`**: o agente não tem Landlock. O bash dele enxerga a senha interna
  no próprio ambiente e conecta ao opencode em loopback. Nesses modos o token barra outros
  workloads da rede, não o agente do próprio container. Só o `sandboxed` promete conter o agente.
- **Kernel com Landlock sem direitos de rede** (ABI abaixo de 4): a regra de rede da app não é
  instalada, como já ocorre com a rede do agente, e o supervisor registra o aviso.
- **Sistemas criados antes desta proteção** seguem com a API aberta até serem reprovisionados com
  a imagem nova. No Kubernetes a reconciliação recria o Pod quando a imagem muda; no Docker o
  reprovisionamento é manual.
- A regra de rede da app nega as portas do harness para **qualquer destino** (o Landlock filtra
  por porta): uma app que precise de um serviço externo exatamente na 4096, 4097 ou 8091 falha.

## Confinamento do agente

Cada sistema roda num container próprio sob um de três **modos de execução**, fixado na criação
e nunca trocado automaticamente ([ADR 0018](adr/0018-perfil-de-runtime-do-agente-e-identidade-reduzida.md),
[ADR 0019](adr/0019-sandbox-seccomp-landlock-no-supervisor.md), roadmap
[`roadmap-confinamento-do-agente.md`](roadmap-confinamento-do-agente.md)):

| Modo | Usuário | Capabilities | Landlock + seccomp |
|---|---|---|---|
| `legacy` | root | todas | não |
| `reduced` | `agent` (uid 1000) | nenhuma (`cap_drop: ALL`) | não |
| `sandboxed` | `agent` (uid 1000) | nenhuma | **sim** |

Sistema novo recebe `sandboxed` automaticamente se o host suporta Landlock; sem suporte, a criação é
recusada (padrão). Com `APPAIFORGE_REQUIRE_SANDBOX=false`, ele é criado em `reduced`, com aviso. Sistemas criados antes do ADR 0018 ficam em `legacy` — ver "Migrar um sistema para
`sandboxed`" abaixo.

**Como o confinamento funciona** (modo `sandboxed`): o supervisor (`afsupervisor`, PID 1 do
container) aplica dois mecanismos auto-impostos e não-privilegiados no processo **filho** que vai
virar o agente (`opencode serve`), nunca em si mesmo — ambos são herdados por todo processo que o
agente gerar (bash, python, o script que ele escrever) e **irrevogáveis** depois de aplicados:

- **seccomp** nega um denylist de syscalls perigosas (`ptrace`, `bpf`, `mount`, `setns`,
  `perf_event_open`, `process_vm_readv`/`writev`, `pivot_root`, `io_uring_setup`, namespace de
  usuário por `unshare`, `clone` ou `clone3`, entre outras) e todo socket IP que não seja TCP comum
  (UDP, bruto, MPTCP, SCTP), além do TCP Fast Open, que o Landlock de rede não confere — tudo o mais
  é permitido.
- **Landlock de filesystem** nega acesso fora do declarado no perfil do agente
  (`appaiforge/agent_profiles.py`): leitura+execução só em `/workspace`, `/opencode-config`,
  `/usr`, `/lib`, `/opt`, `/proc`, `/dev` e um conjunto explícito de arquivos sob `/etc`
  (resolução de nome, fuso horário, cache do linker, cadeia de certificados — **não** o diretório
  inteiro); escrita só em `/workspace`, `/tmp` e os caches do `$HOME` do agente. Qualquer coisa
  fora dessas listas — `/etc/passwd`, `/etc/shadow`, `/root`, os workspaces de outros sistemas —
  fica negada pelo kernel, não por um pedido de permissão que o agente poderia simplesmente
  receber "sim" de um editor apressado.
- **Landlock de rede** ([ADR 0022](adr/0022-confinamento-de-rede-por-porta-tcp-via-landlock.md)),
  empilhado por cima do de filesystem: conexão TCP de saída só nas portas calculadas para o
  sistema — a porta do MCP de banco de cada conexão ativa (servido pelo sidecar; nenhuma porta do
  proxy de banco, que fica só para a app) e a porta
  do proxy HTTP(S) de saída (abaixo). O broker de inferência e a resolução de nomes passam por esse
  proxy: a regra é por porta, em qualquer endereço, e liberar a do broker ou a 53 liberaria a mesma
  porta em qualquer host. Uma ferramenta que ignore `HTTP_PROXY` não chega ao broker. Fecha o bypass que as etapas 3/4 deixavam aberto: antes, um agente confinado por
  filesystem ainda alcançava o Postgres/MySQL real direto, por fora do proxy, bastando descobrir o
  endereço — a regra de porta do Landlock é agnóstica de endereço, então nega isso mesmo que o
  agente ache o host real.

**O que isso substitui**: a permissão `external_directory` do próprio opencode (pedia confirmação
no chat toda vez que o agente tocava um caminho fora do workspace, inclusive **falsos-positivos**
de caminho absoluto já dentro dele) hoje é liberada sem perguntar
(`permission.external_directory: "allow"`) — a barreira real passou a ser o Landlock, que o
sistema operacional aplica de verdade e não depende de ninguém clicar em "Aprovar".

**Proxy HTTP(S) de saída** ([ADR 0024](adr/0024-proxy-http-s-de-saida-obrigatorio-por-sistema.md)):
443 e 80 saíram da lista fixa do Landlock — a única saída HTTP(S) do agente passa por um sidecar
(`<slug>-httpsproxy`, mesmo network namespace do sistema), que só libera `CONNECT`/requisição HTTP
para um destino (`host:porta`) numa **allow-list calculada por sistema**: o host do provedor de LLM
configurado (quando o broker está desligado) ou o host:porta do broker (quando está ligado — nunca
os dois), mais os registros de pacote (`pypi.org`, `files.pythonhosted.org`, `registry.npmjs.org`).
`HTTP_PROXY`/`HTTPS_PROXY` são injetadas automaticamente no ambiente do container; o proxy nunca
decripta TLS, só faz o túnel.

- **Acesso à internet** (chave em Ajustes técnicos → Rede e domínios, por sistema, só para admins): desligado, o proxy não libera
  nenhum destino externo — o broker de inferência (quando habilitado) continua na lista, porque o
  agente só o alcança por este proxy.
- **Modo restrito** (chave na mesma seção, por sistema): ligado, a allow-list acima é **substituída
  por completo** (menos o broker) pela lista de domínios cadastrada ali — nasce pré-populada com os registros de
  pacote, editável só por admins.

**Limites aceitos por ora**: exfiltração via LLM pelo próprio prompt é um limite irredutível (o
endpoint é legítimo, o agente pode mandar conteúdo do workspace por ele). A app gerada roda sem
confinamento de arquivos; da rede, só perde as portas do agente (abaixo). Sistemas em `legacy`/`reduced`
não têm nenhuma (ou só a de filesystem) dessas garantias.

**O que a app gerada não recebe.** No modo `sandboxed`, ela não conecta à API do agente, à porta de
origem `agente` do proxy de banco nem ao MCP de banco: o acesso dela ao banco passa só pela porta de
origem `app`, com o gate dessa origem. Em todos os modos, ela sobe sem a credencial do provedor de LLM
e sem as variáveis internas do supervisor. UDP continua liberado para ela: no Kubernetes, a rede do Pod
o limita ao DNS do cluster ([Isolamento de rede dos sistemas no cluster](#isolamento-de-rede-dos-sistemas-no-cluster));
no driver Docker, não há filtro.

### Repositório git do sistema fora do workspace

O histórico de checkpoints de cada sistema vive **fora** do workspace (change
`isolate-workspace-repository`): o workspace é só a árvore de trabalho, e o repositório (objetos,
refs, config, hooks) fica onde o agente e a app gerada não alcançam:

| Driver | Onde fica o repositório | Quem monta |
|---|---|---|
| Docker | `APPAIFORGE_GITDIRS_DIR/<slug>` (volume `gitdirs`, padrão `/gitdirs`) | só o portal |
| Kubernetes | PVC `appaiforge-sys-<slug>-gitdir` | só o container auxiliar `git` do pod |

Toda operação git do portal (`appaiforge/git_backend.py`) roda com `GIT_DIR`/`GIT_WORK_TREE`
explícitos, ambiente construído do zero (`HOME` inexistente, `GIT_CONFIG_GLOBAL=/dev/null`,
`GIT_CONFIG_NOSYSTEM=1`) e com `core.hooksPath=/dev/null` e `core.fsmonitor=false` na linha de
comando. Por isso **nada que o agente escreva no workspace é executado pelo portal**: um hook,
um `core.fsmonitor`, um filtro declarado em `.gitattributes` ou um `.git` inteiro plantado não
são lidos — o git nunca rastreia um caminho `.git` da árvore de trabalho, e `.gitattributes` só
ativa um filtro que a config do repositório defina, o que a config escrita pelo portal nunca faz.

Antes dessa mudança, o portal rodava git dentro do `/workspace/.git` gravável pelo agente: hooks,
`core.fsmonitor` e filtros plantados ali executavam no processo do portal (driver Docker, como
root) ou por `exec` fora do Landlock (driver Kubernetes) — confirmado por
`tests/integration/test_workspace_repository_isolation.py` contra o código anterior.

O git roda com o uid do dono do workspace (o do agente em `reduced`/`sandboxed`, root em
`legacy`), então arquivos que o portal escreve numa restauração continuam editáveis pelo agente.
No driver Docker, antes de migrar o histórico e antes de cada restauração, o portal passa ao uid
do agente o que estiver com o root dentro do workspace (deixado por versões antigas ou pelo
`materialize` das guidelines), exceto o `.git` antigo. A varredura nunca segue link simbólico
(`os.fwalk` e `chown` relativo ao descritor do diretório), então um link plantado pelo agente não
leva a troca de dono para fora do workspace.

Sistemas anteriores à mudança têm o histórico migrado na primeira operação git: só os arquivos
de objeto do `.git` antigo são copiados, como dado, e a branch passa a apontar para o último
checkpoint **registrado pelo portal** — nunca para o que as refs do `.git` antigo dizem. O
`.git` antigo fica no workspace, intocado e sem uso pelo portal; o agente continua podendo lê-lo.

### Repositório remoto (GitLab)

Quando um sistema é vinculado a um repositório GitLab (em **Ajustes técnicos → Git e branches**, [ADR 0029](adr/0029-repositorio-remoto-por-retransmissao-no-portal.md)),
quem fala com o GitLab é o **portal**, nunca o container do sistema:

- A chave de implantação (ed25519, uma por sistema) e o token de API opcional ficam cifrados no
  banco do portal e nunca aparecem na interface, em respostas nem na auditoria. A chave só existe em
  arquivo durante a operação, num diretório temporário `0700` (em `tmpfs` quando há), apagado em
  seguida. Testes verificam que ela não aparece no sistema de arquivos, no ambiente nem nos
  processos dos containers do sistema.
- O envio sai de uma cópia bare de retransmissão do portal (`APPAIFORGE_GIT_RELAYS_DIR`), que troca
  pacotes git com o repositório do sistema. O `ssh` roda sem a config do portal (`-F /dev/null`),
  com `known_hosts` só com a chave do servidor que o editor confirmou; se o servidor apresentar outra
  chave, nada é enviado nem recebido. O git só aceita SSH como transporte.
- A rede do agente não muda: o agente confinado não alcança o servidor git.
- O portal nunca reescreve o histórico remoto (envio sem `--force`) e nunca envia `.gitlab-ci.yml`
  criado ou alterado no workspace — a definição do pipeline vem de um projeto separado.
- O GitLab registra push, merge request e pipeline em nome de quem cadastrou a chave e o token. A
  revisão humana é garantida pela branch de destino protegida, não pelo AIDB. Ver o
  [guia de preparação](gitlab.md).

### Migrar um sistema de `legacy` para `sandboxed`

Não existe CLI/UI para isso (modo é "fixado na criação e imutável" por desenho) — foi feito uma
vez, manualmente, para os sistemas que existiam antes do ADR 0018. Se precisar de novo: sistemas
`legacy` rodam como root, então o workspace inteiro é **dono de root** — trocar só o modo sem
corrigir isso prende o agente (agora uid 1000) fora dos próprios arquivos. A ordem importa:

```bash
# 1. dono do workspace para o uid do agente (ANTES de trocar o modo — enquanto
#    o container antigo ainda roda como root, o bind do host já está acessível
#    de fora dele via outro container efêmero com a mesma imagem)
docker run --rm --user root -v /opt/appaiforge/workspaces/<slug>:/workspace \
  appaiforge/base:1.21.0 chown -R 1000:1000 /workspace

# 2. dono do repositório git do sistema (fora do workspace) para o mesmo uid —
#    o portal passa a rodar o git como o agente depois da troca de modo
docker exec appaiforge-portal-1 chown -R 1000:1000 /gitdirs/<slug>

# 3. troca o modo no banco e recria o container (dentro do container do portal)
docker exec appaiforge-portal-1 python -c "
from appaiforge.db import session_scope
from appaiforge.models import System, ExecutionMode
from appaiforge.services.systems import get_system
from appaiforge.provisioning import provision_system

with session_scope() as s:
    row = s.query(System).filter(System.slug == '<slug>').one()
    row.execution_mode = ExecutionMode.sandboxed
    system_id = row.id

provision_system(get_system(system_id))
"
```

Recriar o container invalida qualquer sessão de chat aberta nesse sistema (reabre sozinha na
próxima mensagem). Confirme depois: `docker inspect appaiforge-sys-<slug> --format '{{.Config.User}}'`
deve mostrar `1000:1000`, e `docker exec appaiforge-sys-<slug> id` deve mostrar o usuário `agent`.

## Gateway de saída para segredos externos

Chaves de APIs de terceiros que as apps usam (inferência de LLM, por exemplo) ficam num catálogo
gerido só por admins (Administração → Segredos externos), cifradas como as demais credenciais
([ADR 0037](adr/0037-gateway-de-saida-para-segredos-externos.md)). O admin autoriza um segredo para um
sistema com um alias e um limite de chamadas por minuto; o dono liga e desliga.

- **O valor nunca entra no container do sistema.** A app recebe `EXTERNAL_API_<ALIAS>` com um endereço
  de loopback; o gateway (no Docker, o sidecar `<slug>-apigw`; no Kubernetes, o container
  `apigateway` do Pod; nos dois, na mesma rede do sistema) acrescenta o cabeçalho e
  repassa ao destino. Fora do portal, o valor só existe na memória desse gateway, que o busca
  quando a app chama ([ADR 0039](adr/0039-gateway-busca-a-credencial-no-portal.md)).
- **Uma chave por sistema.** O portal deriva da chave mestra uma chave para cada gateway e a entrega no
  ambiente do container dele, ao criá-lo (no Kubernetes, pelo Secret do sistema); ela não vai para o
  container do agente e da app. A chave não trafega: pedido e resposta são selados com ela
  (Fernet), porque o caminho até o portal é HTTP e o gateway divide a rede com a app. Com ela o portal só entrega o que é daquele sistema. Cada criação
  do gateway troca a chave e invalida a anterior. Um pedido selado vale 60 segundos; com relógios
  divergindo mais que isso, o portal recusa o gateway e as chamadas param.
- **Só a app alcança o gateway.** A porta dele não está entre as liberadas ao agente pelo Landlock;
  por isso a ativação exige `sandboxed` (ou sistema só implantação).
- **Preso ao destino.** A URL é montada a partir do destino cadastrado; caminhos com `..` ou que
  tentam outro host são recusados, redirecionamentos voltam à app sem ser seguidos, o TLS é sempre
  verificado e o IP resolvido é conferido a cada chamada (loopback, rede privada e metadados de nuvem
  são recusados). Se o destino ecoar a credencial, o cabeçalho some ou a resposta é interrompida.
- **Destinos da rede interna, só os declarados.** Quem instala lista, por esquema, host e porta exatos, os
  destinos que podem ser `http` ou ficar em rede privada ([como declarar](operacao.md#destinos-internos)). Um
  admin da tela não consegue abrir a rede interna. `API_GATEWAY_ALLOW_PRIVATE_DESTINATIONS` aceita qualquer
  destino `https` em rede privada; prefira a lista. Loopback, link-local e metadados de nuvem são recusados
  sempre, pelo IP resolvido, mesmo num destino declarado. Em `http`, a credencial atravessa a rede em claro:
  quem lê o tráfego entre o gateway e o destino a vê.
- **Registro sem conteúdo.** Cada chamada (método, caminho sem query, status, tamanhos, duração,
  desfecho) aparece na Auditoria do sistema; corpo, cabeçalhos e o valor nunca são registrados.
- **Revogação em até 5 segundos.** Antes de atender uma chamada, se a última conferência tem mais de
  5 segundos, o gateway confere de novo no portal. Revogar, trocar o valor, mudar o limite ou desligar
  o acesso à internet vale para as chamadas seguintes em até esse prazo; as que já estavam em andamento
  terminam. Nada é recriado. Quando sai a última API ativa do sistema, no Docker o
  gateway é removido na hora, e as chamadas em andamento caem; no Kubernetes ele fica no Pod, recusando
  tudo, até a próxima recriação. Na atualização de uma versão anterior ao ADR 0039, o gateway
  antigo não consulta o portal: uma mudança pedida o remove na hora, e todas as APIs do sistema param
  até o novo ser criado, o que espera a imagem base nova estar no host.
- **Portal fora do ar, até 15 minutos.** Sem conseguir falar com o portal (rede, tempo limite de 3
  segundos ou erro), o gateway segue com a configuração e as credenciais que tem por até 15 minutos
  desde a última conferência, e depois responde 503. Nesse intervalo, uma revogação feita no portal
  não chega a um gateway que não o alcança. Já a recusa da chave do gateway não tem tolerância: ele
  descarta o que tem na memória.
- **Valor recusado pelo destino.** A chamada que recebe 401 do destino não é repetida. O gateway busca
  a credencial de novo na chamada seguinte, no máximo uma vez por minuto por alias.

**Limite aceito**: a app, cujo código o agente escreve, usa a chave à vontade e pode repassar as
respostas para qualquer lugar, porque a rede da app não é confinada. O gateway impede que o valor
seja lido ou mandado a outro destino; o uso indevido é contido pelo limite por minuto, pelo registro
e pela revogação. Quem controla o Docker do host lê a chave do gateway no ambiente do container e,
alcançando o portal pela rede interna, obtém as credenciais daquele sistema. No Kubernetes, o mesmo vale para quem
lê Secrets ou executa comandos nos Pods do namespace dos sistemas. Um pedido de registro
capturado pode ser repetido por 60 segundos, duplicando linhas da Auditoria.

A app também pode falar direto com um destino interno, sem passar pelo gateway e sem a credencial: no
Kubernetes, a política de rede vale para o Pod inteiro; no Docker, não há filtro de rede para ela. Declare só
serviços que exigem autenticação em tudo o que não pode ficar aberto às apps.

## Destinos que o portal não alcança em nome do usuário

O teste de conexão de banco e as chamadas à API do GitLab conectam a um endereço digitado por um usuário. O portal recusa, sem conectar, o que é ou resolve para loopback, link-local (inclui `169.254.169.254`, o serviço de metadados das nuvens), endereço não especificado ou multicast. No caso do GitLab, o token de API não é enviado.

- **Endereço privado continua aceito.** Banco e GitLab internos são o caso comum. Quem cadastra conexões ainda consegue apontar para um serviço interno; o que mudou é que a falha não devolve mais o IP resolvido nem o erro do driver. O detalhe fica no log do portal.
- **`APPAIFORGE_DESTINATION_ALLOW_LOOPBACK=true`** libera loopback, para desenvolvimento.
- **Limite:** o nome é resolvido no filtro e de novo na conexão. Um DNS que troque a resposta entre as duas consultas passa.

## Borda do portal

- `/auth/logout` só aceita POST. Por GET responde 405 e a sessão continua: um link ou uma imagem em outra página não desloga ninguém.
- `/internal/*` são os endpoints que sidecars, broker e proxies chamam direto no portal. Ao que chega pelo proxy de borda (pedido com `X-Forwarded-For`) eles respondem 404. A exceção é `/internal/edge/`, o forwardAuth que o próprio Traefik chama. A autenticação desses endpoints continua sendo a de cada um: token de serviço ou, no gateway de saída, o pedido selado com a chave do sistema.
- O callback de uso do broker (`/internal/inference/usage`) lê o token só do cabeçalho `x-aidb-broker-token`. Na query string ele iria para logs de acesso.
- A rota de `/apps/<slug>` casa o caminho por segmento: `/apps/pets` não atende `/apps/pets-prod`.
- Aprovar um pedido do gate, interromper uma execução e administrar usuários e grupos conferem a permissão no banco na hora da ação. Quem foi desativado ou rebaixado com a tela aberta deixa de conseguir agir.

## Dados que viram endereço, atributo ou caminho

- **DSN das conexões.** Usuário, senha e nome do banco entram codificados na URL que o portal
  entrega ao sidecar, e o host só pode ser um nome ou um IPv4. Antes, uma senha contendo `@` e `/`
  trocava o destino da conexão, ao largo da validação de host. Os proxies decodificam do outro lado,
  então portal e imagem base precisam ser da mesma versão: com uma imagem base antiga, uma senha que
  contenha `%`, `@`, `/`, `?`, `#` ou espaço chega ao banco codificada e a autenticação falha.
- **Gateway de segredos.** A conexão é aberta no IP que passou pela checagem de destino, com o
  certificado validado pelo nome. Antes, o cliente HTTP resolvia o nome de novo, e um DNS que
  respondesse outra coisa na segunda consulta escapava da checagem. Há um conjunto de conexões por
  nome de destino, para dois nomes no mesmo IP nunca dividirem a conexão.
- **Arquivos do workspace.** A leitura confere o arquivo que foi de fato aberto, pelo descritor, e
  não o caminho resolvido antes. Trocar um componente por um link simbólico entre as duas etapas
  não leva mais a leitura para fora do projeto.
- **Atributos da interface.** E-mail, nome de grupo, de conexão e de comando do agente entram como
  valor inteiro do atributo, sem passar pelo interpretador de atributos do NiceGUI.

## Senhas e sessões

- **Hash de senha.** scrypt com N=2^17, r=8, p=1: cada conferência usa cerca de 128 MiB e meio
  segundo. O portal faz no máximo quatro ao mesmo tempo, fora do laço de eventos. Com 16 logins
  simultâneos, o portal chegou a 1 GiB; o chart o limita a 2 GiB. Não ponha menos de 1,5 GiB. Os hashes antigos (N=2^14) continuam
  valendo e são regravados no próximo login de cada conta. O hash do admin de emergência vem do
  ambiente e não é regravado: gere um novo com `appaiforge hash-password` quando puder.
  Toda recusa de login faz o mesmo trabalho (uma derivação no custo atual e uma no antigo), para o
  tempo de resposta não distinguir e-mail inexistente, conta com hash antigo e conta com hash atual.
- **Sessão.** Dura até 7 dias (`APPAIFORGE_SESSION_TTL_DAYS`) e cai depois de 12 horas sem uso
  (`APPAIFORGE_SESSION_IDLE_HOURS`; `0` desliga a regra). O uso é regravado no máximo a cada cinco
  minutos. Vale para login local e SSO; a sessão de emergência continua com o prazo próprio, mais
  curto.
- **Troca do token.** A cada 24 horas (`APPAIFORGE_SESSION_ROTATE_HOURS`; `0` desliga), a abertura de
  uma página troca o token do cookie. O anterior vale por mais 12 horas, para as abas já abertas. O
  prazo total da sessão não muda.

## TLS entre o sistema e o banco

Cada conexão Postgres ou MySQL do catálogo tem um modo de TLS, escolhido por quem gere o catálogo:

| Modo | O que faz |
|---|---|
| Sem TLS | A conexão vai em texto puro. É o padrão, e o que valia antes. |
| Exigir TLS | Cifra a conexão sem conferir o certificado. Protege de quem só escuta a rede. |
| Exigir TLS e validar o certificado | Cifra e confere o certificado pelo nome do host, contra a CA informada em PEM ou, sem ela, contra as CAs públicas. |

Não há recuo: se o modo pede TLS e o banco não oferece, a conexão falha. O teste de conexão e a
checagem de saúde do portal usam o mesmo modo do proxy do sistema; por isso uma conexão "Sem TLS"
para um banco que só aceita TLS passa a aparecer como degradada, que é como os sistemas já a
encontravam. Trocar o modo testa a conexão de novo e reinicia os sistemas onde ela está ativa. O
trecho entre a app e o proxy é loopback dentro do Pod e segue sem TLS. BigQuery é sempre HTTPS.

## Segredos e senha padrão

- **Produção** não sobe com segredo de exemplo nem com `PUBLIC_BASE_URL` fora de `https://`.
- **Chart:** `secretKey`, `dbGateProxyServiceToken` e `postgresPassword` vazios são gerados na instalação e mantidos nos upgrades. Uma instalação antiga mantém os valores que tem, inclusive os de exemplo: troque-os à mão ([Trocar a chave mestra](operacao.md#trocar-a-chave-mestra)).
- **Admin de demonstração:** sem senha fixa. Usa `APPAIFORGE_DEMO_ADMIN_PASSWORD` ou uma senha aleatória, registrada uma vez no log.
- **Compose de desenvolvimento:** tem senha e segredos conhecidos, então escuta só em `127.0.0.1`. `APPAIFORGE_BIND_ADDRESS=0.0.0.0` publica na rede; não faça isso numa rede que você não controla.

## Socket do Docker

Quem fala com o socket do Docker manda no host. Nos composes, o portal não o monta: fala com o serviço
`docker-filter` (`portal/appaiforge/docker_filter.py`), numa rede interna que os sistemas não alcançam.
O filtro só repassa as operações que o portal usa, sobre a rede dos sistemas, as imagens do AIDB e os
containers com a etiqueta de gerido. Ele remonta o pedido de criação por uma lista do que aceita: recusa
container privilegiado, capacidade ou dispositivo extra, namespace do host e pasta do host que não seja a
de workspaces ou a de configurações.

**Limite.** Entre o filtro conferir a pasta e o Docker montá-la, quem controla o portal pode trocá-la por
um link simbólico. O filtro reduz o que um portal invadido faz; não o torna inofensivo.

## Origem e assinatura das imagens

As imagens partem de uma base fixada por digest, e os binários baixados no build são conferidos por hash.
A partir da 1.20.0, a CI assina cada imagem publicada com o cosign, sem chave: a assinatura prova que a
imagem saiu do workflow deste repositório. Para conferir:

```bash
cosign verify ghcr.io/alanyoshida/appaiforge/portal:1.21.0 \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  --certificate-identity-regexp '^https://github.com/alanyoshida/aidb/\.github/workflows/ci\.yml@refs/'
```

O comando mostra o digest. Em produção, use a versão exata ou o digest (`imagem@sha256:...`), nunca
`latest`, que muda a cada release.

## Nenhum segredo nas imagens

Nenhuma imagem do projeto (portal, base e claude-code) chega ao registry com um segredo dentro. São três camadas: as duas primeiras evitam que o segredo entre, e a terceira bloqueia a imagem que o tenha mesmo assim.

1. **Contexto de build.** O `.dockerignore` da raiz e o de `base-image/` excluem `.env`, `*.env` (os `*.env.example` entram), chaves (`*.pem`, `*.key`, `*.p12`, `id_rsa*`, `id_ed25519*`), `.npmrc`, `.pypirc` e `.netrc`.
2. **Dockerfiles.** O teste `portal/tests/unit/test_container_hygiene.py` falha se um Dockerfile declarar `ARG` ou `ENV` com nome de segredo (`TOKEN`, `SECRET`, `PASSWORD`, `API_KEY` etc.), porque o valor ficaria no histórico da imagem. Ele também confere os padrões dos dois `.dockerignore`.
3. **Imagem construída.** O script `.github/scripts/scan-image-secrets.sh` roda dois detectores, e qualquer achado para a CI:
   - o detector de segredos do trivy, nas camadas e na configuração da imagem (`ENV`, labels, histórico de comandos);
   - o gitleaks, no sistema de arquivos exportado da imagem.

   Os valores saem mascarados. Na CI, ele roda em todo push e, na publicação, antes do `docker login` no GHCR, então uma imagem reprovada nunca tem como ser enviada. Para checar uma imagem local: `.github/scripts/scan-image-secrets.sh <imagem>`, a partir da raiz do repositório.

**Falso positivo.** Um achado da regra genérica num arquivo do sistema operacional ou do Node pode ser falso. Hoje, os casos conhecidos são cabeçalhos em `/usr/include/linux` e `/usr/local/include/node` e módulos do Perl. Esses caminhos ficam na allowlist de `.gitleaks-image.toml`. Um caminho novo entra lá numa PR revisada, nunca uma pasta do projeto. No histórico do repositório, `.gitleaks.toml` libera só os valores fictícios das fixtures de teste, cada um comentado.

Se um segredo real aparecer: revogue-o primeiro, depois tire-o do código. Um segredo que já foi commitado continua no histórico, e o gitleaks continua achando-o.


A CI também reprova a imagem que tenha vulnerabilidade **crítica com correção disponível** (as
demais ficam só no relatório da aba Security, gerado a cada push e uma vez por semana). Uma exceção
precisa de motivo e validade em `.trivyignore-image.yaml`; vencida, volta a reprovar.

## Páginas do portal e das apps

O portal envia uma política de conteúdo (CSP): a página só carrega, conecta e envia formulário para a
própria origem. Uma imagem de outro site numa resposta do agente não aparece, o que impede mandar dados
para fora pelo endereço dela. O Traefik acrescenta às respostas das apps `X-Content-Type-Options`,
`X-Frame-Options` e `Referrer-Policy`: uma app não abre em moldura de outro site. As apps não têm CSP,
porque cada uma carrega recursos diferentes.

## Portal e Postgres no cluster

No chart, o portal e o Postgres rodam com contexto de segurança restrito: sem escalada de privilégio, perfil seccomp `RuntimeDefault` e raiz somente leitura.

- **Portal** (e o initContainer das migrações): sem nenhuma capability. Ele grava só em volumes `emptyDir`:
  - `/configs` e `/git-relays`, como antes;
  - `/tmp`;
  - `/dynamic`, a rota do portal para o Traefik do compose, que no cluster ninguém lê;
  - `/workspaces`, onde o harness fake grava a app de exemplo.

  Ele continua rodando com o usuário da imagem, root. No compose, o portal precisa de root para acertar o dono dos workspaces e rodar o git com o uid de cada sistema.
- **Postgres:** só as cinco capabilities de que o entrypoint da imagem oficial precisa para acertar o dono do diretório de dados e trocar para o usuário `postgres`: `CHOWN`, `DAC_OVERRIDE`, `FOWNER`, `SETGID` e `SETUID`. O socket e os temporários ficam em `emptyDir`, e os dados continuam na PVC.

Um upgrade de uma instalação anterior preserva o banco: o contexto muda, mas a PVC e o dono dos arquivos são os mesmos.

## Isolamento de rede dos sistemas no cluster

No driver Kubernetes, cada Pod de sistema tem uma `NetworkPolicy` própria, criada pelo portal antes do Pod e reaplicada a cada passada da reconciliação (change `isolate-system-pod-network`). Ela nega toda entrada e toda saída, menos:

| Direção | Quem | Portas |
|---|---|---|
| entrada | controlador de entrada (Traefik) | TCP, porta da app |
| entrada | Pods do portal | TCP, porta da app e porta do harness |
| saída | DNS do cluster (`kube-dns`) | UDP e TCP 53 |
| saída | Pods do portal | TCP |
| saída | qualquer endereço fora das faixas negadas | TCP, só nas portas que o sistema usa |
| saída | Pods do broker de inferência, quando ligado e o sistema tem agente | TCP 4001 |
| saída | Pods e faixas de cada destino interno de API externa ligada | TCP, só na porta declarada |

As portas de saída são calculadas por sistema: as dos destinos do proxy HTTP(S) de saída (nenhuma com o acesso à internet desligado), a de cada banco ativo (443 no BigQuery) e a do destino de cada API externa ligada (nenhuma com o acesso à internet desligado). O broker de inferência tem regra própria, em que as faixas negadas não valem. Um [destino interno](operacao.md#destinos-internos) declarado com Pods ou faixas não entra nessa regra: tem a dele, em que as faixas negadas não valem. As faixas negadas vêm de `networkPolicy.egressExceptCidrs`; o padrão nega `169.254.0.0/16`, onde fica o serviço de metadados das nuvens.

O que isso fecha:

- **Sistema a sistema.** O Pod de um sistema não aceita conexão de outro sistema. A app de um sistema só é alcançada pelo Traefik, depois do `forwardAuth`, e pelo portal.
- **Harness.** A porta do harness do agente só aceita o portal.
- **UDP.** Nenhuma regra libera UDP além do DNS do cluster. Vale também para a app, que não tem o filtro de UDP do agente.
- **Postgres do portal.** Uma `NetworkPolicy` do chart deixa só os Pods do portal chegarem à 5432.
- **Pod sem política.** Outra `NetworkPolicy` do chart nega tudo a qualquer Pod com `appaiforge.managed=true`. Se a política do sistema faltar, o Pod fica sem rede em vez de aberto.

O portal precisa, na `Role` do namespace dos sistemas, de `create`, `update` e `delete` em `networkpolicies`. Sem a permissão, o provisionamento falha e nenhum Pod sobe sem política.

### Credenciais dos sistemas em Secret

As credenciais que os containers do Pod recebem (banco, provedor de LLM, identidade, tokens internos, chave do gateway de saída) ficam num Secret por sistema, não no spec do Pod: quem só lê Pods não as vê. O portal precisa de `create`, `update` e `delete` em `secrets` no namespace dos sistemas, e não de leitura. A lista de destinos do proxy de saída não é segredo: fica num ConfigMap montado só no container do proxy, fora do alcance do agente. Para trocá-la sem recriar o Pod, o portal usa `update` em `configmaps` e `patch` em `pods`. Um Pod criado por uma versão anterior mantém os valores no spec até ser recriado.

### O que continua aberto

- **Driver Docker.** Não há equivalente. Os containers de sistema ficam na mesma rede Docker, alcançam uns aos outros e os serviços dessa rede, e UDP sai sem filtro. O isolamento de rede descrito aqui vale só no Kubernetes.
- **Cluster cujo CNI não aplica `NetworkPolicy`.** A API aceita os objetos e nada é filtrado, sem erro nem aviso; o portal não detecta isso. Aplicam: Calico, Cilium, Antrea, e os clusters gerenciados com a opção de política de rede ligada. Não aplicam: flannel sozinho e o `kindnet` de um `kind` anterior à versão 0.24.0 (a partir dela o `kind` traz a política de rede embutida, sem configuração). Confirme no cluster: de um Pod de sistema, uma conexão para o Pod de outro sistema tem de falhar.
- **A política é do Pod, não do container.** Agente, app e sidecars dividem a rede. Uma porta liberada para o sidecar do banco ou para o proxy de saída também está liberada para a app, que roda sem Landlock: ela chega direto ao endereço do banco (sem a credencial, que só o sidecar tem) e a qualquer destino na 443, sem passar pela lista de domínios do proxy. `NetworkPolicy` não filtra por nome de domínio; a lista de domínios só vale para quem usa o proxy. O agente `sandboxed` continua preso ao proxy pelo Landlock.
- **Exfiltração por DNS.** UDP para fora está negado, mas o DNS do cluster resolve nomes de qualquer domínio. Dados codificados em consultas a um domínio de quem ataca ainda saem por ele.
- **Outros workloads do cluster.** Nas portas liberadas (443, a do banco), o sistema ainda alcança Pods de terceiros que não tenham `NetworkPolicy` própria. Para negar, inclua as faixas de Pods e de Services do cluster em `networkPolicy.egressExceptCidrs`, desde que nenhum banco ou proxy de pacotes dos sistemas fique nelas: um banco dentro do cluster deixa de conectar. Um destino interno de API externa continua alcançável se for declarado com Pods ou faixas. O DNS do cluster e o portal continuam alcançáveis, porque são liberados por rótulo.
- **API interna do portal.** Os sidecars precisam chamar o portal, então o Pod do sistema alcança os Pods do portal em TCP. O que protege os endpoints internos é o token de serviço de cada um, não a rede.
- **O nó onde o Pod roda.** No `kindnet`, o Pod de um sistema alcança o próprio nó em qualquer porta, com ou sem política: o kube-apiserver (direto na 6443 e pelo Service `kubernetes`) e o kubelet (10250) conectam mesmo com as faixas de Pods e de Services em `egressExceptCidrs` (medido no `kind` 0.30.0). O que protege os dois é a autenticação deles. Outros CNIs tratam o nó de forma diferente: teste no seu.
- **Tráfego que vem do nó.** Um Traefik com `hostNetwork` chega ao Pod com o endereço do nó, que seletor de Pod não casa: ele precisa de `networkPolicy.ingressController.cidrs`. Não conte com o CNI aceitar o que sai do próprio nó: no `kind` (kindnet), só o tráfego de processos root do nó passa, e o Traefik, que não roda como root, é barrado. O endereço a liberar é o que o Pod vê como origem. No `kind`, é o do nó na rede de Pods (o primeiro da faixa de Pods do nó, por exemplo `10.244.0.1/32`); a faixa dos nós não funciona lá. Testado no `kind` de um nó só; com o controlador em outro nó, a origem depende do CNI.
- **IPv6.** A regra de saída só libera IPv4. Num cluster de pilha dupla, a saída IPv6 dos sistemas fica negada.

### Atualizar uma instalação anterior

A política que nega tudo aos Pods de sistema entra no `helm upgrade`; a de cada sistema, na primeira passada da reconciliação do portal novo, logo depois da subida. Entre uma e outra, as apps dos sistemas ficam inacessíveis: 5 segundos num `kind` com dois sistemas. Os Pods não são recriados.

Desligar (`networkPolicy.enabled=false`, recusado num portal de produção) remove as políticas do chart e faz o portal apagar a de cada sistema na reconciliação.
