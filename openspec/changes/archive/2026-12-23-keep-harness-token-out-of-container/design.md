# Design

## Context

O token de serviço da API do agente (change `authenticate-agent-harness-api`) chega ao container
pela env do container. O supervisor (PID 1) o tira de `os.environ` e chama `PR_SET_DUMPABLE=0`, o
que protege o token da app gerada e do agente. Não protege de um processo criado por exec: o
runtime monta o ambiente desse processo a partir da configuração do container, não do ambiente
atual do PID 1. O portal cria processos assim (`exec_in_app` nos dois drivers, chamado da
implantação), e alguns executam código do workspace, fora de qualquer domínio Landlock.

Fatos que restringem a solução:

- Supervisor, agente, app gerada e processos criados por exec rodam com o **mesmo uid**. Um arquivo
  que o supervisor lê, um processo criado por exec também lê.
- O exec do Kubernetes não troca de usuário; só o do Docker aceita `user=`.
- Volume de `Secret` no Kubernetes é só leitura: o supervisor não o apaga depois de ler.
- O container pode reiniciar sem o portal reprovisionar (política de reinício do Docker, reinício
  do container no Pod). O supervisor precisa voltar a autenticar sozinho.
- Sem credencial o supervisor, por desenho, não sobe o agente.
- O supervisor só **confere** o token. Quem o apresenta é o portal. Nenhum processo do container
  precisa enviá-lo a ninguém (o proxy troca o cabeçalho pela senha interna do boot; o shim é o
  ponto final).
- O token tem 256 bits aleatórios (`generate_secret`: 32 bytes de `os.urandom`).

## Goals / Non-Goals

**Goals**

- `docker exec <container> env` e o exec equivalente no Kubernetes não mostram o token.
- Nenhum processo do container, criado por qualquer caminho, obtém o token.
- Funciona igual nos dois drivers e sobrevive a reinício do container sem ação do portal.

**Non-Goals**

- Limpar o ambiente dos comandos de exec do portal em geral (as outras variáveis do container
  continuam herdadas; fica para uma change própria se for o caso).
- Conter o agente nos modos `legacy` e `reduced` (limite já registrado: o bash do agente enxerga a
  senha interna e fala com o agente em loopback).
- Rotação do token.

## Decisions

### D1 — O container recebe o resumo SHA-256 do token, não o token

O portal calcula `sha256(token)` em hexadecimal e o entrega em `AIDB_HARNESS_TOKEN_SHA256`. O
supervisor (proxy do opencode) e o shim do `claude-code` calculam o SHA-256 do que chega em
`Authorization: Bearer` e comparam com o resumo por `hmac.compare_digest`.

Isso tira o segredo do container em vez de tentar escondê-lo lá dentro. O resumo pode ficar na env
do container, ser herdado por um exec e ser lido por qualquer processo: apresentá-lo como token dá
401 (o supervisor compara `sha256(resumo)` com o resumo), e recuperar o token a partir dele é
inverter SHA-256 sobre 256 bits aleatórios.

SHA-256 simples, sem sal e sem derivação lenta (bcrypt, scrypt, Argon2): essas existem para
segredos de baixa entropia, sujeitos a dicionário. Aqui não há dicionário, e a conferência roda a
cada chamada do portal ao agente, inclusive no fluxo de eventos.

A comparação continua em tempo constante. Com o resumo ela já não vaza nada útil (quem mede o
tempo aprenderia prefixos de `sha256(tentativa)`, que não controla), mas o requisito existente da
API pede tempo constante e mantê-lo não custa.

### D2 — Resumo malformado vale como ausente

`normalize_digest` aceita exatamente 64 dígitos hexadecimais (maiúsculas e espaços nas pontas são
normalizados). Qualquer outra coisa vira string vazia, e o contrato existente se aplica: o
supervisor não sobe o agente e registra a falha; o shim recusa subir. Um resumo truncado nunca
casaria com nada, então o efeito seria o mesmo, mas a falha explícita na partida aponta a causa.

### D3 — A variável muda de nome e a antiga não é lida

`AIDB_HARNESS_TOKEN_SHA256` no lugar de `AIDB_HARNESS_TOKEN`. Reaproveitar o nome faria um
supervisor antigo tratar o resumo como token (e aceitar quem apresentasse o resumo, que agora é
legível no container) e um supervisor novo tratar um token em claro como resumo. Com nomes
diferentes, qualquer combinação desencontrada de portal e imagem cai no caso "sem autenticação":
o agente não sobe. A imagem nova não lê `AIDB_HARNESS_TOKEN` de jeito nenhum.

A change `authenticate-agent-harness-api` ainda não foi publicada em versão nenhuma, então não há
container em produção esperando o nome antigo.

### D4 — O supervisor continua tirando a variável do ambiente dos filhos e continua não inspecionável

O resumo não é segredo, mas só interessa a quem confere. `main()` segue fazendo `pop` da variável
e `_child_env` segue filtrando-a: a app gerada e o agente atrás do proxy não a recebem; o shim a
recebe do supervisor e a tira do que passa à CLI. `PR_SET_DUMPABLE=0` fica, agora pela senha
interna do agente, que vive na memória do supervisor.

O valor `harness_auth: "token-env"` do perfil mantém o nome (é o contrato portal/supervisor e
significa "o agente confere o token ele mesmo"); o que o agente recebe por env passa a ser o resumo.

### D5 — Drivers não mudam

O provisionamento monta a env e os dois drivers a repassam (`environment` do Docker, `V1EnvVar` do
Kubernetes). A correção está no que entra na env, então vale para os dois sem código por driver e
para qualquer driver futuro.

## Alternativas descartadas

- **Limpar o ambiente dos execs do portal (`env -i` com lista explícita)**, como
  `GitRepository._git_command` faz. Fecha os execs de hoje, mas o token continua na configuração do
  container: `docker exec ... env` ainda o mostra, e cada exec novo no portal precisa lembrar de
  limpar o ambiente. É defesa por convenção. Com o resumo não há o que limpar.
- **Arquivo que o supervisor lê e apaga na partida.** No Docker daria para injetar o arquivo antes
  de iniciar o container; no Kubernetes o volume de `Secret` é só leitura e o supervisor não o
  apaga. Nos dois, depois de apagado o arquivo, um reinício do container sem reprovisionamento
  deixa o supervisor sem token e o sistema sem agente. Sem apagar, um exec lê o arquivo (mesmo uid).
- **Arquivo legível só por outro uid.** Exigiria o supervisor nascer com privilégio para ler e
  depois largá-lo, o que contraria os modos `reduced` e `sandboxed`, em que o container já roda sem
  root e sem capabilities.
- **O portal envia o token ao supervisor depois da subida, por um canal que só o PID 1 lê.** O
  canal precisa distinguir o portal de um processo do container. Por exec como root e
  `SO_PEERCRED` funcionaria no Docker, mas o exec do Kubernetes não troca de usuário. Pela rede, o
  supervisor precisaria de um segredo para autenticar o portal, que cairia no mesmo problema. E em
  qualquer variante o portal teria de detectar reinícios do container e reenviar o token; até lá o
  sistema fica sem agente.
- **O supervisor busca o token no portal ao subir.** Precisa de uma credencial para se identificar,
  que teria de estar no container ao alcance de um exec.

## Risks / Trade-offs

- **Quem lê o banco do portal continua sendo quem tem o token.** Nada muda aí: o token segue
  cifrado em `systems.harness_token_encrypted`.
- **Portal e imagem base desencontrados** (um novo, outro antigo): o agente não sobe, com a falha
  registrada no log do supervisor. É o comportamento fechado; a regra de publicar os dois juntos já
  existe.
- **Modos `legacy` e `reduced`**: o agente segue alcançando a própria API por loopback com a senha
  interna. Esta change não altera esse limite.
- **Outras variáveis da env do container** continuam herdadas por exec. As que são credenciais têm
  o próprio tratamento (chaves de provedor, por exemplo, não estão no container quando o broker de
  inferência está ligado); esta change trata só do token da API do agente.

## Migration Plan

1. Publicar portal e imagem base juntos.
2. Reprovisionar os sistemas existentes (Kubernetes: a reconciliação recria o Pod quando a imagem
   muda; Docker: manual). É o mesmo passo de `authenticate-agent-harness-api`.
3. Reversão: voltar portal e imagem juntos. Não há dado a desfazer; o token guardado é o mesmo.
