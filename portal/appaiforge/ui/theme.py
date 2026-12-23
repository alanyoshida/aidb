"""Tema do portal — 3 modos × 4 cores de destaque = 12 combinações.

A preferência fica em `User.theme` (chave "<modo>-<cor>"). O CSS é emitido no
head já com os tokens do usuário, então não há flash de cor errada na carga.
A troca em runtime reescreve apenas o bloco :root, sem recarregar a página.

Contraste: todas as combinações de texto/fundo abaixo foram escolhidas para
ficar em pelo menos 4.5:1 (WCAG AA para texto normal).
"""

from typing import Final

# base  -> destaque forte sobre fundo claro (texto branco por cima, >= 4.5:1)
# dark  -> destaque claro para o modo escuro (texto #0f172a por cima)
# soft  -> fundo tingido do modo pastel
# edge  -> borda tingida do modo pastel
ACCENTS: Final[dict[str, dict]] = {
    "indigo": {"name": "Índigo", "base": "#4f46e5", "dark": "#818cf8", "soft": "#eef2ff", "edge": "#c7d2fe"},
    "teal": {"name": "Teal", "base": "#0f766e", "dark": "#2dd4bf", "soft": "#f0fdfa", "edge": "#99f6e4"},
    "amber": {"name": "Âmbar", "base": "#b45309", "dark": "#fbbf24", "soft": "#fffbeb", "edge": "#fde68a"},
    "violet": {"name": "Violeta", "base": "#6d4aff", "dark": "#a78bfa", "soft": "#f5f3ff", "edge": "#ddd6fe"},
}

MODES: Final[tuple[str, ...]] = ("light", "dark", "pastel")
MODE_LABELS: Final[dict[str, str]] = {"light": "Light", "dark": "Dark", "pastel": "Pastel"}
MODE_ICONS: Final[dict[str, str]] = {"light": "light_mode", "dark": "dark_mode", "pastel": "palette"}
DEFAULT_THEME: Final[str] = "light-indigo"


def parse_key(key: str | None) -> tuple[str, str]:
    """Divide "<modo>-<cor>" validando contra os valores conhecidos."""
    mode, _, accent = (key or "").partition("-")
    if mode not in MODES or accent not in ACCENTS:
        return "light", "indigo"
    return mode, accent


# Secundário dos modos claros: #64748b ficava em 4.26:1 sobre os fundos tingidos,
# abaixo de AA. Este tom mantém a hierarquia visual com folga (>= 5:1).
_MUTED_LIGHT: Final[str] = "#5b6878"

# As iniciais do avatar são 12px: pintá-las com o destaque caía para 3.5:1 sobre
# os tints. O slate escuro passa com folga e o círculo segue carregando a cor.
_AVATAR_TXT_LIGHT: Final[str] = "#334155"

# Cores semânticas dos fundos claros (os tons escuros ficam inline no modo dark).
_SEMANTIC_LIGHT: Final[dict[str, str]] = {
    "--ap-danger": "#dc2626",
    "--ap-danger-bg": "#fef2f2",
    "--ap-danger-border": "#fecaca",
    "--ap-success": "#15803d",
    "--ap-warning": "#b45309",
    "--ap-archived": "#bb7f00",
    # nos fundos claros as cores semânticas são escuras, então texto branco serve
    "--ap-on-success": "#ffffff",
    "--ap-on-danger": "#ffffff",
    "--ap-on-warning": "#ffffff",
}


def tokens(mode: str, accent_id: str) -> dict[str, str]:
    """Tokens CSS de uma combinação. `--ap-*` = portal, `--ch-*` = chat."""
    a = ACCENTS[accent_id]

    if mode == "dark":
        accent, on_accent = a["dark"], "#0f172a"
        shared = {
            "--ap-bg": "#0b1220",
            "--ap-surface": "#1e293b",
            "--ap-surface-2": "#273449",
            "--ap-text": "#e2e8f0",
            "--ap-muted": "#94a3b8",
            "--ap-border": "#334155",
            "--ap-header-bg": "#0b1220",
            "--ap-header-text": "#e2e8f0",
            "--ap-shadow": "0 1px 3px rgba(0,0,0,0.5)",
            "--ap-danger": "#fca5a5",
            "--ap-danger-bg": "rgba(239,68,68,0.12)",
            "--ap-danger-border": "#991b1b",
            "--ap-success": "#4ade80",
            "--ap-warning": "#fbbf24",
            "--ap-archived": "#facc15",
            # no escuro as semânticas são claras: o texto por cima precisa ser escuro
            "--ap-on-success": "#0f172a",
            "--ap-on-danger": "#0f172a",
            "--ap-on-warning": "#0f172a",
            "--ch-chat-bg": "#0f172a",
            "--ch-agent-bg": "#1e293b",
            "--ch-agent-txt": "#e2e8f0",
            "--ch-agent-bdr": "#334155",
            "--ch-avatar-bg": "#334155",
            "--ch-avatar-txt": "#cbd5e1",
        }
    elif mode == "pastel":
        accent, on_accent = a["base"], "#ffffff"
        shared = {
            "--ap-bg": a["soft"],
            "--ap-surface": "#ffffff",
            "--ap-surface-2": a["soft"],
            "--ap-text": "#1e293b",
            "--ap-muted": _MUTED_LIGHT,
            "--ap-border": a["edge"],
            "--ap-header-bg": "#ffffff",
            "--ap-header-text": "#1e293b",
            "--ap-shadow": "0 1px 3px rgba(15,23,42,0.08)",
            **_SEMANTIC_LIGHT,
            "--ch-chat-bg": a["soft"],
            "--ch-agent-bg": "#ffffff",
            "--ch-agent-txt": "#1e293b",
            "--ch-agent-bdr": a["edge"],
            "--ch-avatar-bg": a["edge"],
            "--ch-avatar-txt": _AVATAR_TXT_LIGHT,
        }
    else:  # light
        accent, on_accent = a["base"], "#ffffff"
        shared = {
            "--ap-bg": "#f1f2f8",
            "--ap-surface": "#ffffff",
            "--ap-surface-2": "#f8fafc",
            "--ap-text": "#1e293b",
            "--ap-muted": _MUTED_LIGHT,
            "--ap-border": "#e2e8f0",
            "--ap-header-bg": "#ffffff",
            "--ap-header-text": "#1e293b",
            "--ap-shadow": "0 1px 3px rgba(15,23,42,0.08)",
            **_SEMANTIC_LIGHT,
            "--ch-chat-bg": "#fafbff",
            "--ch-agent-bg": "#ffffff",
            "--ch-agent-txt": "#1e293b",
            "--ch-agent-bdr": "#e8ecf0",
            "--ch-avatar-bg": "#e8eaf6",
            "--ch-avatar-txt": _AVATAR_TXT_LIGHT,
        }

    return {
        **shared,
        "--ap-accent": accent,
        "--ap-on-accent": on_accent,
        # Quasar pinta por estas variáveis: redefini-las acerta botões, badges e
        # ícones de uma vez, sem disputar especificidade com as classes bg-*/text-*.
        "--q-primary": accent,
        "--q-positive": shared["--ap-success"],
        "--q-negative": shared["--ap-danger"],
        "--q-warning": shared["--ap-warning"],
        "--q-info": accent,
        "--ch-user-bg": accent,
        "--ch-user-txt": on_accent,
    }


def css_vars(key: str) -> str:
    """Bloco `:root { ... }` de uma chave de tema."""
    mode, accent = parse_key(key)
    body = ";".join(f"{k}:{v}" for k, v in tokens(mode, accent).items())
    return f":root{{{body}}}"


# --- CSS do portal --------------------------------------------------------
# Tudo lê os tokens, então uma única folha serve aos 12 temas.
PORTAL_CSS: Final[str] = """
body, .nicegui-content, .q-layout, .q-page-container, .q-page {
  background: var(--ap-bg) !important;
  color: var(--ap-text);
}
.q-header { background: var(--ap-header-bg) !important; color: var(--ap-header-text) !important;
  border-bottom: 1px solid var(--ap-border); box-shadow: none !important; }
.q-header .q-btn, .q-header .q-icon { color: var(--ap-header-text) !important; }
.ap-brand { color: var(--ap-accent) !important; }

.q-card, .q-menu, .q-tab-panel, .q-tab-panels, .q-expansion-item__content {
  background: var(--ap-surface) !important; color: var(--ap-text) !important; }
.q-card { border: 1px solid var(--ap-border); box-shadow: var(--ap-shadow) !important; }
.q-separator { background: var(--ap-border) !important; }

/* Grade de cards da lista de sistemas: 3 colunas fixas espremiam cada card
   (nome + slug, o link de navegação principal da tela) a ~115px no mobile,
   quebrando o texto em 2-3 linhas (achado do critique). Classe própria em
   vez do kwarg columns= do ui.grid — ele vira style inline, que uma media
   query não venceria sem !important. */
.af-systems-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }
@media (max-width: 1000px) {
  .af-systems-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 600px) {
  .af-systems-grid { grid-template-columns: 1fr; }
}

/* Card de sistema com capa (changes capa-e-acoes-no-card-de-sistema e status-e-capa-na-cor-do-tema, D1).
   A capa padrão sai da cor de destaque do tema (tons suaves do destaque sobre a superfície) e o nome
   usa o texto do tema: acompanha o modo e a cor escolhidos e não destoa da página. Contraste do
   nome sobre os dois pontos do gradiente testado nas 12 combinações de tema. */
.af-sys-card { padding: 0 !important; overflow: hidden; cursor: pointer; }
.af-cover { height: 7.5rem; width: 100%; display: flex; align-items: center; justify-content: center; overflow: hidden; }
.af-cover img { width: 100%; height: 100%; object-fit: cover; display: block; }
.af-cover-default {
  background: linear-gradient(135deg,
    color-mix(in srgb, var(--ap-accent) 30%, var(--ap-surface)),
    color-mix(in srgb, var(--ap-accent) 12%, var(--ap-surface)));
  color: var(--ap-text); font-weight: 700; font-size: 1.25rem; line-height: 1.3;
  text-align: center; padding: 0 1rem;
}
.af-cover-default .af-cover-name {
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical;
  overflow: hidden; overflow-wrap: anywhere;
}
.af-sys-body { padding: 0.75rem 1rem 1rem; gap: 0.5rem; }
.af-page { max-width: 90rem; margin: 0 auto; padding: 1.25rem 1.5rem 0; gap: 0.5rem; }
@media (max-width: 600px) { .af-page { padding: 1rem 0.75rem 0; } }
/* Barra lateral de Administração e Banco de dados: grupos em acordeão (changes sidebar-lateral-do-sistema,
   D1/D2, e permissoes-e-conversa-em-foco, D8). Só tokens --ap-*: o contraste acompanha o tema. No modo
   mini (.q-drawer--mini) ficam só os ícones das páginas de todos os grupos, abertos ou não. */
.af-sidebar.q-drawer__content { background: var(--ap-surface) !important; padding: 0.5rem 0; gap: 0; }
.af-nav-pages { width: 100%; }
.af-nav-group, .af-nav-item {
  display: flex; align-items: center; gap: 0.75rem; width: calc(100% - 16px); min-height: 2.75rem;
  margin: 2px 8px; padding: 0 0.75rem; border: 0; border-radius: 8px; background: transparent;
  color: var(--ap-muted); font: inherit; font-size: 0.8125rem; font-weight: 500; text-align: left; cursor: pointer;
}
.af-nav-group { color: var(--ap-text); font-weight: 600; }
.af-nav-icon { font-size: 1.375rem; flex: none; }
.af-nav-chevron { font-size: 1.25rem; transition: transform 0.15s; }
.af-nav-group[aria-expanded="true"] .af-nav-chevron { transform: rotate(180deg); }
.af-nav-group:hover, .af-nav-item:hover { background: color-mix(in srgb, var(--ap-accent) 8%, transparent); }
.af-nav-group:focus-visible, .af-nav-item:focus-visible { outline: 2px solid var(--ap-accent); outline-offset: -2px; }
.af-nav-item--on { background: color-mix(in srgb, var(--ap-accent) 14%, transparent); color: var(--ap-text); }
.af-nav-item--on .af-nav-icon { color: var(--ap-accent); }
.af-nav-closed { display: none; }
.af-nav-divider { margin: 0.5rem 0; }
.q-drawer--mini .af-nav-group, .q-drawer--mini .af-nav-label { display: none; }
.q-drawer--mini .af-nav-closed { display: block; }
.q-drawer--mini .af-nav-item { justify-content: center; width: calc(100% - 12px); padding: 0; margin: 2px 6px; }
/* Menu da engrenagem */
.af-gear-menu { min-width: 16rem; max-width: min(26rem, calc(100vw - 1rem)) !important; max-height: calc(100vh - 5rem) !important; }
.af-gear-menu .q-item { min-height: 2.5rem; align-items: center; }
.af-menu-title { padding: 0.75rem 1rem 0.25rem; font-size: 0.75rem; font-weight: 600; color: var(--ap-muted); }

/* Tela da app (change permissoes-e-conversa-em-foco, D3): conteúdo principal e painel "Sua app". Abaixo
   de 1024 px o painel sai do fluxo e abre sobre a conversa; fechado, visibility o tira do teclado. */
.af-break { overflow-wrap: anywhere; }
.af-app-layout { display: grid; grid-template-columns: minmax(0, 1fr) 23rem; gap: 1.5rem; align-items: start; }
.af-app-main { width: 100%; min-width: 0; }
.af-app-panel { display: flex; flex-direction: column; gap: 1rem; min-width: 0; padding-bottom: 1.5rem; }
.af-app-panel-head, .af-app-panel-toggle, .af-app-backdrop { display: none; }
@media (max-width: 600px) { .af-app-actions .q-btn { padding: 4px 10px; } }
.af-app-row { padding: 0.625rem 0; }
.af-app-row + .af-app-row { border-top: 1px solid var(--ap-border); }
.af-app-notice {
  padding: 0.75rem; border: 1px solid var(--ap-warning); border-radius: 8px;
  background: color-mix(in srgb, var(--ap-warning) 8%, var(--ap-surface)); color: var(--ap-text);
}
.q-dialog__inner--right:has(> .af-drawer) { padding: 0; }
.q-dialog__inner--right > .af-drawer {
  width: min(22rem, 100vw); height: 100%; max-height: 100vh !important; border-radius: 0 !important; margin: 0;
}
.af-drawer .af-nav-item { width: 100%; margin: 0; }
@media (max-width: 1023px) {
  .af-app-layout { grid-template-columns: minmax(0, 1fr); }
  .af-app-panel-toggle { display: inline-flex; }
  .af-app-panel-head { display: flex; }
  /* 2100/2050: acima do .q-header (2000) e abaixo dos diálogos do Quasar (6000) */
  .af-app-panel {
    position: fixed; top: 0; right: 0; height: 100dvh; width: min(26rem, 100vw); z-index: 2100;
    padding: 1rem; overflow-y: auto; background: var(--ap-bg); border-left: 1px solid var(--ap-border);
    box-shadow: var(--ap-shadow); visibility: hidden; transform: translateX(100%);
    transition: transform .2s ease, visibility .2s;
  }
  .af-app-panel.af-open { visibility: visible; transform: none; }
  .af-app-panel > * { flex: none; }
  .af-app-backdrop.af-open { display: block; position: fixed; inset: 0; z-index: 2050; background: rgba(15, 23, 42, 0.4); }
}
.af-section.q-tab-panels { background: transparent; }
/* Cabeçalho de página (change menu-de-administracao-no-topo, D6): ícone no destaque, título e subtítulo em
   --ap-muted (contraste testado nos 12 temas). */
.af-page-header { gap: 0.75rem; margin-bottom: 1rem; }
.af-page-header-icon { font-size: 2rem; color: var(--ap-accent); }
.af-page-title { font-size: 1.25rem; font-weight: 700; line-height: 1.3; color: var(--ap-text); }
.af-page-subtitle { font-size: 0.875rem; color: var(--ap-muted); }

/* Log de auditoria (change auditoria-em-formato-de-log, D3/D4). Só tokens --ap-*: o texto usa
   --ap-text/--ap-muted sobre --ap-surface-2 (contraste testado nos 12 temas); a gravidade vai na
   barra lateral E no texto da etiqueta, nunca só na cor. O contêiner rola; título e busca, não. */
.af-log {
  width: 100%; max-width: 64rem; max-height: 28rem; overflow-y: auto;
  background: var(--ap-surface-2); border: 1px solid var(--ap-border); border-radius: 8px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace;
  font-size: 0.8125rem; line-height: 1.5;
}
.af-log:focus-visible { outline: 2px solid var(--ap-accent); outline-offset: 2px; }
.af-log-row {
  display: flex; flex-wrap: wrap; gap: 0 0.75rem; padding: 0.25rem 0.75rem;
  border-left: 3px solid var(--ap-border); color: var(--ap-text);
}
.af-log-row + .af-log-row { border-top: 1px solid color-mix(in srgb, var(--ap-border) 50%, transparent); }
.af-log-row--info { border-left-color: var(--ap-accent); }
.af-log-row--ok { border-left-color: var(--ap-success); }
.af-log-row--warn { border-left-color: var(--ap-warning); }
.af-log-row--danger { border-left-color: var(--ap-danger); }
.af-log-ts { flex: 0 0 19ch; color: var(--ap-muted); }
.af-log-tag { flex: 0 0 auto; min-width: 12ch; font-weight: 700; }
.af-log-msg { flex: 1 1 18rem; min-width: 0; overflow-wrap: anywhere; }
.af-log-meta { color: var(--ap-muted); }
.af-log-empty { padding: 1rem 0.75rem; color: var(--ap-muted); }
/* Lista com busca e rolagem de altura fixa (change lista-de-modelos-do-provedor, D2): modelos de um
   provedor de LLM. Só tokens --ap-*; texto em --ap-text sobre --ap-surface-2 (contraste testado). */
.af-list {
  width: 100%; max-height: 14rem; overflow-y: auto;
  background: var(--ap-surface-2); border: 1px solid var(--ap-border); border-radius: 8px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace;
  font-size: 0.8125rem; line-height: 1.5;
}
.af-list:focus-visible { outline: 2px solid var(--ap-accent); outline-offset: 2px; }
.af-list-row { padding: 0.25rem 0.75rem; color: var(--ap-text); overflow-wrap: anywhere; }
.af-list-row + .af-list-row { border-top: 1px solid color-mix(in srgb, var(--ap-border) 50%, transparent); }
.af-list-row:hover { background: color-mix(in srgb, var(--ap-accent) 8%, transparent); }
.af-list-empty { padding: 1rem 0.75rem; color: var(--ap-muted); }
.af-upload { min-height: 0; max-height: 3rem; }
.af-upload .q-uploader__list, .af-upload .q-uploader__subtitle { display: none; }
/* Indicador de estado — círculo colorido com a palavra ao lado, em todo o portal (change status-e-capa-na-cor-do-tema, D2/D4): continua sendo um
   .q-badge com o texto do estado, sem fundo; o círculo (ou o ícone de arquivado) vem de ::before. */
.q-badge.af-status {
  display: inline-flex !important; align-items: center; gap: 0.4rem;
  background: transparent !important; color: var(--ap-text) !important;
  padding: 0 !important; font-size: 0.8125rem; font-weight: 500;
}
.af-status::before {
  content: ""; flex: 0 0 auto; width: 0.65rem; height: 0.65rem; border-radius: 50%;
  background: var(--ap-muted);
}
.af-status--ok::before { background: var(--ap-success); }
.af-status--warn::before { background: var(--ap-warning); }
.af-status--danger::before { background: var(--ap-danger); }
.af-status--archived::before {
  width: 0.95rem; height: 0.95rem; border-radius: 0; background: var(--ap-archived);
  -webkit-mask: url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'><path d='M20.54 5.23l-1.39-1.68C18.88 3.21 18.47 3 18 3H6c-.47 0-.88.21-1.16.55L3.46 5.23C3.17 5.57 3 6.02 3 6.5V19c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2V6.5c0-.48-.17-.93-.46-1.27zM12 17.5L6.5 12H10v-2h4v2h3.5L12 17.5zM5.12 5l.81-1h12l.94 1H5.12z'/></svg>") center / contain no-repeat;
  mask: url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'><path d='M20.54 5.23l-1.39-1.68C18.88 3.21 18.47 3 18 3H6c-.47 0-.88.21-1.16.55L3.46 5.23C3.17 5.57 3 6.02 3 6.5V19c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2V6.5c0-.48-.17-.93-.46-1.27zM12 17.5L6.5 12H10v-2h4v2h3.5L12 17.5zM5.12 5l.81-1h12l.94 1H5.12z'/></svg>") center / contain no-repeat;
}
.af-btn-off { opacity: 0.6; cursor: not-allowed !important; }

/* Tabs: inativa usa o tom secundário, ativa o destaque. O Quasar aplica
   opacity:0.85 na aba inativa por cima da cor — suficiente pra derrubar
   --ap-muted (escolhido pra ficar >=5:1 em opacidade cheia) pra 3.7:1 no modo
   claro (achado do critique: #5b6878 a 85% sobre #f1f2f8 vira #727d8b). A
   hierarquia já vem da cor (--ap-muted vs. --ap-accent); a opacidade some. */
.q-tabs { color: var(--ap-muted) !important; }
.q-tab:not(.q-tab--active) { opacity: 1 !important; }
.q-tab--active { color: var(--ap-accent) !important; }
.q-tabs .q-tab__indicator { background: var(--ap-accent) !important; }

/* Campos de formulário. O variant padrão do Quasar é só um underline e por isso
   não tem padding lateral; ao pintar o fundo ele vira caixa, então é preciso
   devolver o respiro e arredondar. O underline nativo é preto e some no escuro. */
.q-field--standard .q-field__control {
  background: var(--ap-surface-2) !important;
  padding: 0 12px !important;
  border-radius: 6px 6px 0 0 !important; }
.q-field--standard .q-field__control::before {
  border-bottom-color: var(--ap-border) !important; }
.q-field__native, .q-field__input, .q-field__prefix, .q-field__suffix { color: var(--ap-text) !important; }
.q-field__label, .q-field__marginal { color: var(--ap-muted) !important; }

/* Tabelas / listas. */
.q-table, .q-table tbody td, .q-table thead th { background: var(--ap-surface) !important; color: var(--ap-text) !important; }
.q-table thead th { color: var(--ap-muted) !important; }
.q-item { color: var(--ap-text) !important; }
.q-item__label, .q-item__label--caption { color: var(--ap-text) !important; }
/* Árvore da aba Editor: o Quasar fixa a cor da .q-tree na própria raiz
   (preto) e só troca com body--dark, que este tema não usa. O rótulo do
   nó é um div sem classe, então a correção precisa ser na raiz da árvore. */
.q-tree { color: var(--ap-text) !important; }
.q-tree .q-tree__icon { color: var(--ap-text) !important; }
.q-tree .q-tree__node-header-content div { color: var(--ap-text) !important; }
.q-tree .q-tree__node--selected .q-tree__node-header-content {
  color: var(--ap-accent) !important; }
.q-tree .q-tree__node--selected .q-tree__node-header-content div {
  color: var(--ap-accent) !important; }

/* As utilitárias de cor do Tailwind quebrariam no modo escuro (vermelho escuro
   sobre fundo escuro, p.ex.): mapeia todas para tokens que acompanham o modo. */
.text-gray-300, .text-gray-400, .text-gray-500, .text-gray-600, .text-gray-700, .text-gray-800 {
  color: var(--ap-muted) !important; }
.text-red-400, .text-red-500, .text-red-600, .text-red-700 { color: var(--ap-danger) !important; }
.text-green-600, .text-green-700 { color: var(--ap-success) !important; }
.text-amber-600, .text-amber-700, .text-orange-600, .text-orange-700 { color: var(--ap-warning) !important; }
/* Os cards de gate/pergunta no chat usam o prop text-color do Quasar
   (ex.: ui.chat_message(...).props("text-color=green-10")), que gera estas
   classes fixas da paleta do Quasar — nunca foram pensadas pro tema escuro
   (green-10/blue-10 são tons escuros, pra fundo claro) e ficavam ilegíveis
   sobre a bolha escura do agente (achado ao vivo). Mesmo tratamento acima.

   Precisam de `@layer theme` (não só !important solto): o NiceGUI declara
   `@layer theme, base, quasar, nicegui, components, utilities, overrides,
   quasar_importants` no documento, e `.text-blue-10` etc. do próprio Quasar
   vivem dentro da layer `quasar_importants` com `!important`. Pela regra de
   cascata de layers, `!important` inverte a ordem (layer mais cedo vence) E
   qualquer coisa fora de layer nenhuma perde pra qualquer layer nomeada —
   aumentar especificidade sozinho não resolve, confirmado ao vivo (achado do
   critique: contraste 1.69:1 na "PERGUNTA DO AGENTE" no modo escuro, o
   `.text-blue-10` cru do Quasar vencendo mesmo com um seletor mais
   específico aqui). `theme` é a primeira layer declarada, então ganha de
   `quasar_importants` (a última) nessa inversão. */
@layer theme {
  .text-red-10 { color: var(--ap-danger) !important; }
  .text-orange-10 { color: var(--ap-warning) !important; }
  .text-green-10 { color: var(--ap-success) !important; }
  .text-blue-10 { color: var(--ap-accent) !important; }
  /* Mesmo card, metade do problema (achado de uma segunda rodada de
     critique): o fundo (`bg-color=orange-2` etc., mesmo prop do Quasar que
     gera o text-color acima) sofre do mesmo empate de layer — sem isto,
     fica o pastel claro cru do Quasar atrás de QUALQUER tema, inclusive o
     escuro. Em vez de tingir o fundo por classe (exigiria 4 tokens `-bg`
     novos), reusa a superfície neutra do tema — mesmo padrão já usado nas
     notificações (`.q-notification.ap-notify`, abaixo): o fundo é neutro,
     o significado semântico mora só na cor do texto (já corrigida acima). */
  .bg-red-2, .bg-orange-2, .bg-green-2, .bg-blue-2 { background: var(--ap-surface-2) !important; }
}
.bg-red-50 { background: var(--ap-danger-bg) !important; }
.border-red-300, .border-red-400 { border-color: var(--ap-danger-border) !important; }
.border-orange-400 { border-color: var(--ap-warning) !important; }
.text-blue-700 { color: var(--ap-accent) !important; }
.border-blue-400 { border-color: var(--ap-accent) !important; }
.bg-white { background: var(--ap-surface) !important; }
.text-primary { color: var(--ap-accent) !important; }

/* Notificações: o padrão do Quasar põe texto branco sobre ciano (1.9:1) e verde
   (2.4:1). Aqui o fundo é a superfície do tema e a cor semântica vai para o
   ícone e para a barra lateral, o que mantém o significado e a legibilidade.
   O seletor composto é preciso de propósito: precisa vencer o .text-white que
   o Quasar aplica na raiz da notificação. */
.q-notification.ap-notify {
  background: var(--ap-surface) !important; color: var(--ap-text) !important;
  border: 1px solid var(--ap-border) !important; border-left-width: 4px !important;
  box-shadow: var(--ap-shadow) !important; }
.q-notification.ap-notify .q-notification__message { color: var(--ap-text) !important; }
/* Mais específicas que a regra base acima, senão o `border` dela vence a barra. */
.q-notification.ap-notify.ap-notify--info { border-left-color: var(--ap-accent) !important; }
.q-notification.ap-notify.ap-notify--positive { border-left-color: var(--ap-success) !important; }
.q-notification.ap-notify.ap-notify--negative { border-left-color: var(--ap-danger) !important; }
.q-notification.ap-notify.ap-notify--warning { border-left-color: var(--ap-warning) !important; }
.ap-notify--info .q-icon { color: var(--ap-accent) !important; }
.ap-notify--positive .q-icon { color: var(--ap-success) !important; }
.ap-notify--negative .q-icon { color: var(--ap-danger) !important; }
.ap-notify--warning .q-icon { color: var(--ap-warning) !important; }

/* Texto sobre preenchimentos coloridos. O Quasar assume branco, mas no modo
   escuro o destaque e as semânticas são tons claros — branco cai para ~3:1.
   Cada preenchimento usa o seu par "on-". O seletor desce até os filhos de
   propósito: na raiz do botão a regra perde para o .text-white do Quasar,
   mas a descendente vence. */
.q-btn.bg-primary, .q-badge.bg-primary, .q-chip.bg-primary,
.q-btn.bg-primary .q-btn__content, .q-btn.bg-primary .q-btn__content *,
.q-badge.bg-primary *, .q-chip.bg-primary * { color: var(--ap-on-accent) !important; }
.q-btn.bg-positive, .q-badge.bg-positive, .q-chip.bg-positive,
.q-btn.bg-positive .q-btn__content, .q-btn.bg-positive .q-btn__content *,
.q-badge.bg-positive *, .q-chip.bg-positive * { color: var(--ap-on-success) !important; }
.q-btn.bg-negative, .q-badge.bg-negative, .q-chip.bg-negative,
.q-btn.bg-negative .q-btn__content, .q-btn.bg-negative .q-btn__content *,
.q-badge.bg-negative *, .q-chip.bg-negative * { color: var(--ap-on-danger) !important; }
.q-btn.bg-warning, .q-badge.bg-warning, .q-chip.bg-warning,
.q-btn.bg-warning .q-btn__content, .q-btn.bg-warning .q-btn__content *,
.q-badge.bg-warning *, .q-chip.bg-warning * { color: var(--ap-on-warning) !important; }

/* Badges neutros do Quasar (grey/blue-grey) ficavam branco sobre cinza médio. */
.q-badge.bg-grey, .q-badge.bg-blue-grey, .q-chip.bg-grey, .q-chip.bg-blue-grey {
  background: var(--ap-surface-2) !important; color: var(--ap-text) !important;
  border: 1px solid var(--ap-border) !important; }

/* Aviso de conexão perdida do NiceGUI: o fundo branco é dele, mas o texto herda
   o do tema — no modo escuro isso dava claro sobre branco. Mesmo tratamento das
   notificações. */
.nicegui-error-popup {
  background: var(--ap-surface) !important; color: var(--ap-text) !important;
  border: 1px solid var(--ap-border) !important;
  border-left: 4px solid var(--ap-warning) !important;
  box-shadow: var(--ap-shadow) !important; }
.nicegui-error-popup .q-icon, .nicegui-error-popup svg { color: var(--ap-warning) !important; }

/* Indicador de disponibilidade do agente: verde parado quando livre, âmbar
   pulsando quando há trabalho em curso. */
.ap-dot { width: 9px; height: 9px; border-radius: 50%; flex: none; display: inline-block;
  background: var(--ap-success); transition: background 200ms ease; }
.ap-dot--busy { background: var(--ap-warning); animation: ap-pulse 1.4s ease-in-out infinite; }
@keyframes ap-pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.4; transform: scale(0.72); }
}
@media (prefers-reduced-motion: reduce) { .ap-dot--busy { animation: none; } }

/* Seletor de tema na topbar: o botão do Quasar traz padding/altura próprios,
   então as medidas precisam vencer para o swatch sair redondo. */
.ap-swatch { width: 24px !important; height: 24px !important;
  min-width: 24px !important; min-height: 24px !important;
  padding: 0 !important; border-radius: 50% !important; }
.ap-swatch .q-btn__content { display: none; }
.ap-swatch--on { box-shadow: 0 0 0 2px var(--ap-surface), 0 0 0 4px var(--ap-text) !important; }
"""

# --- CSS do chat ----------------------------------------------------------
CHAT_CSS: Final[str] = """
.af-chat-scroll, .af-chat-scroll .q-scrollarea__content {
  background: var(--ch-chat-bg) !important; }
.af-chat-scroll { height: clamp(18rem, calc(100vh - 24rem), 56rem); }
.af-chat-scroll { border: 1px solid var(--ap-border) !important; border-radius: 14px !important; }

/* O `.q-scrollarea__content` do log cresce pra caber o conteúdo (é assim que
   a QScrollArea sabe que precisa rolar) — sem travar a largura em 100%, uma
   bolha de mensagem um pouco mais longa empurrava o conteúdo da área de
   scroll pra mais largo que a viewport, cortando a mensagem fora da tela em
   vez de quebrar linha (achado ao vivo, mais grave no mobile: bolha e
   resultado de comando ficavam ilegíveis sem rolar na horizontal). O Quasar
   já tem `word-break: break-word` em `.q-message-text`, então só faltava a
   largura disponível ser real. */
.af-chat-scroll .q-scrollarea__content { max-width: 100%; }

/* Bloco ```código``` dentro de uma resposta markdown (ex.: saída de um
   comando): `<pre>` tem `white-space: pre` por padrão — não quebra linha,
   então ainda estourava a bolha mesmo com o fix acima. Rolagem própria,
   contida no bloco (comportamento esperado pra código), em vez de crescer e
   levar a bolha/página inteira junto. */
.q-message-text pre { max-width: 100%; overflow-x: auto; }

/* ui.markdown (resposta do agente) gera <h1>-<h6> pra qualquer "#"/"##" no
   texto, sem limite de tamanho — um título de arquivo virava um heading de
   ~40px dentro da bolha, dominando a leitura e, pior ainda, contrariando a
   própria regra do DESIGN.md ("Sem Display Rule": nenhum papel
   display/headline neste produto Operate). Trava no mesmo peso do título da
   tela (DESIGN.md "Title": ~14px/500) — chamativo o bastante pra marcar
   ênfase, sem virar manchete. */
.q-message-text h1, .q-message-text h2, .q-message-text h3,
.q-message-text h4, .q-message-text h5, .q-message-text h6 {
  font-size: 0.875rem !important; font-weight: 600 !important;
  line-height: 1.4 !important; margin: 4px 0 !important; }

/* Sem as "setas" padrão do Quasar: o visual é de cartão. */
.q-message-text::before, .q-message-text::after { display: none !important; }

/* A coluna do NiceGUI usa align-items:flex-start, então a bolha do usuário
   precisa se alinhar sozinha à direita. */
.q-message-sent { align-self: flex-end !important; }
.q-message-received { align-self: flex-start !important; }

.q-message-received .q-message-text--received {
  background: var(--ch-agent-bg) !important; color: var(--ch-agent-txt) !important;
  border: 1px solid var(--ch-agent-bdr) !important;
  border-radius: 4px 16px 16px 16px !important;
  box-shadow: var(--ap-shadow) !important; padding: 10px 14px !important; }

/* O Quasar fixa color:#000 neste div interno, que vence a cor da bolha e deixa
   o texto do agente preto no fundo escuro. Os filhos herdam daqui. */
.q-message-text-content--received { color: var(--ch-agent-txt) !important; }
.q-message-text-content--sent { color: var(--ch-user-txt) !important; }

.q-message-sent .q-message-text--sent {
  background: var(--ch-user-bg) !important; color: var(--ch-user-txt) !important;
  border-radius: 16px 16px 4px 16px !important;
  padding: 10px 14px !important; }
.q-message-sent .q-message-text--sent > div { color: var(--ch-user-txt) !important; }

.q-message-avatar { width: 34px !important; height: 34px !important; min-width: 34px !important; }
.q-message-name { font-size: 11px !important; color: var(--ap-muted) !important; margin-bottom: 3px !important; }

.af-chat-input .q-field__control { border-radius: 22px !important; background: var(--ap-surface-2) !important;
  padding: 0 16px !important; border: 1px solid var(--ap-border) !important; }
.af-chat-send { background: var(--ap-accent) !important; color: var(--ap-on-accent) !important; }
.af-cmd-menu { background: var(--ap-surface); border: 1px solid var(--ap-border); border-radius: 12px;
  box-shadow: var(--ap-shadow); max-height: 240px; overflow-y: auto; padding: 4px; gap: 0 !important; }
.af-cmd-item { padding: 6px 10px; border-radius: 8px; cursor: pointer; flex-wrap: nowrap; }
.af-cmd-item:hover, .af-cmd-item--on { background: var(--ap-surface-2); }
.af-cmd-name { color: var(--ap-text); font-weight: 600; font-family: ui-monospace, monospace; white-space: nowrap; }
.af-cmd-desc { color: var(--ap-muted); font-size: 0.8rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.af-chat-send .q-icon { color: var(--ap-on-accent) !important; }

/* Título longo com reticências: o texto do Quasar mora em `.q-btn__content > .block`, não no botão. */
.af-session-btn .q-btn__content { min-width: 0; flex-wrap: nowrap; }
.af-session-btn .q-btn__content > .block {
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }

/* Lista de conversas: gaveta sobre o conteúdo em qualquer largura. 2100/2050 ficam acima do .q-header
   do NiceGUI (2000); fechada, visibility a tira da ordem do teclado. */
.af-chat-sidebar {
  position: fixed; top: 0; left: 0; height: 100dvh; width: min(20rem, 90vw); z-index: 2100;
  display: flex; flex-direction: column; gap: 0.75rem; padding: 1rem 0.75rem; overflow-y: auto;
  background: var(--ap-surface); border-right: 1px solid var(--ap-border); box-shadow: var(--ap-shadow);
  visibility: hidden; transform: translateX(-100%); transition: transform .2s ease, visibility .2s;
}
.af-chat-sidebar.af-open { visibility: visible; transform: none; }
.af-chat-backdrop { display: none; }
.af-chat-backdrop.af-open { display: block; position: fixed; inset: 0; z-index: 2050; background: rgba(15, 23, 42, 0.4); }
@media (prefers-reduced-motion: reduce) { .af-chat-sidebar, .af-app-panel, .af-nav-chevron { transition: none; } }
"""


def head_html(key: str) -> str:
    """Tokens do usuário + folhas do portal/chat, emitidos no head (sem flash)."""
    return (
        f'<style id="aidb-theme">{css_vars(key)}</style>'
        f"<style>{PORTAL_CSS}{CHAT_CSS}</style>"
    )


def avatar_svg(bg: str, fg: str, letters: str) -> str:
    """data-URI de um avatar circular com iniciais, nas cores do tema."""
    bg, fg = bg.replace("#", "%23"), fg.replace("#", "%23")
    return (
        "data:image/svg+xml,%3Csvg width='34' height='34' xmlns='http://www.w3.org/2000/svg'%3E"
        f"%3Ccircle cx='17' cy='17' r='17' fill='{bg}'/%3E"
        "%3Ctext x='17' y='22' font-family='sans-serif' font-size='12' font-weight='700' "
        f"fill='{fg}' text-anchor='middle'%3E{letters}%3C/text%3E%3C/svg%3E"
    )
