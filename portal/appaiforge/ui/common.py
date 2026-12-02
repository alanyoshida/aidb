"""Helpers compartilhados das páginas (usuário corrente, cookie de sessão, header)."""

from nicegui import ui

from .. import auth
from ..auth_routes import login_url
from ..models import User
from ..services.branding import get_branding
from . import theme


def get_current_user() -> auth.Principal | None:
    """Identidade da sessão corrente (cookie), ou None. Devolve um `auth.Principal`,
    que expõe os mesmos atributos de `User` usados pelas páginas (change add-oidc-sso)."""
    token = ui.context.client.request.cookies.get(auth.COOKIE_NAME)
    return auth.resolve_principal(token)


def current_token() -> str | None:
    return ui.context.client.request.cookies.get(auth.COOKIE_NAME)


def redirect_to_login() -> None:
    """Leva ao login lembrando a página pedida, para voltar a ela depois de entrar."""
    url = ui.context.client.request.url
    target = url.path + (f"?{url.query}" if url.query else "")
    ui.navigate.to(login_url(target))


def require_user() -> auth.Principal:
    user = get_current_user()
    if user is None:
        redirect_to_login()
        raise RuntimeError("redirect para /login")
    return user


_NOTIFY_ICON = {
    "info": "info",
    "positive": "check_circle",
    "negative": "error",
    "warning": "warning",
}


def notify(message: str, kind: str = "info") -> None:
    """Notificação nas cores do tema.

    Evita o `type` do Quasar de propósito: ele aplica uma classe `bg-*` cujo
    fundo vence o nosso CSS, deixando texto claro sobre ciano (1.6:1) ou verde
    (2.1:1). Sem essa classe, a folha do portal pinta a superfície normalmente.
    """
    ui.notify(
        message,
        icon=_NOTIFY_ICON.get(kind, "info"),
        classes=f"ap-notify ap-notify--{kind}",
    )


def render_theme_menu(user: User) -> None:
    """Seletor de tema (modo + cor) da topbar; grava a escolha em User.theme."""
    from ..db import session_scope

    state = dict(zip(("mode", "accent"), theme.parse_key(user.theme)))

    def persist_and_apply() -> None:
        key = f"{state['mode']}-{state['accent']}"
        with session_scope() as s:
            row = s.get(User, user.id)
            if row is not None:
                row.theme = key
        # Recarrega: o head já sai com os tokens do usuário, então tudo (inclusive
        # os avatares SVG do chat) fica consistente sem flash.
        ui.navigate.reload()

    def pick_mode(mode: str) -> None:
        state["mode"] = mode
        persist_and_apply()

    def pick_accent(accent: str) -> None:
        state["accent"] = accent
        persist_and_apply()

    @ui.refreshable
    def panel() -> None:
        with ui.column().classes("p-3 gap-2 min-w-56"):
            ui.label("Modo").classes("text-xs font-semibold")
            with ui.row().classes("gap-1"):
                for mode in theme.MODES:
                    on = state["mode"] == mode
                    (ui.button(theme.MODE_LABELS[mode], icon=theme.MODE_ICONS[mode],
                               on_click=lambda m=mode: pick_mode(m))
                     .props(f"dense no-caps {'unelevated color=primary' if on else 'flat'}")
                     .classes("text-xs"))
            ui.separator()
            ui.label("Cor de destaque").classes("text-xs font-semibold")
            with ui.row().classes("gap-2 items-center"):
                for accent_id, accent in theme.ACCENTS.items():
                    on = state["accent"] == accent_id
                    (ui.button(on_click=lambda a=accent_id: pick_accent(a))
                     .props("flat dense round")
                     .classes("ap-swatch" + (" ap-swatch--on" if on else ""))
                     .style(f"background:{accent['base']}")
                     .tooltip(accent["name"]))

    with ui.dropdown_button(icon="palette").props(
        "flat dense round data-testid=theme-menu"
    ):
        panel()


def render_theme_css(theme_key: str) -> None:
    """Injeta a paleta do tema (cores do Quasar + CSS do head) sem o header em si.

    Usado por toda página autenticada via render_header, e também pelo login
    (achado do critique: login_page nunca chamava nada disto, então o botão
    "Entrar" renderizava no azul padrão do Quasar em vez do accent do
    portal — a primeira impressão do produto saía fora da marca). O login
    não tem usuário ainda, então recebe o tema default, não um escolhido.
    """
    tokens = theme.tokens(*theme.parse_key(theme_key))
    # O NiceGUI injeta a paleta do Quasar depois do nosso head, e preenche com os
    # defaults dele toda cor que não for passada — por isso todas vão aqui, senão
    # positive/negative/warning voltam ao padrão e ignoram o tema.
    # `neutral`/`neutraltext` são cores próprias, usadas nos badges de estado ausente.
    ui.colors(
        primary=tokens["--ap-accent"],
        dark=tokens["--ap-bg"],
        positive=tokens["--ap-success"],
        negative=tokens["--ap-danger"],
        warning=tokens["--ap-warning"],
        info=tokens["--ap-accent"],
        neutral=tokens["--ap-surface-2"],
        neutraltext=tokens["--ap-muted"],
    )
    ui.add_head_html(theme.head_html(theme_key))


# Páginas da Administração (change menu-de-administracao-no-topo, D2): (id, rótulo, ícone). Usada pelo
# menu da barra superior e pelas seções da barra lateral de `ui/admin.py`, para nunca divergirem.
ADMIN_PAGES: list[tuple[str, str, str]] = [
    ("users", "Usuários", "people"),
    ("groups", "Grupos", "group"),
    ("keys", "Provedores de LLM", "vpn_key"),
    ("secrets", "Segredos externos", "vpn_lock"),
    ("audit", "Auditoria de gestão", "history"),
    ("guidelines", "Guidelines", "description"),
    ("brand", "Marca", "palette"),
]


def header_nav_entries(is_admin: bool, can_manage_catalog: bool) -> dict:
    """O que a barra superior oferece por permissão (change menu-de-administracao-no-topo, D3):
    admin -> menu de Administração (as páginas e Bancos de dados); DB Manager que não é admin ->
    só o botão Bancos de dados; os demais -> nada."""
    return {
        "admin_menu": is_admin,
        "databases_button": can_manage_catalog and not is_admin,
    }


def render_brand(*, height: str, text_classes: str, link: bool) -> None:
    """Marca do portal (change logo-e-nome-do-portal, D6): o logo, se houver, no lugar do texto;
    sem logo, o nome da marca (padrão "AIDB") com as classes de sempre. `link` leva à lista de sistemas."""
    branding = get_branding()
    if branding.logo_version is not None:
        brand = ui.element("img").style(f"height: {height}; max-width: 16rem; object-fit: contain")
        brand.props["src"] = f"/branding/logo?v={branding.logo_version}"
        brand.props["alt"] = branding.name
        brand.props["data-testid"] = "brand-logo"
    else:
        brand = ui.label(branding.name).classes(text_classes).props("data-testid=brand-name")
    if link:
        brand.classes("cursor-pointer").on("click", lambda: ui.navigate.to("/"))


def render_header(user: User, on_menu=None) -> None:
    """Header comum a todas as páginas autenticadas (navegação + menu do usuário).

    `on_menu`: quando dado, mostra o hambúrguer que recolhe/expande a barra lateral da página
    (change sidebar-lateral-do-sistema, D3); as demais páginas não o passam e ficam iguais."""
    def do_logout() -> None:
        # rota HTTP: o cookie é HttpOnly e o logout oidc segue para o IdP
        ui.navigate.to("/auth/logout")

    render_theme_css(user.theme)

    if getattr(user, "break_glass", False):
        with ui.element("div").classes("w-full text-center text-sm font-semibold py-1").style(
            "background: var(--ap-danger, #b91c1c); color: #fff"
        ).props("data-testid=breakglass-banner"):
            ui.label("Sessão de emergência (break-glass) — toda ação fica registrada na auditoria.")

    with ui.header().classes("items-center justify-between"):
        with ui.row().classes("items-center gap-2 no-wrap"):
            if on_menu is not None:
                ui.button(icon="menu", on_click=on_menu).props(
                    'flat dense round aria-label="Alternar menu lateral" data-testid=sidebar-toggle'
                )
            render_brand(height="32px", text_classes="text-xl font-bold ap-brand", link=True)
        with ui.row().classes("items-center gap-2"):
            from ..rbac import can_manage_catalog

            nav = header_nav_entries(bool(user.is_admin), can_manage_catalog(user))
            if nav["databases_button"]:
                ui.button("Bancos de dados", on_click=lambda: ui.navigate.to("/databases")).props(
                    "flat dense data-testid=nav-databases"
                )
            if nav["admin_menu"]:
                # botão dividido: o rótulo leva à Administração (como antes) e a seta abre o menu
                # com cada página — `toggle-aria-label` sem a palavra "Administração" para não
                # duplicar o nome do botão principal
                with ui.dropdown_button("Administração", split=True, auto_close=True,
                                        on_click=lambda: ui.navigate.to("/admin")).props(
                    'flat dense toggle-aria-label="Abrir menu de páginas" data-testid=nav-admin'
                ).classes("af-nav-split"):
                    for page_id, label, icon in ADMIN_PAGES:
                        with ui.menu_item(on_click=lambda pid=page_id: ui.navigate.to(f"/admin?tab={pid}")).props(
                            f"data-testid=nav-admin-{page_id}"
                        ):
                            ui.icon(icon).classes("text-gray-500 mr-2")
                            ui.label(label)
                    ui.separator()
                    with ui.menu_item(on_click=lambda: ui.navigate.to("/databases")).props("data-testid=nav-databases"):
                        ui.icon("storage").classes("text-gray-500 mr-2")
                        ui.label("Bancos de dados")
            render_theme_menu(user)
            with ui.dropdown_button(icon="account_circle").props(
                "flat dense round data-testid=user-menu"
            ):
                with ui.column().classes("p-3 gap-1 min-w-48"):
                    ui.label(user.email).classes("text-sm font-semibold")
                    ui.label(f"({user.type.value})").classes("text-xs text-gray-500")
                    ui.separator()
                    ui.menu_item("Sair", on_click=do_logout).props("data-testid=logout")
