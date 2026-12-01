"""Indicador de estado do portal: círculo colorido com o texto ao lado (changes
status-e-capa-na-cor-do-tema, D2/D3, e o padrão estendido a todos os estados).

Continua sendo um `ui.badge` (`.q-badge`) com o texto do estado — os testes e quem lê a tela
dependem desse texto —, mas sem fundo: o círculo (ou o ícone amarelo de arquivado) vem do CSS
(`af-status--<tom>`), com a palavra ao lado. Tons: `ok` (verde), `warn` (âmbar), `danger`
(vermelho), `neutral` (cinza) e `archived` (ícone amarelo). Etiquetas que não são estado (tipo,
modo de acesso, capacidade) seguem como etiquetas comuns."""

from nicegui import ui

TONES = ("ok", "warn", "danger", "neutral", "archived")

STATUS_LABEL: dict[str, str] = {
    "provisioning": "provisionando",
    "active": "ativo",
    "error": "erro",
    "archived": "arquivado",
}

# estado do sistema -> tom
SYSTEM_STATUS_TONE: dict[str, str] = {
    "active": "ok",
    "provisioning": "warn",
    "error": "danger",
    "archived": "archived",
}

KNOWN_STATUSES = tuple(STATUS_LABEL)

# nomes de cor do Quasar usados antes pelas etiquetas de estado -> tom
_COLOR_TONE = {"positive": "ok", "warning": "warn", "negative": "danger"}


def tone_for_color(color: str) -> str:
    """Traduz a cor Quasar das etiquetas antigas (`positive`, `warning`, `negative`...) para o tom."""
    return _COLOR_TONE.get(color, "neutral")


def status_label(status: str) -> str:
    return STATUS_LABEL.get(status, status)


def dot_classes(tone: str) -> str:
    """Classes CSS do indicador; tom desconhecido fica neutro (círculo cinza)."""
    return f"af-status af-status--{tone if tone in TONES else 'neutral'}"


def render_dot(label: str, tone: str) -> ui.badge:
    return ui.badge(label, color="transparent").classes(dot_classes(tone))


def set_dot(badge: ui.badge, label: str, tone: str) -> None:
    """Atualiza texto e tom (atualizações periódicas e estados que mudam com a tela aberta)."""
    badge.set_text(label)
    badge.classes(replace=dot_classes(tone))


def render_status(status: str) -> ui.badge:
    """Estado do sistema (ativo, arquivado, provisionando, erro)."""
    return render_dot(status_label(status), SYSTEM_STATUS_TONE.get(status, "neutral"))


def set_status(badge: ui.badge, status: str) -> None:
    set_dot(badge, status_label(status), SYSTEM_STATUS_TONE.get(status, "neutral"))
