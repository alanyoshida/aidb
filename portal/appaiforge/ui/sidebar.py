"""Barra lateral retrátil com seções, compartilhada pela tela do sistema e pela Administração
(changes sidebar-lateral-do-sistema e menu-de-administracao-no-topo, D4/D5).

Em tela larga o hambúrguer (`menu["toggle"]`, ligado por `render_header(on_menu=...)`) alterna o modo
mini (só ícones, com dica); abaixo de 1024 px o drawer abre sobre o conteúdo e começa fechado. O modo
mini fica no localStorage, numa chave única — vale nas duas telas — e a seção ativa em `?tab=`, para
sobreviver ao reload que a troca de tema força.

Uma seção é `(id, rótulo, ícone, data-testid ou None, construtor do conteúdo)`."""

import asyncio
import json

from nicegui import ui

SIDEBAR_BREAKPOINT = 1024
# "tela estreita" como o Quasar decide: a classe `q-drawer--mobile` (largura do layout, sem a barra de
# rolagem) ou a largura do documento abaixo do breakpoint. Só a largura enganava perto do breakpoint:
# no primeiro instante a página ainda não tem barra de rolagem e mede 1024, depois 1009.
VIEWPORT_WIDTH_JS = (
    f"(document.querySelector('aside.q-drawer--mobile') !== null) ? 0 : document.documentElement.clientWidth"
)
SIDEBAR_PREF_KEY = "af-sidebar-mini"


async def _client_js(code: str):
    """`ui.run_javascript` que devolve None quando o navegador não responde (a pessoa saiu da página
    antes do temporizador rodar) em vez de estourar TimeoutError no log do portal."""
    try:
        return await ui.run_javascript(code, timeout=3.0)
    except TimeoutError:
        return None


def resolve_section(requested: str | None, ids: list[str]) -> str:
    """Seção pedida em `?tab=`; id desconhecido (ou de seção que o usuário não tem) cai na inicial."""
    return requested if requested in ids else ids[0]


def render_sidebar(sections: list[tuple], menu: dict, *, aria_label: str):
    """Cria o drawer no topo da página. Devolve (tabs, seção inicial)."""
    initial = resolve_section(ui.context.client.request.query_params.get("tab"), [s[0] for s in sections])
    state = {"mini": False}
    tooltips: list = []

    # value=False + show-if-above: aberto em tela larga, fechado (overlay) em tela estreita
    drawer = ui.left_drawer(value=False, bordered=True).props(
        f'show-if-above width=232 mini-width=64 breakpoint={SIDEBAR_BREAKPOINT} role=navigation '
        f'aria-label="{aria_label}"'
    ).classes("af-sidebar")
    with drawer:
        with ui.tabs(value=initial).props("vertical inline-label align=left").classes("af-sidebar-tabs w-full") as tabs:
            for sid, label, icon, testid, _ in sections:
                tab = ui.tab(sid, label=label, icon=icon).props(f'aria-label="{label}"')
                if testid:
                    tab.props(f"data-testid={testid}")
                with tab:
                    # a dica só vale no modo mini (com o nome visível ela seria ruído)
                    tooltips.append(ui.tooltip(label).props('anchor="center right" self="center left" disable'))

    def set_mini(mini: bool, persist: bool = True) -> None:
        state["mini"] = mini
        drawer.props(add="mini") if mini else drawer.props(remove="mini")
        for tip in tooltips:
            tip.props(remove="disable") if mini else tip.props(add="disable")
        if persist:
            ui.run_javascript(f"localStorage.setItem('{SIDEBAR_PREF_KEY}', '{1 if mini else 0}')")

    async def toggle() -> None:
        width = await _client_js(VIEWPORT_WIDTH_JS)
        if width is None:
            return
        if width < SIDEBAR_BREAKPOINT:
            drawer.toggle()
        else:
            set_mini(not state["mini"])

    async def on_section_change(e) -> None:
        ui.run_javascript(
            "const u = new URL(location.href);"
            f"u.searchParams.set('tab', {json.dumps(e.value)});"
            "history.replaceState(null, '', u);"
        )
        width = await _client_js(VIEWPORT_WIDTH_JS)
        if width is not None and width < SIDEBAR_BREAKPOINT:
            drawer.hide()

    async def settle(restore: bool) -> None:
        """Em tela estreita a barra tem de começar fechada; em tela larga, restaura o modo mini salvo.

        O Quasar pode abrir o overlay no primeiro layout (largura ainda não medida), e o servidor pode
        achar que ele já está fechado (value=False não é reenviado): fecha pelo cliente. Roda duas vezes
        porque a largura estabiliza depois do primeiro instante."""
        width = await _client_js(VIEWPORT_WIDTH_JS)
        if width is None:
            return
        if width < SIDEBAR_BREAKPOINT:
            # value=False não é reenviado se o servidor já o tem como fechado, e o Quasar abre o overlay por
            # conta própria: forçar a mudança de valor (abrir e fechar) é o que o faz fechar de fato
            drawer.show()
            await asyncio.sleep(0.1)
            drawer.hide()
            return
        if restore and (await _client_js(f"localStorage.getItem('{SIDEBAR_PREF_KEY}')")) == "1":
            set_mini(True, persist=False)

    async def restore_preference() -> None:
        await settle(restore=True)

    async def settle_again() -> None:
        await settle(restore=False)

    tabs.on_value_change(on_section_change)
    menu["toggle"] = toggle
    ui.timer(0.2, restore_preference, once=True)
    ui.timer(1.2, settle_again, once=True)
    return tabs, initial


def render_section_header(label: str, icon: str, description: str | None) -> None:
    """Cabeçalho de página (change menu-de-administracao-no-topo, D6): ícone, título e subtítulo."""
    with ui.row().classes("af-page-header items-center no-wrap"):
        ui.icon(icon).classes("af-page-header-icon")
        with ui.column().classes("gap-0"):
            ui.label(label).classes("af-page-title").props('role=heading aria-level=2')
            if description:
                ui.label(description).classes("af-page-subtitle")


def render_panels(tabs, sections: list[tuple], initial: str, descriptions: dict[str, str] | None = None) -> None:
    """Um painel por seção, cada um começando pelo cabeçalho (título = rótulo da barra lateral)."""
    with ui.tab_panels(tabs, value=initial, animated=False).classes("w-full af-section"):
        for sid, label, icon, _testid, build in sections:
            with ui.tab_panel(sid):
                render_section_header(label, icon, (descriptions or {}).get(sid))
                build()
