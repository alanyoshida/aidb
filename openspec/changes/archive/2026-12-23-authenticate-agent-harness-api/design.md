# Design

## Context

Cada sistema tem um container com um supervisor (PID 1) que sobe o agente (`opencode serve` na
4096, ou o shim do `claude-code` na 8091) e a app gerada. Supervisor, agente e app rodam com o mesmo
uid e no mesmo namespace de rede. O portal fala com o agente por HTTP, pelo nome do container (rede
Docker) ou do `Service` (Kubernetes). Hoje ninguém nesse caminho apresenta credencial.

Fatos verificados antes de desenhar:

- O opencode 1.19.5 (versão pinada na imagem) **tem autenticação nativa**: com
  `OPENCODE_SERVER_PASSWORD` definido, toda rota responde 401 sem `Authorization: Basic` correto
  (testado localmente em `/session`, `/config`, `/provider`, `/command`, `/event`). Limites: a
  senha só entra por variável de ambiente do próprio processo (que o bash do agente herda), a
  comparação é `===` (não é em tempo constante) e não há esquema Bearer.
- Um processo com `PR_SET_DUMPABLE=0` tem `/proc/<pid>/environ` negado a processos do mesmo uid.
- Um processo dentro de um domínio Landlock não lê `/proc/<pid>/environ` de processos de fora do
  domínio, mesmo com o mesmo uid, e uma regra de rede "todas as portas menos N" funciona (65 mil
  regras por porta, cerca de 0,2 s para instalar).

## Goals / Non-Goals

**Goals**

- Nenhuma chamada à API do agente é atendida sem o token do sistema, venha de outro workload ou
  de dentro do container.
- O token não chega ao ambiente da app gerada nem ao do agente.
- No modo `sandboxed`, nem o agente nem a app gerada conseguem falar com a API do agente.

**Non-Goals**

- NetworkPolicy por sistema e isolamento entre Pods (change própria).
- Confinar o agente ou a app nos modos `legacy` e `reduced` (ver Riscos).
- Rotação do token pela interface.

## Decisions

### D1 — Token aleatório por sistema, guardado cifrado, gerado na primeira leitura

`systems.harness_token_encrypted` (nulo até a primeira leitura), 32 bytes aleatórios em base64url,
cifrado com `encrypt_secret`, mesmo padrão do segredo de webhook de implantação. Gerar na primeira
leitura dispensa preencher linhas existentes na migração. O portal resolve o token pelo slug do
sistema a cada chamada (os dicionários de sistema que circulam pela fila só carregam slug e perfil,
e o token não deve passear neles).

Alternativa descartada: derivar o token da `secret_key` do portal (HMAC por sistema). Dispensa
coluna e migração, mas amarra o token à rotação da `secret_key`: trocar a chave do portal deixaria
todo agente em execução recusando o portal até ser reprovisionado.

### D2 — opencode: proxy autenticador no supervisor, senha nativa só no loopback

O supervisor serve o proxy na porta do harness (`0.0.0.0:4096`), valida `Authorization: Bearer
<token>` com `hmac.compare_digest` e repassa a `127.0.0.1:4097`, onde o `opencode serve` escuta com
`OPENCODE_SERVER_PASSWORD` igual a uma senha aleatória gerada a cada boot. O proxy troca o cabeçalho
de autorização pelo Basic interno e repassa o corpo em streaming (o `/event` é SSE e o
`/session/{id}/command` só responde ao fim da execução).

Por que não usar só a autenticação nativa com o token do portal: o token ficaria no ambiente do
opencode, que o bash do agente herda, e valeria de qualquer ponto da rede (o opencode teria de
continuar em `0.0.0.0`); a comparação não é em tempo constante. Com o proxy, o que o agente enxerga
é uma senha que só serve em loopback, dentro do próprio container, e muda a cada boot.

Por que dentro do processo do supervisor (threads), e não um processo próprio: o token nunca sai
do PID 1, então não há entrega de segredo a um filho (com a janela entre o `exec` e o filho se
proteger), e o proxy fica fora do confinamento do agente sem o supervisor precisar gerir mais um
processo.

O perfil declara isso em dados: `harness_auth: "supervisor-proxy"`, `harness_backend_port` e
`backend_password_env`. O supervisor continua sem conhecer o opencode por nome.

### D3 — claude-code: o shim confere o token

O shim é código próprio: confere `Authorization: Bearer` em toda rota com `hmac.compare_digest`,
antes de qualquer roteamento. O perfil declara `harness_auth: "token-env"`: o supervisor entrega o
token ao shim por variável de ambiente no `spawn` (e só a ele). O shim lê o token, chama
`PR_SET_DUMPABLE=0` na partida (a CLI e as ferramentas dela, do mesmo uid, não leem o
`/proc/<pid>/environ` do shim) e remove a variável do ambiente que passa à CLI. Sem token, o shim
recusa subir.

### D4 — Supervisor guarda o token e falha fechado

`main()` retira `AIDB_HARNESS_TOKEN` de `os.environ` antes de criar qualquer filho e chama
`PR_SET_DUMPABLE=0`. A app gerada recebe o ambiente do supervisor já sem o token. Perfil com
`harness_auth` e nenhum token no ambiente: o supervisor não sobe o agente e registra a falha (mesmo
contrato de perfil ausente). Perfil sem `harness_auth` (entregue por um portal anterior a esta
mudança) também não sobe: a imagem nova nunca serve a API aberta.

### D5 — App gerada não conecta às portas do harness no modo `sandboxed`

Sem isto, o proxy só deslocaria o problema: a app, no mesmo namespace de rede, falaria direto com o
opencode em loopback usando a senha interna que o agente enxerga e poderia gravar no código dela.
No modo `sandboxed` o supervisor aplica à app, entre o `fork` e o `exec`, um ruleset Landlock só de
rede que permite conexão TCP a todas as portas, menos a do harness e a interna. O filesystem da
app não é restringido. Efeito colateral desejado: dentro de um domínio Landlock, a app também
deixa de ler `/proc/<pid>/environ` do supervisor, do agente e de processos criados por `exec`.

Falha ao instalar a regra: a app não sobe e a tentativa se repete com o backoff normal (o modo
`sandboxed` promete confinamento; mesmo contrato do agente). Landlock sem direitos de rede (ABI
abaixo de 4): a regra não é instalada e fica o aviso, como já acontece com a rede do agente. O
placeholder (código do próprio supervisor) não é confinado.

### D6 — Porta no `Service` do Kubernetes

O portal alcança o agente pelo DNS do `Service`, então a porta do harness não pode sair do
`Service` de sistemas com agente. Sai do `Service` de sistemas só implantação, que não têm agente.
Restringir quem alcança a porta é papel da NetworkPolicy (fora de escopo); com o token, alcançar a
porta deixa de bastar. No driver Docker a porta nunca foi publicada no host.

### D7 — Implantação gradual

O portal envia o token sempre. Container antigo (imagem sem autenticação) ignora o cabeçalho e
segue funcionando, ainda sem proteção, até ser reprovisionado. Container novo exige o token. No
Kubernetes a reconciliação já recria o Pod quando a imagem configurada muda; no Docker o
reprovisionamento de sistemas existentes é manual.

## Risks / Trade-offs

- **Modos `legacy` e `reduced`**: o agente não tem Landlock, então o bash dele lê a senha interna
  do próprio ambiente e conecta ao opencode em loopback; no `legacy` lê também o ambiente de
  qualquer processo. Nesses modos o token fecha o acesso de outros workloads, não o do próprio
  container. Mitigação: é a mesma fronteira que esses modos já declaram; só o `sandboxed` promete
  conter o agente.
- **Processos criados por `exec` no container** (comandos do portal, por exemplo a instalação de
  dependências numa implantação) herdam o ambiente do container, token incluído, e rodam fora de
  qualquer domínio. Código do workspace executado por esse caminho leria o token. Mitigação
  parcial: a app e o agente confinados não leem o ambiente desses processos. Fica registrado em
  `docs/seguranca.md`.
- **Regra de rede da app nega as portas 4096/4097 (ou 8091) para qualquer destino**, não só
  loopback (o Landlock filtra por porta). Uma app que precise falar com um serviço externo
  exatamente nessas portas falha. Aceito.
- **0,2 s a mais por subida da app** no modo `sandboxed` (instalação das regras por porta).
- **Proxy no PID 1**: um defeito no proxy não derruba o supervisor (cada pedido roda em thread
  própria e as exceções ficam nela), mas o proxy não é reiniciado sozinho se a thread de escuta
  morrer. Aceito: a thread de escuta só faz `accept`.

## Migration Plan

1. Migração adiciona a coluna (nula). Nenhum preenchimento.
2. Publicar portal e imagens base juntos (já é a regra: a imagem base tem a versão do portal).
3. Reprovisionar os sistemas existentes (Kubernetes: a reconciliação faz; Docker: manual).
4. Reversão: voltar portal e imagem; a coluna pode ficar.
