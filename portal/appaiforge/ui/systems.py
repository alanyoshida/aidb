"""Área de sistemas do portal: listagem com visibilidade por permissão.

A criação/gestão completa entra com o serviço de sistemas (task 3.1/3.4);
a listagem já honra a visibilidade da spec system-management. Cada card tem capa
(imagem ou gradiente na cor do tema com o nome) e as ações "Abrir app" e "Editar"
(change capa-e-acoes-no-card-de-sistema).
"""

from nicegui import ui
from sqlalchemy import select

from ..db import session_scope
from ..models import System, User
from ..rbac import can_create_systems, can_manage_system, visible_system_ids
from ..services.systems import list_cover_versions
from .status import render_status

_OPEN_APP_OFF_HINT = "Disponível quando o sistema estiver ativo"


def render_systems_area(user: User) -> None:
    with session_scope() as s:
        ids = visible_system_ids(user)
        systems = s.execute(select(System).where(System.id.in_(ids)).order_by(System.created_at)).scalars().all() if ids else []
        rows = [
            (sys.id, sys.slug, sys.name, sys.status.value, sys.status_message, can_manage_system(user, sys))
            for sys in systems
        ]
    covers = list_cover_versions([r[0] for r in rows])

    ui.label("Sistemas").classes("text-lg font-semibold mt-4")
    if can_create_systems(user):
        with ui.row():
            ui.button("Novo sistema", icon="add", on_click=lambda: ui.navigate.to("/systems/new"))

    if not rows:
        ui.label("Nenhum sistema acessível.").classes("text-gray-500")
        return

    # sem columns=3 (vira style inline de alta especificidade, que a media
    # query do tema não conseguiria vencer sem !important) — a largura das
    # colunas mora em CSS (theme.py), que já reduz pra 1-2 colunas em telas
    # estreitas. 3 colunas fixas espremiam cada card/link de navegação a
    # ~115px no mobile, forçando o nome a quebrar em 2-3 linhas (achado do
    # critique).
    with ui.grid().classes("w-full gap-4 af-systems-grid"):
        for system_id, slug, name, status, status_message, can_edit in rows:
            with ui.card().classes("af-sys-card gap-0").props("data-testid=system-card").on(
                "click", lambda sid=system_id: ui.navigate.to(f"/systems/{sid}")
            ):
                _render_cover(system_id, name, covers.get(system_id))
                with ui.column().classes("af-sys-body w-full"):
                    if system_id in covers:
                        ui.label(name).classes("font-semibold")
                    ui.label(f"/{slug}").classes("text-xs text-gray-500")
                    with ui.row().classes("items-center"):
                        render_status(status)
                    if status == "error" and status_message:
                        ui.label(status_message).classes("text-xs text-red-600")
                    _render_actions(system_id, slug, status == "active", can_edit)


def _render_cover(system_id: str, name: str, version: int | None) -> None:
    if version is None:
        with ui.element("div").classes("af-cover af-cover-default").props("data-testid=system-cover-default"):
            ui.label(name).classes("af-cover-name")
    else:
        with ui.element("div").classes("af-cover").props("data-testid=system-cover-image"):
            img = ui.element("img")
            img.props["src"] = f"/systems/{system_id}/cover?v={version}"
            img.props["alt"] = f"Capa de {name}"
            img.props["loading"] = "lazy"


def _render_actions(system_id: str, slug: str, active: bool, can_edit: bool) -> None:
    # click.stop: o clique no botão não deve abrir também a tela do sistema (clique do card)
    with ui.row().classes("items-center gap-2 w-full"):
        open_btn = ui.button("Abrir app", icon="open_in_new").props("dense unelevated data-testid=card-open-app")
        if active:
            open_btn.on("click.stop", lambda slug=slug: ui.navigate.to(f"/entry/{slug}", new_tab=True))
        else:
            # sem `disable` do Quasar: ele desliga os eventos de ponteiro e a dica nunca aparece
            open_btn.on("click.stop", lambda: None)
            open_btn.classes("af-btn-off").props("aria-disabled=true")
            with open_btn:
                ui.tooltip(_OPEN_APP_OFF_HINT)
        if can_edit:
            ui.button("Editar", icon="edit").props("dense outline data-testid=card-edit").on(
                "click.stop", lambda sid=system_id: ui.navigate.to(f"/systems/{sid}")
            )
