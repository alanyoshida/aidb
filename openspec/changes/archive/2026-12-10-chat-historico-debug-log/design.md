# Design

## Context

O chat monta o histórico de uma execução concluída numa única função. Ela consulta os spans persistidos da execução; se houver algum, desenha só a árvore de spans, em linhas sem a marcação de debug, e não chama a renderização de eventos. Sem spans, renderiza os eventos gravados, que já passam pelo filtro de debug: comandos e arquivos alterados ganham a marcação de debug e ficam ocultos por CSS enquanto o log não tem a classe de debug ligado. Mensagens e marcadores de transição aparecem sempre.

A chave Debug só alterna uma classe CSS no contêiner do log. Qualquer elemento marcado como debug, inclusive no histórico, passa a obedecer a chave sem recarregar a página.

## Goals / Non-Goals

**Goals:**
- O histórico sempre renderiza os eventos da execução (mensagens e marcadores).
- A árvore de spans usa a mesma marcação de debug das linhas de comando, para obedecer à chave pelo mesmo mecanismo de CSS.

**Non-Goals:**
- Mudar o formato das linhas da árvore ou a consulta de spans.
- Mexer no caminho ao vivo, que lê o buffer em memória e não consulta spans.

## Decisions

- **Renderizar eventos sempre; a árvore só complementa.** A alternativa de manter a árvore e acrescentar as mensagens por fora duplicaria a lógica de renderização. Reusar a renderização de eventos mantém marcadores, artefatos e gates iguais aos do ao vivo.
- **Com spans, pular só as linhas de evento já cobertas por um span de ferramenta.** O span de ferramenta carrega o `call_id` da chamada nos atributos; uma linha de comando ou arquivo alterado com o mesmo `call_id` é a mesma chamada e não é repetida. Eventos sem `call_id`, ou cujo `call_id` não tem span (harness fake, spans perdidos), continuam como linha de evento. A alternativa de pular todas as linhas de comando quando há qualquer span perderia esses comandos, porque o span raiz existe sempre.
- **Árvore desenhada depois dos eventos da execução, no mesmo bloco.** A ordem cronológica fina entre spans e mensagens não existe nos dados (spans e eventos são tabelas distintas). Agrupar a árvore ao fim da execução é previsível e não sugere uma intercalação falsa.

## Risks / Trade-offs

- [Ferramenta que aparece nas duas fontes com `call_id` diferente] → a chamada aparece duas vezes no Debug log. Aceito: o span de ferramenta é criado a partir do próprio evento, com o mesmo `call_id`.
- [Execuções antigas sem eventos gravados] → o histórico fica só com o pedido, sem resposta; é o mesmo comportamento de hoje sem spans.
