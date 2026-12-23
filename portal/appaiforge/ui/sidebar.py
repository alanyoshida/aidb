"""Barra lateral retrátil das páginas de Administração e de Banco de dados, com os dois grupos em
acordeão (changes menu-de-administracao-no-topo e permissoes-e-conversa-em-foco, D8).

Em tela larga o hambúrguer (`render_header(on_menu=...)`) alterna o modo mini (só ícones, com dica);
abaixo de 1024 px o drawer abre sobre o conteúdo e começa fechado. O modo mini fica no localStorage e
a página aberta em `?tab=`, para sobreviver ao reload que a troca de tema força."""

import asyncio
import json
from collections.abc import Callable

from nicegui import ui

from ..rbac import can_manage_catalog
from .common import NavGroup, nav_groups, render_header

SIDEBAR_BREAKPOINT = 1024
# "tela estreita" como o Quasar decide: a classe `q-drawer--mobile` (largura do layout, sem a barra de
# rolagem) ou a largura do documento abaixo do breakpoint. Só a largura enganava perto do breakpoint:
# no primeiro instante a página ainda não tem barra de rolagem e mede 1024, depois 1009.
VIEWPORT_WIDTH_JS = (
    "(document.querySelector('aside.q-drawer--mobile') !== null) ? 0 : document.documentElement.clientWidth"
)
SIDEBAR_PREF_KEY = "af-sidebar-mini"


async def client_js(code: str):
    """`ui.run_javascript` que devolve None quando o navegador não responde (a pessoa saiu da página
    antes do temporizador rodar) em vez de estourar TimeoutError no log do portal."""
    try:
        return await ui.run_javascript(code, timeout=3.0)
    except TimeoutError:
        return None


def resolve_section(requested: str | None, ids: list[str]) -> str:
    """Seção pedida em `?tab=`; id desconhecido (ou de seção que o usuário não tem) cai na inicial."""
    return requested if requested in ids else ids[0]


def render_section_header(label: str, icon: str, description: str | None) -> None:
    """Cabeçalho de página (change menu-de-administracao-no-topo, D6): ícone, título e subtítulo."""
    with ui.row().classes("af-page-header items-center no-wrap"):
        ui.icon(icon).classes("af-page-header-icon")
        with ui.column().classes("gap-0"):
            ui.label(label).classes("af-page-title").props('role=heading aria-level=2')
            if description:
                ui.label(description).classes("af-page-subtitle")


def render_admin_pages(user, group: NavGroup, builders: dict[str, Callable[[], None]]) -> None:
    """Página de um grupo de administração: barra superior, barra lateral com todos os grupos da pessoa
    e a página pedida em `?tab=`. As páginas do outro grupo ficam em outra rota e navegam até ela."""
    initial = resolve_section(ui.context.client.request.query_params.get("tab"), [p.id for p in group.pages])
    menu: dict = {}

    async def toggle_menu() -> None:
        await menu["toggle"]()

    render_header(user, on_menu=toggle_menu)
    with ui.column().classes("af-page w-full"):
        ui.label(group.label).classes("text-2xl font-bold")
        with ui.tab_panels(value=initial, animated=False).classes("w-full af-section") as panels:
            for page in group.pages:
                with ui.tab_panel(page.id):
                    render_section_header(page.label, page.icon, page.description)
                    builders[page.id]()
    _render_sidebar(
        nav_groups(bool(user.is_admin), can_manage_catalog(user)), group, initial, menu, on_page=panels.set_value,
    )


def _render_sidebar(groups: list[NavGroup], current: NavGroup, initial: str, menu: dict, on_page) -> None:
    """Drawer com os grupos em acordeão. No modo mini o CSS esconde os títulos e mostra as páginas de
    todos os grupos, abertos ou não (theme.py, `.af-nav-*`)."""
    state = {"mini": False, "open": current.id, "page": initial}
    tooltips: list = []
    titles: dict = {}
    bodies: dict = {}
    items: dict = {}

    # value=False + show-if-above: aberto em tela larga, fechado (overlay) em tela estreita
    drawer = ui.left_drawer(value=False, bordered=True).props(
        f'show-if-above width=232 mini-width=64 breakpoint={SIDEBAR_BREAKPOINT} role=navigation '
        'aria-label="Páginas de administração"'
    ).classes("af-sidebar")
    with drawer:
        for index, group in enumerate(groups):
            if index:
                ui.separator().classes("af-nav-divider")
            body_id = f"af-nav-{group.id}"
            title = ui.element("button").classes("af-nav-group").props(
                f"type=button aria-controls={body_id} data-testid=side-{group.id}"
            )
            with title:
                ui.icon(group.icon).classes("af-nav-icon")
                ui.label(group.label).classes("grow text-left")
                ui.icon("expand_more").classes("af-nav-chevron")
            title.on("click", lambda gid=group.id: toggle_group(gid))
            titles[group.id] = title
            with ui.element("div").classes("af-nav-pages").props(f"id={body_id}") as body:
                for page in group.pages:
                    item = ui.element("button").classes("af-nav-item").props(
                        f'type=button aria-label="{page.label}" data-testid=side-{group.id}-{page.id}'
                    )
                    with item:
                        ui.icon(page.icon).classes("af-nav-icon")
                        ui.label(page.label).classes("af-nav-label")
                        # a dica só vale no modo mini (com o nome visível ela seria ruído); o QTooltip só
                        # abre com o mouse, então o foco do teclado a abre por aqui
                        tip = ui.tooltip(page.label).props('anchor="center right" self="center left" disable')
                    item.on("focus", js_handler=f"() => getElement({tip.id}).show()")
                    item.on("blur", js_handler=f"() => getElement({tip.id}).hide()")
                    item.on("click", lambda g=group, pid=page.id: open_page(g, pid))
                    tooltips.append(tip)
                    items[(group.id, page.id)] = item
            bodies[group.id] = body

    def paint() -> None:
        for gid, body in bodies.items():
            is_open = state["open"] == gid
            titles[gid].props(f"aria-expanded={'true' if is_open else 'false'}")
            body.classes(remove="af-nav-closed") if is_open else body.classes(add="af-nav-closed")
        for (gid, pid), item in items.items():
            if gid == current.id and pid == state["page"]:
                item.classes(add="af-nav-item--on").props("aria-current=page")
            else:
                item.classes(remove="af-nav-item--on").props(remove="aria-current")

    def toggle_group(gid: str) -> None:
        state["open"] = None if state["open"] == gid else gid
        paint()

    async def open_page(group: NavGroup, page_id: str) -> None:
        if group.id != current.id:
            ui.navigate.to(f"{group.path}?tab={page_id}")
            return
        state["page"] = page_id
        paint()
        on_page(page_id)
        ui.run_javascript(
            "const u = new URL(location.href);"
            f"u.searchParams.set('tab', {json.dumps(page_id)});"
            "history.replaceState(null, '', u);"
        )
        width = await client_js(VIEWPORT_WIDTH_JS)
        if width is not None and width < SIDEBAR_BREAKPOINT:
            drawer.hide()

    paint()

    def set_mini(mini: bool, persist: bool = True) -> None:
        state["mini"] = mini
        drawer.props(add="mini") if mini else drawer.props(remove="mini")
        for tip in tooltips:
            tip.props(remove="disable") if mini else tip.props(add="disable")
        if persist:
            ui.run_javascript(f"localStorage.setItem('{SIDEBAR_PREF_KEY}', '{1 if mini else 0}')")

    async def toggle() -> None:
        width = await client_js(VIEWPORT_WIDTH_JS)
        if width is None:
            return
        if width < SIDEBAR_BREAKPOINT:
            drawer.toggle()
        else:
            set_mini(not state["mini"])

    async def settle(restore: bool) -> None:
        """Em tela estreita a barra tem de começar fechada; em tela larga, restaura o modo mini salvo.

        O Quasar pode abrir o overlay no primeiro layout (largura ainda não medida), e o servidor pode
        achar que ele já está fechado (value=False não é reenviado): fecha pelo cliente. Roda duas vezes
        porque a largura estabiliza depois do primeiro instante."""
        width = await client_js(VIEWPORT_WIDTH_JS)
        if width is None:
            return
        if width < SIDEBAR_BREAKPOINT:
            # value=False não é reenviado se o servidor já o tem como fechado, e o Quasar abre o overlay por
            # conta própria: forçar a mudança de valor (abrir e fechar) é o que o faz fechar de fato
            drawer.show()
            await asyncio.sleep(0.1)
            drawer.hide()
            return
        if restore and (await client_js(f"localStorage.getItem('{SIDEBAR_PREF_KEY}')")) == "1":
            set_mini(True, persist=False)

    async def restore_preference() -> None:
        await settle(restore=True)

    async def settle_again() -> None:
        await settle(restore=False)

    menu["toggle"] = toggle
    ui.timer(0.2, restore_preference, once=True)
    ui.timer(1.2, settle_again, once=True)
