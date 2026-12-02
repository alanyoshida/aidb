"""APIs externas na tela do sistema (change gateway-de-segredos-externos, D11).

Bloco dentro da seção Conexões: os segredos que o admin autorizou para o sistema, ativação com
alias, desativação e os avisos do admin; e o log "Chamadas a APIs externas" na seção Auditoria.
O valor dos segredos nunca aparece aqui (spec external-secret-access, "O dono não vê o valor")."""

from nicegui import ui

from ..rbac import can_manage_system
from ..services import external_secrets as es
from ..services.systems import NotPermitted
from .audit_log import LogLine, format_time, render_log
from .common import notify
from .status import render_dot

_NOTICE_TITLE = {
    "revoked": "Autorização revogada",
    "limit_lowered": "Limite reduzido",
    "deleted": "Segredo excluído",
}


def render_external_apis(system, user) -> None:
    manage = can_manage_system(user, system)
    ui.label("APIs externas").classes("text-lg font-semibold mt-8")
    ui.label(
        "APIs de terceiros que um admin autorizou para este sistema. A app chama o endereço local da "
        "variável de ambiente e o gateway acrescenta a credencial: a chave nunca entra no container."
    ).classes("text-sm text-gray-600 mb-2 max-w-3xl")

    notices_box = ui.column().classes("w-full max-w-3xl gap-2")
    apis_box = ui.column().classes("w-full max-w-3xl gap-2").props("data-testid=external-apis")
    target: dict = {"api": None}

    with ui.dialog() as activate_dialog, ui.card().classes("w-[28rem]"):
        title = ui.label("").classes("font-semibold text-lg")
        alias = ui.input("Alias", on_change=lambda e: preview()).classes("w-full").props(
            "data-testid=external-api-alias"
        )
        env_preview = ui.label("").classes("text-xs text-gray-600 font-mono")
        ui.label("O alias vira o nome da variável de ambiente da app. Não muda enquanto a API estiver ativa.").classes(
            "text-xs text-gray-600"
        )
        feedback = ui.label("").classes("text-sm text-red-600")

        def preview() -> None:
            env_preview.set_text(es.env_name(es.env_key(alias.value)) if alias.value else "")

        def do_activate() -> None:
            try:
                es.activate(system, target["api"]["grant_id"], alias.value or "", actor=user)
            except (es.InvalidAlias, es.AliasTaken, es.NotIsolated, es.GatewayUnsupported, NotPermitted) as exc:
                feedback.set_text(str(exc))
                return
            activate_dialog.close()
            notify("API ativada; o sistema está sendo recriado com o novo endereço.", kind="positive")
            refresh()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=activate_dialog.close).props("flat")
            ui.button("Ativar", icon="power", on_click=do_activate).props("data-testid=external-api-confirm")

    def open_activate(api: dict) -> None:
        target["api"] = api
        title.set_text(f"Ativar {api['name']}")
        alias.set_value("")
        feedback.set_text("")
        env_preview.set_text("")
        activate_dialog.open()

    def do_deactivate(api: dict) -> None:
        try:
            es.deactivate(system, api["grant_id"], actor=user)
        except NotPermitted as exc:
            notify(str(exc), kind="negative")
            return
        notify("API desativada; a variável sai do ambiente da app.", kind="positive")
        refresh()

    def dismiss(notice_id: str) -> None:
        es.dismiss_notice(system, notice_id, actor=user)
        refresh()

    def refresh() -> None:
        notices_box.clear()
        with notices_box:
            for n in es.list_notices(system.id) if manage else []:
                with ui.card().classes("w-full border-l-4 border-amber-500").props("data-testid=external-api-notice"):
                    with ui.row().classes("w-full items-center justify-between no-wrap"):
                        with ui.column().classes("gap-0"):
                            ui.label(f"{_NOTICE_TITLE.get(n['kind'], 'Aviso')}: {n['secret_name']}"
                                     + (f" (alias {n['alias']})" if n["alias"] else "")).classes("font-semibold text-sm")
                            ui.label(n["detail"]).classes("text-sm text-gray-600")
                        ui.button("Dispensar", on_click=lambda nid=n["id"]: dismiss(nid)).props(
                            "flat dense data-testid=external-api-notice-dismiss"
                        )
        apis_box.clear()
        apis = es.list_system_secrets(system.id)
        with apis_box:
            if not apis:
                ui.label("Nenhuma API externa autorizada para este sistema. Peça a um admin.").classes(
                    "text-gray-500 text-sm"
                ).props("data-testid=external-api-empty")
            for api in apis:
                card = ui.card().classes("w-full")
                card.props["data-testid"] = f"external-api-card:{api['name']}"  # nome pode ter espaço
                with card:
                    with ui.row().classes("w-full items-center gap-2"):
                        ui.label(api["alias"] if api["active"] else api["name"]).classes("font-semibold")
                        render_dot("ativa" if api["active"] else "inativa", "ok" if api["active"] else "neutral")
                        ui.label(f"até {api['max_rpm']} chamadas/min").classes("text-xs text-gray-600")
                    ui.label(f"{api['name']} · destino {api['base_url']}").classes("text-xs text-gray-600 font-mono")
                    if api["description"]:
                        ui.label(api["description"]).classes("text-sm text-gray-600")
                    if api["active"]:
                        ui.label(f"Na app: os.environ[\"{api['env']}\"] + \"/caminho/da/api\"").classes(
                            "text-xs font-mono"
                        ).props("data-testid=external-api-env")
                    if not manage:
                        continue
                    with ui.row().classes("gap-2"):
                        if api["active"]:
                            ui.button("Desativar", icon="power_off", on_click=lambda a=api: do_deactivate(a)).props(
                                "dense outline color=warning data-testid=external-api-deactivate"
                            )
                        else:
                            ui.button("Ativar", icon="power", on_click=lambda a=api: open_activate(a)).props(
                                "dense data-testid=external-api-activate"
                            )

    refresh()


_OUTCOME_TAG = {
    "ok": None, "upstream_error": None,
    "rate_limited": "recusada: limite", "unavailable": "recusada: indisponível", "internet_off": "recusada: internet",
    "blocked_destination": "recusada: destino", "upstream_failure": "falha do destino",
    "leak_blocked": "interrompida", "bad_request": "requisição inválida",
}


def call_line(call: dict) -> LogLine:
    tag = _OUTCOME_TAG.get(call["outcome"]) or str(call["status"] or "")
    if call["outcome"] == "ok":
        severity = "neutral"
    elif call["outcome"] == "upstream_error":
        severity = "warn"
    else:
        severity = "danger"
    return LogLine(
        time=format_time(call["created_at"]), tag=tag, text=f"{call['method']} {call['path']}",
        meta=f"{call['alias']} · {call['duration_ms']} ms", severity=severity, testid=f"external-call:{call['outcome']}",
    )


def render_external_api_calls(system) -> None:
    ui.element("div").classes("mt-6")
    render_log(
        "Chamadas a APIs externas",
        "Cada chamada feita pela app pelo gateway de saída: sem corpo, sem cabeçalhos, sem a chave",
        lambda: [call_line(c) for c in es.list_calls(system.id, limit=500)],
        limit=500,
        empty_text="Nenhuma chamada a API externa ainda.",
        testid="external-calls-log",
    )
