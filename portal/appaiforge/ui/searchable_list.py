"""Lista de itens com busca e rolagem de altura fixa (change lista-de-modelos-do-provedor, D1-D3).

Usada para os modelos de cada provedor de LLM: dezenas ou centenas de ids que antes viravam um
parágrafo único separado por vírgulas. Todo item é escapado (`html.escape`) e a lista inteira vira um
único `ui.html` dentro de um contêiner rolável criado uma vez; título e busca ficam fora da rolagem."""

import html

from nicegui import ui


def matches(item: str, query: str) -> bool:
    """Todos os termos digitados (separados por espaço) aparecem no item, sem diferenciar maiúsculas."""
    terms = (query or "").lower().split()
    haystack = item.lower()
    return all(term in haystack for term in terms)


def filter_items(items: list[str], query: str) -> list[str]:
    return [item for item in items if matches(item, query)]


def items_html(items: list[str]) -> str:
    return "".join(f'<div class="af-list-row">{html.escape(item)}</div>' for item in items)


def render_searchable_list(
    items: list[str],
    *,
    title: str,
    testid: str,
    empty_text: str = "Nenhum item.",
) -> None:
    """Título com o total, busca com contador "N de M" e lista rolável (altura limitada em CSS)."""
    state = {"query": ""}
    with ui.row().classes("w-full items-center gap-3"):
        ui.label(f"{title} ({len(items)})").classes("text-sm font-semibold")
        if items:
            search = ui.input(placeholder=f"Buscar em {title.lower()}").props(
                f'dense outlined clearable debounce=200 aria-label="Buscar em {html.escape(title.lower(), quote=True)}" '
                f"data-testid={testid}-search"
            ).classes("w-64")
            with search.add_slot("prepend"):
                ui.icon("search")
            count = ui.label(f"{len(items)} de {len(items)}").classes("text-xs text-gray-500").props(
                f"data-testid={testid}-count"
            )
    box = ui.element("div").classes("af-list").props(
        f'tabindex=0 role=region aria-label="{html.escape(title, quote=True)}" data-testid={testid}'
    )
    with box:
        view = ui.html(items_html(items) if items else f'<div class="af-list-empty">{html.escape(empty_text)}</div>',
                       sanitize=False)
    if not items:
        return

    def on_search(e) -> None:
        state["query"] = e.value or ""
        shown = filter_items(items, state["query"])
        if shown:
            view.set_content(items_html(shown))
        else:
            view.set_content(f'<div class="af-list-empty">Nada encontrado para “{html.escape(state["query"].strip())}”.</div>')
        count.set_text(f"{len(shown)} de {len(items)}")

    search.on_value_change(on_search)
