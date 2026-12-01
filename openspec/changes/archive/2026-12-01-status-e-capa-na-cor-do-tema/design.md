# Design

## Context

- A capa padrão é a classe `.af-cover-aurora` (gradiente fixo, texto branco) em `ui/theme.py`, usada por `ui/systems.py` e pelo preview de `ui/system_detail.py`.
- O estado do sistema é um `ui.badge` colorido por `color=positive|negative|warning` na lista (`ui/systems.py`) e no cabeçalho do sistema (`ui/system_detail.py`, atualizado a cada 2 s); os rótulos estão duplicados nos dois arquivos.
- Muitos testes E2E esperam o texto "ativo" numa etiqueta (`.q-badge`).

## Goals / Non-Goals

**Goals:** capa que acompanha o tema sem contraste forte; indicador de estado discreto e igual nos dois lugares.

**Non-Goals:** estado das conexões de banco, outras etiquetas do portal, animações.

## Decisions

**D1 — Capa padrão a partir dos tokens do tema.** `linear-gradient(135deg, color-mix(in srgb, var(--ap-accent) 30%, var(--ap-surface)), color-mix(in srgb, var(--ap-accent) 12%, var(--ap-surface)))`, nome em `--ap-text`, negrito e 1,25 rem. O gradiente herda a cor de destaque e o modo (claro, escuro, pastel) do tema, então nunca destoa da página. Um teste de contraste percorre as 12 combinações (texto sobre os dois pontos do gradiente ≥ 4,5:1). A classe passa de `.af-cover-aurora` a `.af-cover-default`. *Alternativa:* uma cor sólida — descartada: o gradiente suave mantém a capa viva sem contraste forte.

**D2 — O indicador continua sendo um `ui.badge`.** Mesma etiqueta (`.q-badge`) e mesmo texto, mas sem fundo; o círculo ou o ícone vem de `::before` e a cor, de uma classe `af-status--<estado>`. Assim os testes que leem o texto da etiqueta seguem valendo e o texto "ativo" continua o único conteúdo (nenhum nome de ícone entra no texto). O ícone de arquivado é uma máscara CSS (caixa de arquivo do Material) pintada de amarelo.

**D3 — Módulo `ui/status.py` por tons.** `render_dot(rótulo, tom)` e `set_dot(...)` (tons `ok`, `warn`, `danger`, `neutral`, `archived`) servem a qualquer estado; `render_status`/`set_status` aplicam o mapa do estado do sistema (ativo→ok, provisionando→warn, erro→danger, arquivado→archived). Usado pela lista e pelo cabeçalho do sistema, pela saúde das conexões, pelo histórico de implantações, pelo estado do repositório, pela chave de provedor e pelo usuário ativo. Os textos das etiquetas não mudam, então os testes que os leem seguem valendo; etiquetas que não são estado (tipo, modo, capacidades) ficam como estavam.

**D4 — Cores.** Verde `--ap-success`, âmbar `--ap-warning`, vermelho `--ap-danger` e um novo token `--ap-archived` (amarelo: `#bb7f00` nos modos claros, `#facc15` no escuro). Texto do indicador em `--ap-text`. Teste de contraste do indicador (≥ 3:1 como gráfico) nas 12 combinações.

## Risks / Trade-offs

- [Texto sobre gradiente em algum tema] → teste das 12 combinações e conferência visual em dois claros e dois escuros.
- [Indicador sem fundo perde destaque] → o texto fica ao lado, e erro e provisionando mantêm cor própria.
- [Testes E2E de estado] → texto e `.q-badge` preservados; rodar as suítes.

## Migration Plan

Só interface; reverter é desfazer o commit.
