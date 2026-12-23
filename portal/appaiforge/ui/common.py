"""Helpers compartilhados das páginas (usuário corrente, cookie de sessão, header)."""

import functools
import inspect
from datetime import datetime
from typing import NamedTuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from nicegui import ui

from .. import auth
from ..auth_routes import login_url
from ..config import get_settings
from ..models import User
from ..rbac import NotPermitted, can_manage_catalog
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


def testid(element, value: str):
    """Põe `data-testid` no elemento sem passar pelo interpretador de `.props("...")`.

    Texto vindo de usuário, do agente ou do banco (e-mail, nome de grupo, de conexão, de comando)
    dentro de `.props(f"...")` podia abrir outro atributo: um espaço ou aspas encerram o valor
    (pentest A-23). Atribuindo direto, o texto inteiro é o valor."""
    element.props["data-testid"] = str(value)
    return element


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


def checked(handler):
    """Tratador de evento cuja permissão o serviço confere na hora: a recusa vira aviso na tela (ex.: a
    pessoa deixou de ser admin com a página aberta), em vez de um erro só no log."""
    if inspect.iscoroutinefunction(handler):
        @functools.wraps(handler)
        async def run(*args, **kwargs):
            try:
                return await handler(*args, **kwargs)
            except NotPermitted as exc:
                notify(str(exc), "negative")
    else:
        @functools.wraps(handler)
        def run(*args, **kwargs):
            try:
                return handler(*args, **kwargs)
            except NotPermitted as exc:
                notify(str(exc), "negative")
    return run


def short_time(iso: str | None) -> str:
    """Horário ISO (UTC) no fuso de exibição, como "dd/mm HH:MM"."""
    try:
        dt = datetime.fromisoformat(iso)
        return dt.astimezone(ZoneInfo(get_settings().display_timezone)).strftime("%d/%m %H:%M")
    except (TypeError, ValueError, ZoneInfoNotFoundError):
        return ""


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


class NavPage(NamedTuple):
    id: str
    label: str
    icon: str
    description: str


class NavGroup(NamedTuple):
    id: str
    label: str
    icon: str
    path: str
    pages: tuple[NavPage, ...]


# Grupos de páginas de administração (change permissoes-e-conversa-em-foco, D8): a engrenagem da barra
# superior e a barra lateral de /admin e /databases saem daqui, para nunca divergirem.
ADMIN_GROUP = NavGroup("admin", "Administração", "admin_panel_settings", "/admin", (
    NavPage("users", "Usuários", "people",
            "Contas do portal: tipo de usuário, acesso e capacidade de DB Manager."),
    NavPage("groups", "Grupos", "group",
            "Agrupe usuários e vincule grupos a sistemas para controlar quem enxerga cada um."),
    NavPage("keys", "Provedores de LLM", "vpn_key",
            "Chaves e modelos dos provedores de LLM usados pelos agentes dos sistemas."),
    NavPage("secrets", "Segredos externos", "vpn_lock",
            "Chaves de APIs externas que as apps usam pelo gateway de saída, sem que entrem no container."),
    NavPage("audit", "Auditoria de gestão", "history", "Registro das ações de escrita da gestão do portal."),
    NavPage("guidelines", "Guidelines", "description",
            "Regras de geração aplicadas a todos os agentes a partir das próximas execuções."),
    NavPage("brand", "Marca", "palette",
            "Nome e logo exibidos na barra superior e na tela de login; sem logo, aparece o nome."),
))
DATABASES_GROUP = NavGroup("databases", "Banco de dados", "storage", "/databases", (
    NavPage("catalog", "Catálogo", "storage",
            "Bancos que você pode autorizar para as apps. O dono de cada app liga ou desliga o que foi autorizado."),
    NavPage("degraded", "Conexões degradadas", "warning",
            "Conexões de banco com falha de conectividade detectada pelo reconciliador."),
))


def nav_groups(is_admin: bool, can_manage_catalog: bool) -> list[NavGroup]:
    """Grupos a que a pessoa tem acesso; vazio para quem não é admin nem DB Manager."""
    groups = [ADMIN_GROUP] if is_admin else []
    return groups + ([DATABASES_GROUP] if is_admin or can_manage_catalog else [])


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


# O QMenu põe o foco nele mesmo ao abrir, mas não anda entre as entradas com as setas.
_MENU_KEYS_JS = """(e) => {
    const step = {ArrowDown: 1, ArrowUp: -1}[e.key];
    if (!step && e.key !== 'Home' && e.key !== 'End') return;
    const items = [...e.currentTarget.querySelectorAll('.q-item')];
    if (!items.length) return;
    e.preventDefault();
    const at = items.indexOf(document.activeElement);
    const next = e.key === 'Home' ? 0 : e.key === 'End' ? items.length - 1
        : at < 0 ? (step > 0 ? 0 : items.length - 1) : (at + step + items.length) % items.length;
    items[next].focus();
}"""
REQUESTS_REFRESH_SECONDS = 60


def _render_gear(user: User, groups: list[NavGroup]) -> None:
    """Engrenagem com as páginas de administração e, para admins, os pedidos abertos dos donos de apps
    (change permissoes-e-conversa-em-foco, D7/D8)."""
    from ..services import admin_requests

    seen: dict = {"requests": None}

    with ui.button(icon="settings").props(
        'flat dense round aria-label="Administração" aria-haspopup=menu aria-expanded=false data-testid=nav-gear'
    ) as gear:
        counter = ui.badge("").props("floating rounded color=negative data-testid=nav-gear-count")
        counter.set_visibility(False)
        with ui.menu().classes("af-gear-menu") as menu:
            requests_box = ui.column().classes("w-full gap-0")
            for index, group in enumerate(groups):
                if index:
                    ui.separator()
                ui.label(group.label).classes("af-menu-title")
                for page in group.pages:
                    url = f"{group.path}?tab={page.id}"
                    with ui.menu_item(on_click=lambda url=url: ui.navigate.to(url)).props(
                        f"role=menuitem data-testid=nav-{group.id}-{page.id}"
                    ):
                        ui.icon(page.icon).classes("text-gray-500 mr-2")
                        ui.label(page.label)
    menu.on("keydown", js_handler=_MENU_KEYS_JS)
    menu.on_value_change(lambda e: gear.props(f"aria-expanded={'true' if e.value else 'false'}"))

    if not user.is_admin:
        return

    def refresh_requests() -> None:
        try:
            requests = admin_requests.list_open(user)
        except NotPermitted:  # deixou de ser admin com a página aberta
            requests = []
        if requests == seen["requests"]:
            return
        seen["requests"] = requests
        total = len(requests)
        counter.set_text(str(total))
        counter.set_visibility(total > 0)
        label = f"Administração, {total} pedido{'s' if total > 1 else ''} em aberto" if total else "Administração"
        gear.props(f'aria-label="{label}"')
        requests_box.clear()
        if not requests:
            return
        with requests_box:
            ui.label("Pedidos").classes("af-menu-title")
            for item in requests:
                with ui.row().classes("w-full items-center no-wrap gap-0").props(
                    f"data-testid=admin-request:{item['id']}"
                ):
                    with ui.menu_item(
                        on_click=lambda sid=item["system_id"]: ui.navigate.to(f"/systems/{sid}?tab=repo")
                    ).props("role=menuitem data-testid=admin-request-open").classes("grow min-w-0"):
                        with ui.column().classes("gap-0 min-w-0"):
                            ui.label(f"{item['system_name']}: {item['reason_label']}").classes("text-sm")
                            ui.label(f"{item['author_email']} · {short_time(item['created_at'])}").classes(
                                "text-xs text-gray-600"
                            )
                    ui.button(icon="close", on_click=lambda rid=item["id"]: dismiss(rid)).props(
                        'flat dense round data-testid=admin-request-dismiss'
                    ).props["aria-label"] = f"Dispensar o pedido de {item['system_name']}"
            ui.separator()

    @checked
    def dismiss(request_id: str) -> None:
        admin_requests.dismiss(request_id, user)
        refresh_requests()

    refresh_requests()
    ui.timer(REQUESTS_REFRESH_SECONDS, refresh_requests)


LOGOUT_JS = (
    "const f = document.createElement('form'); f.method = 'POST'; f.action = '/auth/logout'; "
    "document.body.appendChild(f); f.submit();"
)


def render_header(user: User, on_menu=None) -> None:
    """Header comum a todas as páginas autenticadas (navegação + menu do usuário).

    `on_menu`: quando dado, mostra o hambúrguer que recolhe/expande a barra lateral da página
    (Administração e Banco de dados)."""
    def do_logout() -> None:
        # rota HTTP: o cookie é HttpOnly e o logout oidc segue para o IdP. Formulário POST: a
        # rota não aceita GET, e o navegador segue o redirecionamento da resposta.
        ui.run_javascript(LOGOUT_JS)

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
            groups = nav_groups(bool(user.is_admin), can_manage_catalog(user))
            if groups:
                _render_gear(user, groups)
            render_theme_menu(user)
            with ui.dropdown_button(icon="account_circle").props(
                "flat dense round data-testid=user-menu"
            ):
                with ui.column().classes("p-3 gap-1 min-w-48"):
                    ui.label(user.email).classes("text-sm font-semibold")
                    ui.label(f"({user.type.value})").classes("text-xs text-gray-500")
                    ui.separator()
                    ui.menu_item("Sair", on_click=do_logout).props("data-testid=logout")
