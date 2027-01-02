## Context

O OpenCode instala `@opencode-ai/plugin` nas pastas de configuração em que consegue escrever. O AIDB não usa plugins.
Medido com a imagem 1.22.0 e uma conversa vazia: com npm, 100% de um processador por mais de um minuto, sem terminar;
sem npm, cerca de 190 MB e processador parado.

## Decisions

**D1. Pasta só para leitura.** O supervisor cria a pasta, expõe nela os comandos do OpenSpec e tira a permissão de
escrita. Num reinício do container, devolve a permissão só se precisar refazer o link. Alternativas descartadas:

- *npm em modo offline no ambiente do agente*: resolve, mas o shell do agente herdaria isso e o `npm install` das apps
  deixaria de funcionar.
- *Tirar o npm da lista de destinos*: o mesmo problema.
- *Trazer o pacote pronto na imagem*: mais uma dependência para manter, de algo que não é usado.

**D2. Não é uma barreira de segurança.** O agente roda com o mesmo usuário e pode devolver a permissão. A regra só evita
a instalação automática.

**D3. GLM como `zai`.** É o tipo do LiteLLM para a Z.ai e aceita `thinking`. Alternativa descartada: `drop_params`, que
apagaria em silêncio parâmetros de qualquer provedor.

**D4. Só `reasoning_effort` é descartado, e só no GLM.** O Claude Code com raciocínio ligado chega ao LiteLLM com esse
parâmetro, que a Z.ai não tem. O pedido passa, e o nível de raciocínio fica a cargo do modelo.

## Risks / Trade-offs

- Uma versão futura do OpenCode pode exigir escrita nessa pasta. O teste com a imagem real pega isso.
