# Credenciais sob demanda no gateway de saída

Estado: aprovado em 2026-12-31. Data: 2026-12-30.
Ajuste no planejamento da etapa 1: a chave do sistema não trafega (ver "Identidade do gateway").
Marcas: **[pedido]** é decisão do responsável; **[proposta]** é escolha de quem escreveu, a confirmar.

## Intenção

As apps geradas precisam chamar APIs com chave (inferência, por exemplo) também no Kubernetes, sem ver a
chave. **[pedido]** A credencial pode vir de lugares diferentes, e um token temporário não pode exigir
mudança no cluster nem reinício do Pod a cada renovação. **[pedido]**

Hoje o gateway só existe no driver Docker e recebe a chave pronta numa variável de ambiente. Trocar a
chave recria o sidecar, o que no Kubernetes recriaria o Pod.

## Objetivos

- Mesmo gateway nos drivers Docker e Kubernetes.
- O gateway pede a credencial ao portal quando precisa e a guarda só na memória. **[pedido]**
- Uma credencial tem uma **origem**, escolhida em cada cadastro. **[pedido]**

| Origem | Exemplo | O portal faz |
|---|---|---|
| Cofre do AIDB (já existe) | chave da OpenRouter digitada no painel | decifra |
| Google Secret Manager | chave de inferência guardada lá | lê |
| AWS Secrets Manager | idem | lê |
| HashiCorp Vault (KV v2) | idem | lê |
| LiteLLM | sem chave própria | gera um token temporário por sistema |

Origem e destino são independentes: uma chave da OpenRouter pode estar no cofre do AIDB ou no Vault. O
LiteLLM é uma opção, não um requisito. **[pedido]**

## Fora do escopo

- Gravar em cofre externo: o AIDB só lê.
- External Secrets Operator: desnecessário, porque o portal lê a origem direto. **[pedido]**, ao aceitar este desenho
- OAuth, assinatura AWS nas chamadas da app e certificado de cliente.
- Usar as origens novas para a chave de LLM do próprio agente ou para senhas de banco.
- Confinar a rede da app gerada (limite já aceito).

## O que faria isto fracassar

- O valor aparecer no container do sistema, em log, na auditoria, na tela ou no spec do Pod.
- Um sistema conseguir a credencial de outro.
- Renovar um token derrubar a app ou exigir ação de alguém.

## Como funciona

```
App → gateway (sidecar, loopback) → destino
          │ pede configuração e credencial, com o token do sistema
          ▼
        portal → origem (cofre do AIDB, Google, AWS, Vault, LiteLLM)
```

### Contrato entre gateway e portal **[proposta]**

1. **Configuração**, `POST /internal/api-gateway/v1/config`: rotas do sistema (alias, destino, cabeçalho, prefixo,
   limite, revisão da credencial) e se a internet está ligada. Sem nenhum valor. Aceita a revisão conhecida e
   responde "sem mudança".
2. **Credencial**, `POST /internal/api-gateway/v1/credential`, com o alias: valor, revisão e validade (ou nenhuma).
3. **Registro das chamadas**: a rota que já existe.

- **Revogação, limite e internet:** antes de cada chamada, se a configuração foi conferida há mais de 5 s, o
  gateway confere de novo. O efeito é em até 5 s, sem recriar nada. O portal não consegue avisar o gateway
  porque ele só escuta em loopback, e abrir uma porta o exporia. As specs que hoje dizem "imediatamente" passam
  a dizer "em até 5 segundos".
- **Renovação:** o gateway pede outra credencial quando restam 20% da validade, em segundo plano. Pedidos
  simultâneos do mesmo alias viram um só.
- **Destino responde 401:** o gateway devolve a resposta à app, descarta a credencial e a próxima chamada pede
  uma nova (no máximo uma vez por minuto por alias). A chamada não é repetida, porque o corpo já foi enviado.
- **Portal fora do ar:** o gateway segue com o que tem por até 15 minutos, e nunca além da validade do token.
  Depois responde 503. Ao iniciar sem portal, responde 503 e tenta de novo.
- **Origem fora do ar:** o último valor lido vale por até 15 minutos desde a última leitura boa, e nunca além da
  validade do token. O prazo é um só: a espera no gateway não se soma à do portal. Depois, 503 só no alias afetado.
  O motivo aparece para o admin, sem o valor. Se a origem responder que o segredo não existe ou que o acesso foi
  negado, não há espera: 503 na hora.

### Identidade do gateway **[proposta]**

Hoje um único token de serviço vale para todos os sidecars. Para entregar credenciais isso não serve: quem o
obtivesse pediria a chave de qualquer sistema. Cada gateway passa a ter uma **chave do próprio sistema**, derivada
da chave mestra com finalidade própria e versão. Ela nunca trafega: pedido e resposta são selados com ela, porque o
caminho até o portal é HTTP e o gateway divide a rede com a app. O portal só entrega o que é do sistema da chave.

- Vai no Secret do sistema (Kubernetes) ou no ambiente do sidecar (Docker), nunca no container do agente.
- A troca da chave mestra aceita as chaves anteriores, como já ocorre com os outros tokens.
- `APPAIFORGE_API_GATEWAY_SERVICE_TOKEN` deixa de ser necessário. Fica aceito só para o registro das chamadas de
  sidecars antigos até serem trocados; o compose deixa de exigi-lo.
- **Atualização no Docker:** a primeira reconciliação depois de atualizar o portal troca todo sidecar do modelo
  antigo, que tem a chave no ambiente e não saberia de uma revogação. O container da app não é tocado; chamadas em
  andamento naquele instante caem.

### Kubernetes **[proposta]**

- O gateway é mais um container do Pod, só quando há API ativa. Ligar ou desligar uma API recria o Pod, porque
  muda o ambiente da app (no Docker já é assim). Trocar chave, mudar limite ou revogar não recria.
- Ligar ou desligar a **internet** do sistema já recria o Pod hoje, por causa do proxy de saída. Continua assim: o
  gateway não acrescenta outro motivo, e mudar o proxy fica fora deste trabalho.
- Quando o admin revoga ou exclui o segredo da última API ativa, o gateway sobra no Pod, sem rota nenhuma, até a
  próxima recriação. Só a **falta** do gateway conta como diferença. A variável `EXTERNAL_API_<ALIAS>` também fica
  até lá, e as chamadas são recusadas. Excluir um segredo deixa de recriar o sistema, nos dois drivers.
- `supports_api_gateway` passa a `True`. A regra de só ativar em `sandboxed` ou só implantação continua.
- A detecção de diferença do Pod passa a considerar a falta e a imagem do gateway.
- A `NetworkPolicy` ganha a porta do destino de cada API ativa.

### Destinos internos **[proposta]**

O gateway exige HTTPS e recusa rede privada, e a `NetworkPolicy` também a barra. Um LiteLLM no cluster esbarra
nos dois. A exceção é por destino, declarada por quem instala o AIDB (chart ou variável), e não pela tela:

```yaml
apiGateway:
  internalDestinations:
    - host: litellm.ia.svc.cluster.local
      port: 4000
      scheme: http
      namespace: ia
      podLabels: {app: litellm}   # ou cidrs: [...]
```

O catálogo só aceita destino privado ou `http` se host, porta e esquema estiverem nessa lista. Loopback e
metadados de nuvem são recusados sempre. É configuração feita uma vez por serviço, não por chave ou token.
A opção global `API_GATEWAY_ALLOW_PRIVATE_DESTINATIONS` continua funcionando.

**Endereço das origens:** Vault e LiteLLM são chamados pelo próprio portal, com a credencial da origem. Um endereço
privado ou em `http` só é aceito se estiver em `apiGateway.internalOrigins`, lista igual a esta, também de quem
instala. Sem isso, um admin da tela poderia fazer o portal chamar serviços internos. Um LiteLLM no cluster usado
como origem e destino aparece nas duas listas.

Limite: a política de rede vale para o Pod inteiro, então a app também alcança esse destino direto, mas sem
credencial.

### Origens

Todas implementam a mesma operação: dada a autorização, devolver valor, revisão e validade. Um cadastro de
**origem** (admin) guarda endereço e forma de acesso; cada segredo aponta para uma origem e uma referência.

- **Cofres externos:** a referência é o nome do segredo, a versão (padrão: a mais recente) e, opcionalmente, um
  campo, quando o conteúdo é JSON. O portal relê a cada 5 minutos e não grava o valor no banco. **[proposta]**
- **Acesso do portal ao cofre:** de preferência pela identidade do Pod (Workload Identity no GKE, IRSA ou Pod
  Identity no EKS, autenticação Kubernetes no Vault). Fora disso, uma credencial cadastrada pelo admin e cifrada
  como as demais (conta de serviço, chave de acesso, AppRole). **[proposta]**
- **LiteLLM:** o portal gera o token. **[pedido]** O admin informa o endereço administrativo, a chave de
  administração, os modelos permitidos e a duração (padrão 1 hora). **[proposta]**
  - Um token por autorização, guardado cifrado com a validade, para um reinício do portal não gerar outro.
  - O anterior não é apagado na renovação: vence sozinho. Na revogação, o portal o apaga no LiteLLM.
  - Orçamento é opcional e fica num *team* do LiteLLM por sistema. Preso ao token, zeraria a cada renovação.

### Tela

No cadastro do segredo, o admin escolhe a origem; os campos mudam conforme ela. Um botão "Testar" busca a
credencial e informa só se funcionou. O dono do sistema vê o mesmo de hoje e nunca a origem nem a referência.

### Auditoria

Ficam registrados cadastro e teste de origem, geração, renovação com falha e revogação, sempre sem valor.

## Restrições

- Fluxo do projeto: uma change OpenSpec por etapa, arquivada no próprio PR.
- Um portal só por instalação (sem réplicas); travas em memória bastam.
- O portal não lê Secrets do Kubernetes, e continua assim.
- Migração sem ação do admin: os segredos atuais viram origem "Cofre do AIDB".

## Abordagens consideradas

1. **Gateway pede ao portal (escolhida).** Serve chave fixa e token temporário nos dois drivers, sem mexer no
   cluster. Custo: o portal entra no caminho e lê os cofres externos.
2. **External Secrets Operator.** O portal não veria o valor vindo de cofre externo. Mas só funciona no
   Kubernetes, é mais uma peça a operar, e um token curto dependeria de duas sincronizações.
3. **Arquivo montado do Secret, relido pelo gateway.** Mais simples para chave fixa, mas não atende bem token
   temporário e atrasa a revogação.

## Etapas

Cada uma é entregável sozinha, com PR próprio.

1. **Gateway sob demanda** no Docker: contrato, token por sistema, origem "Cofre do AIDB".
2. **Kubernetes** e destinos internos. A partir daqui a OpenRouter com chave no painel funciona no cluster.
3. **Cofres externos.** Um por vez; Vault primeiro, por ser o único que se testa de verdade sem conta em nuvem.
4. **LiteLLM.** Independe da 3; as duas podem trocar de ordem.

## Verificação

- Etapa 1: os testes atuais do gateway; um sistema não obtém credencial de outro; revogação em até 5 s; portal
  fora do ar; valor ausente de logs e registros.
- Etapa 2: em `kind`, com CNI que aplica política de rede: app chama, agente não alcança o gateway, trocar a
  chave não recria o Pod.
- Etapa 3: Vault real em container; Google e AWS com respostas simuladas e um teste manual em conta real, que
  depende do responsável.
- Etapa 4: LiteLLM real em container, com token de 1 minuto renovado no meio de chamadas.

## Fica a cargo de quem constrói

Nomes de tabelas e funções, formato exato das respostas internas, bibliotecas de acesso aos cofres (chamadas
HTTP diretas são aceitáveis) e recursos do container do gateway.
