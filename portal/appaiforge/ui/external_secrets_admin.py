"""Página "Segredos externos" da Administração (change gateway-de-segredos-externos, D11).

Catálogo (só admin): cadastro e edição com o valor nunca exibido, autorizações por sistema com
limite de chamadas, revogação e exclusão com confirmação listando os sistemas afetados."""

from nicegui import ui
from sqlalchemy import select

from ..db import session_scope
from ..models import System, SystemStatus
from ..services import external_secrets as es
from ..services.systems import NotPermitted
from .audit_log import format_time
from .common import notify
from .databases import REPEATED_ALIAS, ConfirmDialog
from .status import render_dot

_ERRORS = (es.InvalidSecret, es.SecretExists, es.SecretNotFound, es.GrantExists, es.InvalidLimit,
           es.InvalidAlias, es.AliasTaken, NotPermitted)


def _system_options() -> dict[str, str]:
    with session_scope() as s:
        rows = s.execute(
            select(System.id, System.slug, System.name)
            .where(System.status != SystemStatus.archived)
            .order_by(System.slug)
        ).all()
    return {sid: f"{name} ({slug})" for sid, slug, name in rows}


def render_external_secrets_panel(user) -> None:
    confirm = ConfirmDialog()
    editing: dict = {"id": None}
    granting: dict = {"secret": None}
    limiting: dict = {"grant": None}

    # --- cadastro e edição ----------------------------------------------------------------------
    with ui.dialog() as edit_dialog, ui.card().classes("w-[32rem]"):
        edit_title = ui.label("").classes("font-semibold text-lg")
        f_name = ui.input("Nome").classes("w-full").props("data-testid=secret-name")
        f_url = ui.input(
            "Destino (https; http só se interno declarado)", placeholder="https://api.openai.com",
        ).classes("w-full").props("data-testid=secret-base-url")
        with ui.row().classes("w-full gap-2 no-wrap"):
            f_header = ui.input("Cabeçalho", value="Authorization").classes("grow").props("data-testid=secret-header")
            f_prefix = ui.input("Prefixo do valor", value="Bearer ").classes("w-40").props("data-testid=secret-prefix")
        # o campo do valor é recriado a cada abertura: limpar um campo existente não garantia que o
        # navegador deixasse de mostrar o que foi digitado antes (spec "Valor não aparece depois de salvo")
        value_slot = ui.element("div").classes("w-full")
        value_field: dict = {"input": None}

        def new_value_input() -> None:
            value_slot.clear()
            with value_slot:
                value_field["input"] = ui.input("Valor", password=True, password_toggle_button=False).classes(
                    "w-full"
                ).props("autocomplete=new-password data-testid=secret-value")

        new_value_input()

        def close_clearing_value() -> None:
            """Troca o campo do valor e só depois fecha: fechando no mesmo instante, a animação de saída
            do diálogo mantinha no navegador o campo antigo, com o valor digitado."""
            new_value_input()
            ui.timer(0.2, edit_dialog.close, once=True)
        value_hint = ui.label("").classes("text-xs text-gray-600").props("data-testid=secret-value-hint")
        f_desc = ui.textarea("Descrição (o agente vê)").classes("w-full").props("rows=2 data-testid=secret-description")
        edit_feedback = ui.label("").classes("text-sm text-red-600")

        def save() -> None:
            try:
                if editing["id"] is None:
                    es.create_secret(f_name.value, f_url.value, f_header.value, value_field["input"].value or "",
                                     header_prefix=f_prefix.value or "", description=f_desc.value, actor=user)
                    notify("Segredo cadastrado.", kind="positive")
                else:
                    es.update_secret(editing["id"], name=f_name.value, base_url=f_url.value, header_name=f_header.value,
                                     header_prefix=f_prefix.value or "", description=f_desc.value,
                                     value=value_field["input"].value or None, actor=user)
                    notify("Segredo atualizado.", kind="positive")
            except _ERRORS as exc:
                edit_feedback.set_text(str(exc))
                return
            close_clearing_value()
            refresh()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=lambda: close_clearing_value()).props("flat")
            ui.button("Salvar", icon="save", on_click=save).props("data-testid=secret-save")

    def open_new() -> None:
        editing["id"] = None
        edit_title.set_text("Novo segredo externo")
        for field, value in ((f_name, ""), (f_url, ""), (f_header, "Authorization"), (f_prefix, "Bearer "),
                             (f_desc, "")):
            field.set_value(value)
        new_value_input()
        value_hint.set_text("O valor é cifrado e não volta a ser exibido depois de salvo.")
        edit_feedback.set_text("")
        edit_dialog.open()

    def open_edit(secret: dict) -> None:
        editing["id"] = secret["id"]
        edit_title.set_text(f"Editar {secret['name']}")
        f_name.set_value(secret["name"])
        f_url.set_value(secret["base_url"])
        f_header.set_value(secret["header_name"])
        f_prefix.set_value(secret["header_prefix"])
        new_value_input()
        f_desc.set_value(secret["description"])
        value_hint.set_text(
            f"Valor definido em {format_time(secret['value_updated_at'])}. Deixe em branco para manter o atual."
        )
        edit_feedback.set_text("")
        edit_dialog.open()

    # --- autorização ----------------------------------------------------------------------------
    with ui.dialog() as grant_dialog, ui.card().classes("w-[28rem]"):
        grant_title = ui.label("").classes("font-semibold text-lg")
        g_system = ui.select({}, label="Sistema", with_input=True, on_change=lambda e: suggest(e.value)).classes(
            "w-full"
        ).props("data-testid=secret-grant-system")
        g_alias = ui.input("Alias", on_change=lambda e: g_env.set_text(
            f"Na app: {es.env_name(es.env_key(e.value))}" if e.value else ""
        )).classes("w-full").props("data-testid=secret-grant-alias")
        g_env = ui.label("").classes("text-xs text-gray-600 font-mono")
        g_rpm = ui.number("Limite de chamadas por minuto", value=60, min=1, precision=0).classes("w-full").props(
            "data-testid=secret-grant-rpm"
        )
        grant_feedback = ui.label("").classes("text-sm text-red-600")

        def suggest(system_id: str | None) -> None:
            g_alias.set_value(es.suggest_alias_for(granting["secret"]["id"], system_id) if system_id else "")

        def do_grant() -> None:
            if not g_system.value:
                grant_feedback.set_text("escolha o sistema")
                return
            try:
                es.grant_secret(granting["secret"]["id"], g_system.value, int(g_rpm.value or 0),
                                g_alias.value or "", actor=user)
            except _ERRORS as exc:
                grant_feedback.set_text(str(exc))
                return
            grant_dialog.close()
            notify("Segredo autorizado; o dono do sistema já pode ligá-lo.", kind="positive")
            refresh()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=grant_dialog.close).props("flat")
            ui.button("Autorizar", icon="link", on_click=do_grant).props("data-testid=secret-grant-confirm")

    def open_grant(secret: dict) -> None:
        granting["secret"] = secret
        grant_title.set_text(f"Autorizar {secret['name']} para um sistema")
        g_system.set_options(_system_options(), value=None)
        g_alias.set_value("")
        g_rpm.set_value(60)
        grant_feedback.set_text("")
        grant_dialog.open()

    with ui.dialog() as limit_dialog, ui.card().classes("w-96"):
        limit_title = ui.label("").classes("font-semibold text-lg")
        l_rpm = ui.number("Limite de chamadas por minuto", min=1, precision=0).classes("w-full").props(
            "data-testid=secret-limit-rpm"
        )
        limit_feedback = ui.label("").classes("text-sm text-red-600")

        def do_limit() -> None:
            try:
                es.set_limit(limiting["grant"]["grant_id"], int(l_rpm.value or 0), actor=user)
            except _ERRORS as exc:
                limit_feedback.set_text(str(exc))
                return
            limit_dialog.close()
            notify("Limite atualizado; vale em até 5 segundos.", kind="positive")
            refresh()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=limit_dialog.close).props("flat")
            ui.button("Salvar", icon="save", on_click=do_limit).props("data-testid=secret-limit-save")

    def open_limit(grant: dict) -> None:
        limiting["grant"] = grant
        limit_title.set_text(f"Limite em {grant['system_name']}")
        l_rpm.set_value(grant["max_rpm"])
        limit_feedback.set_text("")
        limit_dialog.open()

    alias_target: dict = {"grant": None}
    with ui.dialog() as alias_dialog, ui.card().classes("w-96"):
        alias_title = ui.label("").classes("font-semibold text-lg")
        a_alias = ui.input("Alias").classes("w-full").props("data-testid=secret-alias-edit")
        ui.label("O alias vira o nome da variável de ambiente da app. Não muda enquanto a API estiver ligada.").classes(
            "text-xs text-gray-600"
        )
        alias_feedback = ui.label("").classes("text-sm text-red-600")

        def do_alias() -> None:
            try:
                es.set_alias(alias_target["grant"]["grant_id"], a_alias.value or "", actor=user)
            except _ERRORS as exc:
                alias_feedback.set_text(str(exc))
                return
            alias_dialog.close()
            notify("Alias alterado.", kind="positive")
            refresh()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=alias_dialog.close).props("flat")
            ui.button("Salvar", icon="save", on_click=do_alias).props("data-testid=secret-alias-save")

    def open_alias(grant: dict) -> None:
        alias_target["grant"] = grant
        alias_title.set_text(f"Alias em {grant['system_name']}")
        a_alias.set_value(grant["alias"] or "")
        alias_feedback.set_text("")
        alias_dialog.open()

    def ask_revoke(secret: dict, grant: dict) -> None:
        def go() -> None:
            es.revoke_grant(grant["grant_id"], actor=user)
            notify("Autorização revogada; as chamadas do sistema são recusadas em até 5 segundos.", kind="positive")
            refresh()

        extra = (" A API está ligada: as chamadas serão recusadas em até 5 segundos e o dono será avisado."
                 if grant["active"] else "")
        confirm.ask(f"Revogar {secret['name']}", f"Revogar a autorização para o sistema {grant['slug']}?{extra}",
                    "Revogar", go)

    def ask_delete(secret: dict) -> None:
        def go() -> None:
            es.delete_secret(secret["id"], actor=user)
            notify("Segredo excluído.", kind="positive")
            refresh()

        using = es.systems_using(secret["id"])
        message = (f"Excluir {secret['name']}? Os sistemas abaixo deixam de alcançar a API em até 5 segundos e "
                   "os donos das ativas são avisados." if using else f"Excluir {secret['name']}? Nenhum sistema usa este segredo.")
        confirm.ask("Excluir segredo", message, "Excluir", go, systems=using)

    # --- lista ----------------------------------------------------------------------------------
    with ui.row().classes("w-full items-center gap-2 mb-2"):
        ui.button("Novo segredo", icon="add", on_click=open_new).props("data-testid=secret-new")
    box = ui.column().classes("w-full max-w-4xl gap-3").props("data-testid=secrets-list")

    def refresh() -> None:
        box.clear()
        secrets = es.list_secrets(user)
        with box:
            if not secrets:
                ui.label("Nenhum segredo cadastrado.").classes("text-gray-500 text-sm")
            for secret in secrets:
                card = ui.card().classes("w-full")
                card.props["data-testid"] = f"secret-card:{secret['name']}"  # nome pode ter espaço
                with card:
                    with ui.row().classes("w-full items-center gap-2"):
                        ui.icon("vpn_lock").classes("text-gray-500")
                        ui.label(secret["name"]).classes("font-semibold")
                        render_dot("valor definido", "ok")
                    ui.label(f"{secret['base_url']} · cabeçalho {secret['header_name']}").classes(
                        "text-xs text-gray-600 font-mono"
                    )
                    ui.label(f"Valor trocado em {format_time(secret['value_updated_at'])}").classes(
                        "text-xs text-gray-600"
                    )
                    if secret["description"]:
                        ui.label(secret["description"]).classes("text-sm text-gray-600")
                    for grant in secret["grants"]:
                        with ui.row().classes("w-full items-center gap-2 pl-2").props(
                            f"data-testid=secret-grant:{grant['slug']}"
                        ):
                            ui.icon("dns").classes("text-gray-500 text-sm")
                            ui.label(f"{grant['system_name']} ({grant['slug']})").classes("text-sm")
                            render_dot("ligada" if grant["active"] else "desligada",
                                       "ok" if grant["active"] else "neutral")
                            ui.label(f"alias {grant['alias']}").classes("text-xs text-gray-600")
                            ui.label(f"até {grant['max_rpm']}/min").classes("text-xs text-gray-600")
                            if grant["repeated_alias"]:
                                ui.label(REPEATED_ALIAS).classes("text-xs text-amber-700")
                            ui.space()
                            if not grant["active"]:
                                ui.button("Alias", icon="label", on_click=lambda g=grant: open_alias(g)).props(
                                    "flat dense data-testid=secret-alias"
                                )
                            ui.button("Limite", icon="speed", on_click=lambda g=grant: open_limit(g)).props(
                                "flat dense data-testid=secret-limit"
                            )
                            ui.button("Revogar", icon="link_off", on_click=lambda s=secret, g=grant: ask_revoke(s, g)).props(
                                "flat dense color=negative data-testid=secret-revoke"
                            )
                    with ui.row().classes("gap-2"):
                        ui.button("Editar", icon="edit", on_click=lambda s=secret: open_edit(s)).props(
                            "dense outline data-testid=secret-edit"
                        )
                        ui.button("Autorizar para sistema", icon="link", on_click=lambda s=secret: open_grant(s)).props(
                            "dense outline data-testid=secret-grant"
                        )
                        ui.button("Excluir", icon="delete", on_click=lambda s=secret: ask_delete(s)).props(
                            "dense outline color=negative data-testid=secret-delete"
                        )

    refresh()
