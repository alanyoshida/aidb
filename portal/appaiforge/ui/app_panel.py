"""Painel "Sua app" da tela do sistema (change permissoes-e-conversa-em-foco, D3): bancos e APIs
externas, publicação e versões, na linguagem de quem não é técnico. Só para quem gerencia a app."""

from __future__ import annotations

import inspect
from collections.abc import Callable

from nicegui import run as _run
from nicegui import ui

from .. import checkpoints, git_sync
from ..publication import (
    APPROVED, BLOCKED, CLOSED, NEW, REQUESTED, UNAVAILABLE, WAITING, publication,
)
from ..rbac import NotPermitted, can_configure_system
from ..git_backend import GitError
from ..services import admin_requests, connections, git_remote
from ..services import external_secrets as es
from .common import checked, notify, short_time
from .databases import MODE_LABELS, ConfirmDialog, ddl_badge, kind_label, status_badge
from .sidebar import client_js

PANEL_REFRESH_SECONDS = 3
CONNECTIONS_REFRESH_SECONDS = 30
APPROVAL_REFRESH_SECONDS = 60
VERSIONS_SHOWN = 8

_CONN_NOTICE = {
    "revoked": "não está mais autorizado para esta app",
    "mode_lowered": "teve o acesso reduzido",
    "ceiling_lowered": "teve o acesso reduzido",
    "connection_deleted": "foi excluído do portal",
    "migration_conflict": "ficou desligado numa atualização do portal",
}
_API_NOTICE = {
    "revoked": "não está mais autorizada para esta app",
    "limit_lowered": "teve o limite de chamadas reduzido",
    "deleted": "foi excluída do portal",
}
_SWITCH_ERRORS = (
    connections.AliasTaken, connections.NotFound, es.AliasTaken, es.SecretNotFound, es.NotIsolated,
    es.GatewayUnsupported, NotPermitted, PermissionError,
)


def _card(title: str, icon: str, testid: str):
    card = ui.card().classes("w-full gap-2").props(f"data-testid={testid}")
    with card, ui.row().classes("items-center gap-2 no-wrap"):
        ui.icon(icon).classes("text-gray-500 text-lg")
        ui.label(title).classes("font-semibold").props("role=heading aria-level=2")
    return card


# --- bancos de dados e APIs externas ----------------------------------------------------------------

def _connection_rows(system, user) -> list[dict]:
    return [
        {**c, "what": "banco", "title": c["name"], "hint": f"Na app: {c['alias']} · {MODE_LABELS[c['mode']]}",
         "testid": f"conn-card:{c['name']}",
         "on": lambda gid=c["grant_id"]: connections.activate(system, gid, actor=user),
         "off": lambda gid=c["grant_id"]: connections.deactivate(system, gid, actor=user)}
        for c in connections.list_system_connections(system.id)
    ]


def _api_rows(system, user) -> list[dict]:
    return [
        {**a, "what": "API", "title": a["name"], "testid": f"external-api-card:{a['name']}",
         "hint": f"Na app: {a['env']} · {a['base_url']} · até {a['max_rpm']} chamadas/min",
         "on": lambda gid=a["grant_id"]: es.activate(system, gid, actor=user),
         "off": lambda gid=a["grant_id"]: es.deactivate(system, gid, actor=user)}
        for a in es.list_system_secrets(system.id)
    ]


def _notices(system, user) -> list[dict]:
    conn = [
        {**n, "testid": f"conn-notice:{n['kind']}", "dismiss_testid": "conn-notice-dismiss",
         "text": f"{n['alias'] or n['connection_name']} {_CONN_NOTICE.get(n['kind'], 'mudou')}",
         "dismiss": lambda nid=n["id"]: connections.dismiss_notice(system, nid, actor=user)}
        for n in connections.list_notices(system.id)
    ]
    apis = [
        {**n, "testid": "external-api-notice", "dismiss_testid": "external-api-notice-dismiss",
         "text": f"{n['secret_name']} {_API_NOTICE.get(n['kind'], 'mudou')}",
         "dismiss": lambda nid=n["id"]: es.dismiss_notice(system, nid, actor=user)}
        for n in es.list_notices(system.id)
    ]
    return conn + apis


def _plain(rows: list[dict]) -> list[dict]:
    """Sem as funções, que são novas a cada leitura: serve para saber se algo mudou."""
    return [{k: v for k, v in row.items() if not callable(v)} for row in rows]


def render_databases_card(system, user) -> None:
    confirm = ConfirmDialog()
    seen: dict = {"data": None}

    with _card("Bancos de dados", "storage", "app-databases"):
        notices_box = ui.column().classes("w-full gap-2")
        rows_box = ui.column().classes("w-full gap-0")

    def switch_changed(row: dict, switch, value: bool) -> None:
        if value == row["active"]:
            return
        # ConfirmDialog devolve a chave ao lugar quando a pessoa desiste
        effect = ("passam a usar" if value else "deixam de usar")
        article = "este banco" if row["what"] == "banco" else "esta API"

        def apply() -> None:
            try:
                (row["on"] if value else row["off"])()
            except _SWITCH_ERRORS as exc:
                notify(str(exc), "negative")
                refresh(force=True)
                return
            notify(f"{row['title']}: {'ligado' if value else 'desligado'}. A app está reiniciando."
                   if row["what"] == "banco" else
                   f"{row['title']}: {'ligada' if value else 'desligada'}. A app está reiniciando.", "positive")
            refresh(force=True)

        confirm.ask(
            f"{'Ligar' if value else 'Desligar'} {row['title']}",
            f"A app e o agente {effect} {article} e reiniciam agora. Quem estiver usando a app perde a conexão "
            "por alguns segundos.",
            "Ligar" if value else "Desligar", apply, negative=False,
            on_cancel=lambda: switch.set_value(row["active"]),
        )

    def render_row(row: dict) -> None:
        item = ui.row().classes("af-app-row w-full items-start no-wrap gap-2")
        item.props["data-testid"] = row["testid"]  # o nome do catálogo pode ter espaço
        with item:
            with ui.column().classes("gap-0 grow min-w-0"):
                ui.label(row["title"]).classes("text-sm font-medium")
                if row["description"]:
                    ui.label(row["description"]).classes("text-xs text-gray-600")
                ui.label(row["hint"]).classes("text-xs text-gray-600").props("data-testid=app-row-hint")
                if row["what"] == "banco":
                    with ui.row().classes("items-center gap-2"):
                        kind_label(row["kind"])
                        status_badge(row["status"])
                    ddl_badge(row["schema_admin_since"])
            switch = ui.switch(value=row["active"]).props("dense data-testid=app-row-switch")
            switch.props["aria-label"] = f"{'Usar o banco' if row['what'] == 'banco' else 'Usar a API'} {row['title']}"
            switch.on_value_change(lambda e: switch_changed(row, switch, e.value))

    def render_notice(notice: dict) -> None:
        with ui.row().classes("af-app-notice w-full items-start no-wrap gap-2").props(
            f"data-testid={notice['testid']}"
        ):
            ui.icon("warning").classes("text-amber-700")
            with ui.column().classes("gap-0 grow min-w-0"):
                ui.label(notice["text"]).classes("text-sm font-medium")
                ui.label(f"{notice['detail']} · {notice['actor_email'] or 'o portal'} · "
                         f"{short_time(notice['created_at'])}").classes("text-xs text-gray-600")
            ui.button(icon="close", on_click=checked(lambda: dismiss(notice))).props(
                f'flat dense round aria-label="Dispensar aviso" data-testid={notice["dismiss_testid"]}'
            )

    def dismiss(notice: dict) -> None:
        notice["dismiss"]()
        refresh(force=True)

    def refresh(force: bool = False) -> None:
        notices, banks, apis = _notices(system, user), _connection_rows(system, user), _api_rows(system, user)
        data = (_plain(notices), _plain(banks), _plain(apis))
        if data == seen["data"] and not force:
            return
        seen["data"] = data
        notices_box.clear()
        with notices_box:
            for notice in notices:
                render_notice(notice)
        rows_box.clear()
        with rows_box:
            if not banks:
                ui.label(
                    "Nenhum banco autorizado para esta app. Peça a quem gere os bancos de dados que autorize "
                    "o que você precisa."
                ).classes("text-sm text-gray-600").props("data-testid=conn-empty")
            for row in banks:
                render_row(row)
            if apis:
                ui.label("APIs externas").classes("text-xs font-semibold text-gray-600 mt-2")
            for row in apis:
                render_row(row)

    refresh()
    ui.timer(CONNECTIONS_REFRESH_SECONDS, refresh)


# --- publicação -------------------------------------------------------------------------------------

def render_ask_admin(system, user, reason: str, requested_at: str | None, label: str, on_done: Callable) -> None:
    """Botão de pedido ao administrador; com o pedido já aberto, a data dele no lugar."""
    if requested_at:
        ui.label(f"Pedido enviado ao administrador em {short_time(requested_at)}.").classes("text-sm").props(
            "data-testid=ask-admin-sent"
        )
        return

    @checked
    async def ask() -> None:
        admin_requests.create(system, user, reason)
        notify("Pedido enviado ao administrador.", "positive")
        done = on_done()
        if inspect.isawaitable(done):
            await done

    ui.button(label, icon="support_agent", on_click=ask).props("outline no-caps data-testid=ask-admin")


def _versions_text(count: int) -> str:
    return "1 versão nova" if count == 1 else f"{count} versões novas"


def _publication_text(view: dict) -> tuple[str, str]:
    """(título, explicação) da situação da publicação, sem termos de git."""
    new = view["new"]
    if view["state"] in (UNAVAILABLE, REQUESTED):
        return "Publicação ainda não disponível", (
            "As versões da app ficam guardadas aqui. Para publicar, um administrador precisa ligar a app ao GitLab."
        )
    if view["state"] == BLOCKED:
        return "Um administrador precisa resolver", (
            "O GitLab tem alterações que não combinam com as desta app. A conversa continua funcionando e as "
            "versões continuam guardadas."
        )
    if view["state"] == WAITING:
        extra = ""
        if new:
            extra = (" A versão nova entra no mesmo pedido." if new == 1
                     else f" As {new} versões novas entram no mesmo pedido.")
        return "Aguardando aprovação", f"Enviado em {short_time(view['sent_at'])}.{extra}"
    if view["state"] == CLOSED:
        return "O envio não foi aprovado", (
            f"O pedido de {short_time(view['sent_at'])} foi encerrado sem aprovação. Ajuste a app e envie de novo."
        )
    if view["state"] == NEW:
        return _versions_text(new), "Prontas para enviar para aprovação." if new > 1 else "Pronta para enviar para aprovação."
    if view["state"] == APPROVED:
        return "Aprovado", f"O pedido de {short_time(view['sent_at'])} foi aprovado. Nada novo a enviar."
    return "Nada novo a enviar", "As próximas versões criadas na conversa aparecem aqui."


def render_publication_card(system, user, open_repository: Callable[[], None] | None) -> None:
    """`open_repository`: para admins, abre a configuração do repositório, no lugar de pedir a alguém."""
    state: dict = {"view": None, "link": None, "sending": False}

    with _card("Publicação", "publish", "app-publication"):
        box = ui.column().classes("w-full gap-2")

    async def send() -> None:
        if state["sending"]:
            return
        state["sending"] = True
        refresh(force=True)
        try:
            result = await _run.io_bound(git_sync.request_promotion, system, user)
        except (git_remote.InvalidRemote, NotPermitted, GitError) as exc:
            notify(str(exc), "negative")
        else:
            state["link"] = result["url"] if result["fallback"] else None
            notify(result["message"], "warning" if result["fallback"] else "positive")
        finally:
            state["sending"] = False
            refresh(force=True)

    def refresh(force: bool = False) -> None:
        view = publication(system)
        if view == state["view"] and not force:
            return
        state["view"] = view
        kind = view["state"]
        title, text = _publication_text(view)
        box.clear()
        with box.props(f"data-state={kind}"):
            ui.label(title).classes("text-sm font-medium").props("data-testid=publication-title")
            ui.label(text).classes("text-sm text-gray-600")
            if kind in (UNAVAILABLE, REQUESTED, BLOCKED):
                if open_repository is not None:
                    if view["requested_at"]:
                        ui.label(f"Pedido feito em {short_time(view['requested_at'])}.").classes("text-sm")
                    ui.button("Resolver o conflito" if kind == BLOCKED else "Ligar ao GitLab", icon="settings",
                              on_click=open_repository).props("outline no-caps data-testid=publication-configure")
                else:
                    conflict = kind == BLOCKED
                    render_ask_admin(
                        system, user, admin_requests.GIT_CONFLICT if conflict else admin_requests.GIT_SETUP,
                        view["requested_at"], "Avisar o administrador" if conflict else "Pedir ao administrador", refresh,
                    )
            if view["url"] and kind in (WAITING, CLOSED, APPROVED):
                ui.link("Ver o pedido no GitLab", view["url"], new_tab=True).classes("text-sm").props(
                    "data-testid=publication-link"
                )
            if kind in (NEW, CLOSED):
                button = ui.button("Enviar para aprovação" if kind == NEW else "Enviar de novo", icon="send",
                                   on_click=send).props("no-caps data-testid=publication-send")
                if state["sending"]:
                    button.props("loading").disable()
                if state["link"]:
                    ui.link("Concluir o pedido no GitLab", state["link"], new_tab=True).classes("text-sm").props(
                        "data-testid=publication-fallback"
                    )
            if view["checked_at"] and kind in (WAITING, CLOSED):
                ui.label(f"Situação consultada em {short_time(view['checked_at'])}.").classes("text-xs text-gray-600")

    async def check_approval(first: bool = False) -> None:
        if not first and await client_js("document.visibilityState") != "visible":
            return
        if await _run.io_bound(git_sync.refresh_approval, system):
            refresh()

    refresh()
    ui.timer(PANEL_REFRESH_SECONDS, refresh)
    ui.timer(0.5, lambda: check_approval(first=True), once=True)
    ui.timer(APPROVAL_REFRESH_SECONDS, check_approval, immediate=False)


# --- versões ----------------------------------------------------------------------------------------

_ORIGINS = {
    checkpoints.ORIGIN_RUN: ("criada na conversa", "smart_toy"),
    checkpoints.ORIGIN_MANUAL: ("guardada manualmente", "bookmark"),
    checkpoints.ORIGIN_RESTORE: ("restauração", "restore"),
    checkpoints.ORIGIN_REMOTE: ("recebida do GitLab", "cloud_download"),
}
_ORIGIN_TITLE = {
    checkpoints.ORIGIN_RESTORE: "Volta a uma versão anterior",
    checkpoints.ORIGIN_REMOTE: "Alterações recebidas do GitLab",
}
MANUAL_MESSAGE = "versão guardada na tela da app"


def render_versions_card(system, user) -> None:
    configure = can_configure_system(user, system)
    state: dict = {"seen": None, "all": False}
    target: dict = {"version": None}

    with _card("Versões", "history", "app-versions"):
        ui.label("Cada pedido atendido na conversa vira uma versão. Voltar a uma versão não apaga as outras.").classes(
            "text-sm text-gray-600"
        )
        ui.button("Guardar versão agora", icon="bookmark_add", on_click=lambda: create()).props(
            "outline no-caps data-testid=version-create"
        )
        box = ui.column().classes("w-full gap-0")

    with ui.dialog() as delete_dialog, ui.card().classes("w-96"):
        ui.label("Excluir versão").classes("font-semibold text-lg")
        delete_message = ui.label("").classes("text-sm text-gray-600")

        @checked
        def confirm_delete() -> None:
            delete_dialog.close()
            checkpoints.delete_checkpoint(system, target["version"]["id"], actor=user)
            refresh()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=delete_dialog.close).props("flat")
            ui.button("Excluir", icon="delete", on_click=confirm_delete).props(
                "color=negative data-testid=confirm-checkpoint-delete"
            )

    @checked
    def create() -> None:
        # record_checkpoint devolve None quando não há nada novo; sem aviso o botão parece quebrado.
        try:
            version = checkpoints.record_checkpoint(
                system, None, MANUAL_MESSAGE, author=user, origin=checkpoints.ORIGIN_MANUAL,
            )
        except checkpoints.MergeIncomplete as exc:
            notify(f"Versão não guardada: {exc}", "warning")
            return
        if version is None:
            notify("Nada mudou na app desde a última versão.", "info")
            return
        notify("Versão guardada.", "positive")
        refresh()
        git_sync.after_checkpoint(system, user)

    @checked
    def restore(version: dict) -> None:
        # a restauração vira uma versão nova e não apaga as posteriores (change isolate-workspace-repository)
        if checkpoints.rollback(system, version["git_sha"], author=user) is None:
            notify("Nada a restaurar: a app já está nesta versão.", "info")
            return
        notify(f"A app voltou à versão de {short_time(version['created_at'])}.", "positive")
        refresh()
        git_sync.after_checkpoint(system, user)

    def ask_delete(version: dict) -> None:
        target["version"] = version
        delete_message.set_text(f"Excluir do histórico a versão de {short_time(version['created_at'])}?")
        delete_dialog.open()

    def show_all() -> None:
        state["all"] = True
        refresh()

    def refresh() -> None:
        versions = checkpoints.list_checkpoints(system)
        shown = versions if state["all"] else versions[:VERSIONS_SHOWN]
        fingerprint = ([v["id"] for v in versions], state["all"])
        if fingerprint == state["seen"]:
            return
        state["seen"] = fingerprint
        box.clear()
        with box:
            if not versions:
                ui.label("Nenhuma versão ainda.").classes("text-sm text-gray-600")
            for index, version in enumerate(shown):
                render_version(version, newest=index == 0)
            if len(shown) < len(versions):
                ui.button(f"Mostrar todas ({len(versions)})", on_click=show_all).props(
                    "flat dense no-caps data-testid=versions-show-all"
                )

    def render_version(version: dict, newest: bool) -> None:
        origin, icon = _ORIGINS.get(version["origin"], _ORIGINS[checkpoints.ORIGIN_RUN])
        when = short_time(version["created_at"])
        with ui.row().classes("af-app-row w-full items-start no-wrap gap-2").props(
            f"data-testid=checkpoint-entry:{version['origin']}"
        ):
            ui.icon(icon).classes("text-gray-500 mt-1")
            with ui.column().classes("gap-0 grow min-w-0"):
                ui.label(_ORIGIN_TITLE.get(version["origin"], version["message"][:140])).classes("text-sm af-break")
                ui.label(f"{when} · {origin}{' · a mais nova' if newest else ''}").classes("text-xs text-gray-600")
                restore_btn = ui.button("Restaurar", icon="restore", on_click=lambda: restore(version)).props(
                    "flat dense no-caps size=sm data-testid=version-restore"
                ).classes("self-start")
                restore_btn.props["aria-label"] = f"Restaurar a versão de {when}"
            if configure:
                ui.button(icon="delete", on_click=lambda: ask_delete(version)).props(
                    f'flat dense round size=sm color=negative data-testid=checkpoint-delete '
                    f'aria-label="Excluir a versão de {when}"'
                ).tooltip("Excluir do histórico")

    refresh()
    ui.timer(PANEL_REFRESH_SECONDS, refresh)
