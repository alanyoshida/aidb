## Context

O ambiente de um container é imutável depois que o Pod é criado, e a lista de destinos ia nele. Por isso cada troca
passava por `provision()`, que apaga e cria o Pod.

## Decisions

**D1. A lista vai num ConfigMap próprio, montado só no proxy.** O kubelet atualiza o arquivo montado (como diretório, sem
`subPath`) e o proxy o relê a cada segundo. A lista não é segredo. O agente não a alcança nem a altera: o volume é só
leitura e só do container do proxy. Alternativas descartadas:

- *Buscar no portal, como o gateway de APIs faz*: exigiria outra chave por sistema e uma regra para quando o portal
  estiver fora. O ConfigMap sobrevive ao portal e ao reinício do container.
- *Escrever no container por `exec`*: a lista se perderia quando o container reiniciasse, e ele voltaria com a antiga.

**D2. O portal toca uma anotação do Pod depois de gravar o ConfigMap.** Sem isso o kubelet pode levar mais de um minuto.
A anotação guarda o resumo da lista; igual, nada é escrito.

**D3. A política de rede vem antes da lista.** Ao desligar a internet, as portas fecham na hora para conexões novas,
mesmo que o proxy ainda não tenha relido o arquivo.

**D4. Destino retirado derruba a conexão aberta.** O proxy associa cada conexão ao destino e corta as que a lista nova não
permite. As outras seguem.

**D5. Na dúvida, não abre.** Sem nunca ter lido uma lista válida, o proxy não libera nada. Depois disso, arquivo ausente
ou inválido mantém a última lista, com aviso no log.

**D6. Pod antigo é divergência.** Um Pod cujo proxy não tem o arquivo montado é recriado pela reconciliação, uma vez.

O driver Docker não muda: ele já troca só o proxy.

## Risks / Trade-offs

- Se a API do cluster falhar no meio da troca, a lista antiga vale até a reconciliação seguinte (5 minutos por padrão).
  O erro vai para o log do portal. Antes, a mesma falha deixava o sistema sem Pod até a mesma reconciliação.
- `patch` em `pods` não aumenta o alcance do portal, que já cria, apaga e executa comandos nesses Pods.
