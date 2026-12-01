"""Registros de auditoria em formato de log (change auditoria-em-formato-de-log, D1-D6).

Uma lista de `LogLine` vira uma única string HTML — todo valor passa por `html.escape` — dentro de
um contêiner rolável que é criado uma vez, para a rolagem sobreviver às atualizações. A busca (todos
os termos, sem diferenciar maiúsculas) roda sobre as linhas carregadas e é reaplicada a cada
atualização; título e busca ficam fora da rolagem."""

import html
from dataclasses import dataclass
from datetime import datetime
from typing import Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from nicegui import ui

SEVERITIES = ("neutral", "info", "ok", "warn", "danger")


@dataclass(frozen=True)
class LogLine:
    time: str
    tag: str
    text: str
    meta: str = ""
    severity: str = "neutral"
    testid: str | None = None


def format_time(iso: str) -> str:
    """`created_at` ISO (UTC) no fuso de exibição, como "AAAA-MM-DD HH:MM:SS"."""
    from ..config import get_settings

    try:
        dt = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return ""
    try:
        dt = dt.astimezone(ZoneInfo(get_settings().display_timezone))
    except (ZoneInfoNotFoundError, ValueError):
        pass
    return dt.strftime("%Y-%m-%d %H:%M:%S")


_WARN_MARKERS = ("remove", "delete", "revoke", "archive", "purge")


def management_line(entry: dict) -> LogLine:
    """Registro de `management_audit` (ver `services/audit.py`) como linha de log."""
    resource = f"{entry['resource_type']} {entry['resource_id'] or ''}".strip()
    details = entry.get("details") or {}
    if details:
        resource += " · " + " ".join(f"{k}={v}" for k, v in details.items())
    action = entry["action"]
    return LogLine(
        time=format_time(entry["created_at"]),
        tag=action,
        text=resource,
        meta=entry["actor_email"] or "sistema",
        severity="warn" if any(m in action for m in _WARN_MARKERS) else "neutral",
        testid="audit-entry",
    )


def line_html(line: LogLine) -> str:
    severity = line.severity if line.severity in SEVERITIES else "neutral"
    esc = html.escape
    testid = f' data-testid="{esc(line.testid, quote=True)}"' if line.testid else ""
    meta = f'<span class="af-log-meta">{esc(line.meta)}</span>' if line.meta else ""
    return (
        f'<div class="af-log-row af-log-row--{severity}"{testid}>'
        f'<span class="af-log-ts">{esc(line.time)}</span>'
        f'<span class="af-log-tag">[{esc(line.tag)}]</span>'
        f'<span class="af-log-msg">{esc(line.text)}</span>{meta}</div>'
    )


def empty_html(message: str) -> str:
    return f'<div class="af-log-empty">{html.escape(message)}</div>'


def matches(line: LogLine, query: str) -> bool:
    """Todos os termos digitados (separados por espaço) aparecem na linha, sem diferenciar maiúsculas."""
    terms = (query or "").lower().split()
    if not terms:
        return True
    haystack = f"{line.time} {line.tag} {line.text} {line.meta}".lower()
    return all(term in haystack for term in terms)


def filter_lines(lines: list[LogLine], query: str) -> list[LogLine]:
    return [line for line in lines if matches(line, query)]


def signature(lines: list[LogLine]) -> tuple:
    """Muda só quando o conteúdo muda: evita re-renderizar a cada atualização periódica."""
    return tuple((l.time, l.tag, l.text, l.meta, l.severity) for l in lines)


def footer_text(loaded: int, limit: int) -> str:
    if loaded >= limit:
        return f"Mostrando os {limit} mais recentes; podem existir registros mais antigos."
    return f"{loaded} registro{'s' if loaded != 1 else ''} carregado{'s' if loaded != 1 else ''}."


class LogHandle:
    def __init__(self, refresh: Callable[[], None]):
        self.refresh = refresh


def render_log(
    title: str,
    subtitle: str,
    fetch: Callable[[], list[LogLine]],
    *,
    limit: int,
    empty_text: str,
    interval: float | None = 2.0,
    testid: str = "audit-log",
) -> LogHandle:
    state: dict = {"query": "", "sig": None, "lines": []}

    ui.label(title).classes("text-lg font-semibold")
    ui.label(subtitle).classes("text-sm text-gray-500 mb-2")
    with ui.row().classes("w-full items-center gap-3 mb-1"):
        search = ui.input(placeholder="Buscar no log").props(
            f'dense outlined clearable debounce=200 aria-label="Buscar em {title}" data-testid={testid}-search'
        ).classes("w-72")
        with search.add_slot("prepend"):
            ui.icon("search")
        count = ui.label("").classes("text-xs text-gray-500").props(f"data-testid={testid}-count")
    box = ui.element("div").classes("af-log").props(
        f'tabindex=0 role=region aria-label="{html.escape(title, quote=True)}" data-testid={testid}'
    )
    with box:
        view = ui.html("", sanitize=False)
    footer = ui.label("").classes("text-xs text-gray-500 mt-1")

    def redraw() -> None:
        lines = state["lines"]
        shown = filter_lines(lines, state["query"])
        if not lines:
            view.set_content(empty_html(empty_text))
        elif not shown:
            view.set_content(empty_html(f"Nada encontrado para “{state['query'].strip()}”."))
        else:
            view.set_content("".join(line_html(line) for line in shown))
        count.set_text(f"{len(shown)} de {len(lines)}")
        footer.set_text(footer_text(len(lines), limit))

    def refresh() -> None:
        lines = fetch()
        sig = signature(lines)
        if sig == state["sig"]:
            return
        state["sig"] = sig
        state["lines"] = lines
        redraw()

    def on_search(e) -> None:
        state["query"] = e.value or ""
        redraw()

    search.on_value_change(on_search)
    refresh()
    if interval:
        ui.timer(interval, refresh)
    return LogHandle(refresh)
