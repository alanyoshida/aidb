"""Log "Chamadas a APIs externas" na auditoria do sistema (change gateway-de-segredos-externos, D11).
Ligar e desligar as APIs autorizadas fica no painel "Sua app" (`app_panel.py`)."""

from nicegui import ui

from ..services import external_secrets as es
from .audit_log import LogLine, format_time, render_log

_OUTCOME_TAG = {
    "ok": None, "upstream_error": None,
    "rate_limited": "recusada: limite", "unavailable": "recusada: indisponível", "internet_off": "recusada: internet",
    "blocked_destination": "recusada: destino", "upstream_failure": "falha do destino",
    "leak_blocked": "interrompida", "bad_request": "requisição inválida",
    "credential_unavailable": "recusada: sem credencial",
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
