"""Tela da app: a conversa em foco, o painel "Sua app" e, só para admins, os ajustes técnicos
(change permissoes-e-conversa-em-foco, D3/D4; specs system-navigation e system-management)."""

import json
from collections.abc import Callable
from typing import NamedTuple

from nicegui import ui

from ..rbac import can_access_system, can_configure_system, can_manage_system
from ..services import catalog, images, network_policy
from ..services.systems import (
    COVER_MAX_BYTES,
    NotPermitted,
    get_system,
    list_cover_versions,
    remove_system_cover,
    rename_system,
    revoke_inference_access,
    set_provider,
    set_system_cover,
)
from .common import checked, get_current_user, redirect_to_login, notify, render_header
from .sidebar import render_section_header
from .status import render_dot, render_status, set_dot, set_status, status_label, tone_for_color


def _catalog_provider_ids() -> list[str]:
    ids = [p["id"] for p in catalog.list_providers()]
    return ids or ["glm"]


def _catalog_models(provider_id: str, current: str | None = None) -> list[str]:
    """Modelos do provedor em ordem alfabética (a OpenRouter tem centenas); o atual entra na
    lista mesmo se saiu do catálogo, para continuar selecionado."""
    provider = catalog.get_provider(provider_id)
    models = set(provider["models"]) if provider else set()
    if current:
        models.add(current)
    return sorted(models, key=str.casefold)


class Section(NamedTuple):
    """Seção dos ajustes técnicos, montada só quando o admin a abre."""

    id: str
    label: str
    icon: str
    description: str
    build: Callable[[], None]


def technical_sections(system, user, provider_label=None) -> list[Section]:
    """Seções dos ajustes técnicos (change permissoes-e-conversa-em-foco, D4); vazio para quem não é
    admin, para que nada delas chegue ao navegador."""
    if not can_configure_system(user, system):
        return []
    deploy_only = system.kind == "deploy_only"
    git = Section(
        "repo", "Git e branches", "cloud_upload",
        "Ligação da app com o GitLab, envio das versões e solução de conflitos.",
        lambda: _render_repository(system, user),
    )
    model = [Section(
        "model", "Modelo de LLM", "bolt", "Provedor e modelo usados pelo agente e o acesso dele à inferência.",
        lambda: _render_model(system, user, provider_label),
    )]
    if deploy_only:
        from .deploy_tab import render_repository_settings

        git = Section(
            "repo", "Repositório e implantação automática", "cloud_upload",
            "Repositório GitLab de onde saem as versões, modo automático e webhook.",
            lambda: render_repository_settings(system, user),
        )
        model = []
    return [
        git, *model,
        Section("net", "Rede e domínios", "public",
                "Destinos externos que o agente e a app deste sistema podem acessar.",
                lambda: _render_network(system, user)),
        Section("editor", "Código", "code", "Arquivos do projeto gerado, só para leitura.",
                lambda: _render_editor(system, user)),
        Section("audit", "Auditoria", "shield",
                "Comandos SQL bloqueados ou aprovados, alterações registradas, chamadas a APIs externas e uso de tokens.",
                lambda: _render_audit(system)),
        Section("lifecycle", "Arquivar e excluir", "archive",
                "Tira a app do ar ou apaga tudo dela. Só para administradores.",
                lambda: _render_lifecycle(system, user)),
    ]


def open_section(requested: str | None, sections: list[Section]) -> Section | None:
    """Seção pedida em `?tab=`. Id antigo, desconhecido ou de quem não tem acesso abre a tela principal."""
    return next((s for s in sections if s.id == requested), None)


def register() -> None:
    @ui.page("/systems/{system_id}")
    def system_page(system_id: str) -> None:
        user = get_current_user()
        if user is None:
            redirect_to_login()
            return
        system = get_system(system_id)
        if system is None or not can_access_system(user, system.id):
            ui.label("Sistema não encontrado ou acesso negado.").classes("text-red-600 m-8")
            return

        managed = can_manage_system(user, system)
        configure = can_configure_system(user, system)
        actions: dict = {}

        render_header(user)
        with ui.column().classes("af-page w-full"):
            with ui.row().classes("items-center gap-1 text-sm"):
                ui.link("Sistemas", "/").classes("text-gray-500")
                ui.icon("chevron_right").classes("text-gray-500 text-sm")
                breadcrumb_label = ui.label(system.name).classes("text-gray-300")
            with ui.row().classes("w-full items-center justify-between gap-2"):
                with ui.column().classes("gap-1 min-w-0"):
                    with ui.row().classes("items-center gap-1 no-wrap"):
                        name_label = ui.label(system.name).classes("text-2xl font-bold af-break").props(
                            "data-testid=system-title"
                        )
                        if managed:
                            ui.button(icon="edit", on_click=lambda: actions["edit"]()).props(
                                'flat dense round aria-label="Editar nome e capa" data-testid=edit-identity'
                            ).tooltip("Editar nome e capa")
                    provider_label = None
                    with ui.row().classes("items-center"):
                        ui.label(f"/{system.slug}").classes("text-gray-500")
                        status_badge = render_status(system.status.value)
                        if system.kind == "deploy_only":
                            ui.badge("só implantação", color="grey").props("data-testid=system-kind-badge")
                        elif configure:
                            provider_label = ui.label(_provider_text(system.provider, system.model)).classes(
                                "text-sm text-gray-600"
                            ).props("data-testid=system-provider-label")
                with ui.row().classes("af-app-actions items-center gap-2"):
                    if managed:
                        panel_btn = ui.button("Sua app", icon="widgets").props(
                            "outline no-caps aria-expanded=false aria-controls=af-app-panel data-testid=open-panel"
                        ).classes("af-app-panel-toggle")
                    if configure:
                        ui.button("Ajustes técnicos", icon="tune", on_click=lambda: actions["technical"]()).props(
                            "outline no-caps data-testid=technical-settings"
                        )
                    open_btn = ui.button(
                        "Abrir app", icon="open_in_new",
                        on_click=lambda: ui.navigate.to(f"/entry/{system.slug}", new_tab=True),
                    ).props("unelevated data-testid=open-app")
            open_btn.set_visibility(system.status.value == "active")
            content = ui.element("div").classes("w-full")

        def refresh_status() -> None:
            fresh = get_system(system.id)
            if fresh is None:
                return
            if status_badge.text != status_label(fresh.status.value):
                set_status(status_badge, fresh.status.value)
            open_btn.set_visibility(fresh.status.value == "active")

        ui.timer(2.0, refresh_status)

        if not managed:
            return
        actions["edit"] = _identity_dialog(system, user, name_label, breadcrumb_label)
        with content:
            _render_workspace(system, user, technical_sections(system, user, provider_label), actions, panel_btn)


def _provider_text(provider: str, model: str) -> str:
    return f"provedor: {provider} / modelo: {model}"


def _set_tab(section_id: str | None) -> None:
    ui.run_javascript(
        "const u = new URL(location.href);"
        + (f"u.searchParams.set('tab', {json.dumps(section_id)});" if section_id else "u.searchParams.delete('tab');")
        + "history.replaceState(null, '', u);"
    )


def _render_workspace(system, user, sections: list[Section], actions: dict, panel_btn) -> None:
    """Conteúdo principal (a conversa ou, na app só implantação, as versões) com o painel "Sua app" ao
    lado, e a seção técnica aberta no lugar dos dois (change permissoes-e-conversa-em-foco, D3/D4)."""
    from .app_panel import render_databases_card, render_publication_card, render_versions_card

    deploy_only = system.kind == "deploy_only"
    query = ui.context.client.request.query_params
    state: dict = {"main_built": False, "panel_open": False}
    back_label = "Voltar às versões" if deploy_only else "Voltar à conversa"

    def build_main() -> None:
        state["main_built"] = True
        main_view.clear()
        with main_view:
            if deploy_only:
                from .deploy_tab import render_versions

                render_versions(system, user, open_repository)
            else:
                from .chat import render_chat

                # conversa ativa e estado do Debug gravados na URL por _sync_url (ver chat.py):
                # sobrevivem ao reload que trocar de tema força
                render_chat(system, user, query.get("session"), query.get("debug") == "1")

    def show_main() -> None:
        section_view.clear()
        section_view.set_visibility(False)
        layout.set_visibility(True)
        panel_btn.set_visibility(True)
        # na app só implantação o que o admin acabou de configurar muda as versões mostradas
        if not state["main_built"] or deploy_only:
            build_main()

    def show_section(section: Section) -> None:
        close_panel()
        layout.set_visibility(False)
        panel_btn.set_visibility(False)
        section_view.clear()
        section_view.set_visibility(True)
        with section_view:
            ui.button(back_label, icon="arrow_back", on_click=lambda: (show_main(), _set_tab(None))).props(
                "flat no-caps data-testid=back-to-app"
            )
            with ui.column().classes("w-full gap-0").props(f"data-testid=section-{section.id}"):
                render_section_header(section.label, section.icon, section.description)
                section.build()

    def open_by_id(section_id: str) -> None:
        section = open_section(section_id, sections)
        if section is not None:
            show_section(section)
            _set_tab(section.id)

    open_repository = (lambda: open_by_id("repo")) if sections else None

    section_view = ui.column().classes("w-full gap-2")
    section_view.set_visibility(False)
    with ui.element("div").classes("af-app-layout w-full") as layout:
        main_view = ui.column().classes("af-app-main gap-4")
        backdrop = ui.element("div").classes("af-app-backdrop")
        with ui.element("aside").classes("af-app-panel").props(
            'id=af-app-panel tabindex=-1 aria-label="Sua app" data-testid=app-panel'
        ) as panel:
            with ui.row().classes("af-app-panel-head w-full items-center justify-between no-wrap"):
                ui.label("Sua app").classes("font-semibold")
                close_btn = ui.button(icon="close").props(
                    'flat dense round aria-label="Fechar o painel" data-testid=close-panel'
                )
            render_databases_card(system, user)
            if not deploy_only:
                render_publication_card(system, user, open_repository)
                render_versions_card(system, user)

    def open_panel() -> None:
        state["panel_open"] = True
        panel.classes(add="af-open")
        backdrop.classes(add="af-open")
        panel_btn.props("aria-expanded=true")
        # depois de o painel aparecer: um elemento oculto não recebe foco
        ui.run_javascript(f"setTimeout(() => getElement({close_btn.id}).$el.focus(), 60)")

    def close_panel(refocus: bool = False) -> None:
        if not state["panel_open"]:
            return
        state["panel_open"] = False
        panel.classes(remove="af-open")
        backdrop.classes(remove="af-open")
        panel_btn.props("aria-expanded=false")
        if refocus:
            ui.run_javascript(f"getElement({panel_btn.id}).$el.focus()")

    panel_btn.on_click(open_panel)
    close_btn.on_click(lambda: close_panel(refocus=True))
    backdrop.on("click", lambda: close_panel(refocus=True))
    panel.on("keydown.esc", lambda: close_panel(refocus=True))

    if sections:
        with ui.dialog().props("position=right full-height") as drawer, ui.card().classes("af-drawer").props(
            'role=navigation aria-label="Ajustes técnicos"'
        ):
            ui.label("Ajustes técnicos").classes("font-semibold")
            ui.label("Só administradores veem esta parte.").classes("text-sm text-gray-600")
            with ui.column().classes("w-full gap-1"):
                for section in sections:
                    with ui.element("button").classes("af-nav-item").props(
                        f"type=button data-testid=tech-{section.id}"
                    ).on("click", lambda sid=section.id: (drawer.close(), open_by_id(sid))):
                        ui.icon(section.icon).classes("af-nav-icon")
                        ui.label(section.label).classes("af-nav-label")
        actions["technical"] = drawer.open

    initial = open_section(query.get("tab"), sections)
    if initial is not None:
        show_section(initial)
    else:
        show_main()


def _identity_dialog(system, user, name_label, breadcrumb_label) -> Callable[[], None]:
    """Nome e capa da app, pelo lápis do cabeçalho. Devolve a função que abre o diálogo."""
    with ui.dialog() as dialog, ui.card().classes("w-[34rem] max-w-full"):
        ui.label("Nome e capa da app").classes("font-semibold text-lg")
        name_input = ui.input("Nome").classes("w-full").props("data-testid=rename-system-name")
        _render_cover_section(system, user)

        @checked
        def save() -> None:
            new_name = (name_input.value or "").strip()
            if not new_name:
                notify("Informe o nome da app.", "warning")
                return
            if new_name != system.name:
                rename_system(system, new_name, user)
                system.name = new_name
                name_label.set_text(new_name)
                breadcrumb_label.set_text(new_name)
                notify("Nome alterado.", "positive")
            dialog.close()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=dialog.close).props("flat")
            ui.button("Salvar", icon="save", on_click=save).props("data-testid=confirm-rename-system")

    def open_dialog() -> None:
        name_input.set_value(system.name)
        dialog.open()

    return open_dialog


def _render_audit(system) -> None:
    from .external_apis_system import render_external_api_calls

    agent = system.kind != "deploy_only"
    if agent:
        _render_gate_history(system)
    _render_management_audit(system)
    render_external_api_calls(system)
    if agent:
        _render_usage(system)


def _render_cover_section(system, user) -> None:
    """Capa do sistema: pré-visualização, envio e remoção (change capa-e-acoes-no-card-de-sistema, D5).

    O limite e o `accept` do componente são só conforto de UX; o serviço valida de novo."""
    ui.label("Capa do sistema").classes("font-semibold mt-2")
    ui.label(
        "Aparece no card da lista de sistemas. Sem imagem, o card mostra o gradiente padrão com o nome do sistema."
    ).classes("text-xs text-gray-500")

    with ui.row().classes("items-start gap-4 mb-4"):
        preview = ui.element("div").classes("af-cover").style("width: 16rem; height: 6rem; border-radius: 8px").props(
            "data-testid=cover-preview"
        )
        with ui.column().classes("gap-1"):
            upload = ui.upload(
                label="Enviar imagem",
                auto_upload=True,
                max_files=1,
                max_file_size=COVER_MAX_BYTES,
                on_upload=lambda e: handle_upload(e),
                on_rejected=lambda: (
                    notify("Arquivo recusado: use PNG, JPEG ou WebP de até 2 MB.", kind="negative"),
                    upload.reset(),
                ),
            ).classes("af-upload w-64").props(
                'accept=".png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp" flat bordered data-testid=cover-upload'
            )
            remove_btn = ui.button("Remover capa", icon="delete", on_click=lambda: do_remove()).props(
                "dense outline data-testid=cover-remove"
            )
            ui.label("PNG, JPEG ou WebP, até 2 MB.").classes("text-xs text-gray-500")

    def refresh_preview() -> None:
        version = list_cover_versions([system.id]).get(system.id)
        preview.clear()
        with preview:
            if version is None:
                preview.classes(add="af-cover-default")
                ui.label(system.name).classes("af-cover-name")
            else:
                preview.classes(remove="af-cover-default")
                img = ui.element("img")
                img.props["src"] = f"/systems/{system.id}/cover?v={version}"
                img.props["alt"] = f"Capa de {system.name}"
        remove_btn.set_visibility(version is not None)

    async def handle_upload(e) -> None:
        data = await e.file.read()
        try:
            set_system_cover(system, data, user)
        except (images.ImageTooLarge, images.InvalidImage, NotPermitted) as exc:
            notify(str(exc), kind="negative")
        else:
            notify("Capa atualizada.", kind="positive")
        upload.reset()
        refresh_preview()

    def do_remove() -> None:
        try:
            remove_system_cover(system, user)
        except NotPermitted as exc:
            notify(str(exc), kind="negative")
            return
        notify("Capa removida; o card volta ao gradiente padrão.", kind="positive")
        refresh_preview()

    refresh_preview()


def _render_model(system, user, provider_label) -> None:
    """Provedor e modelo do agente e o acesso dele à inferência (spec system-management)."""
    provider_select = ui.select(_catalog_provider_ids(), value=system.provider, label="Provedor").classes("w-80").props("data-testid=edit-provider-select")
    # with_input: digitar filtra a lista (busca por trecho do nome, ex.: "glm" ou "sonnet")
    model_select = ui.select(
        _catalog_models(system.provider, system.model), value=system.model, label="Modelo (digite para buscar)",
        with_input=True,
    ).classes("w-80").props("data-testid=edit-model-select")

    def on_provider_change() -> None:
        model_select.set_options(_catalog_models(provider_select.value), value=None)

    provider_select.on_value_change(on_provider_change)
    provider_feedback = ui.label("").classes("text-sm")

    @checked
    def do_save_provider() -> None:
        if not model_select.value:
            provider_feedback.classes(remove="text-green-600", add="text-red-600").set_text(
                "escolha um modelo (se a lista estiver vazia, cadastre/descubra modelos em Administração → Provedores de LLM)"
            )
            return
        set_provider(system.id, provider_select.value, model_select.value, actor=user)
        if provider_label is not None:
            provider_label.set_text(_provider_text(provider_select.value, model_select.value))
        system.provider, system.model = provider_select.value, model_select.value
        provider_feedback.set_text("")
        notify("Modelo salvo. As próximas mensagens da conversa já o usam.", "positive")

    ui.button("Salvar", icon="save", on_click=do_save_provider).props("data-testid=confirm-provider")

    ui.label("Acesso à inferência").classes("font-semibold mt-6")
    ui.label(
        "Revogar troca o token do sistema e recria o container: execuções em andamento são interrompidas."
    ).classes("text-sm text-gray-600")
    with ui.dialog() as revoke_dialog, ui.card().classes("w-96"):
        ui.label("Revogar acesso de inferência").classes("font-semibold text-lg")
        ui.label(
            "O token atual do sistema deixa de valer e um novo é gerado. "
            "O container será recriado com o novo token; execuções em andamento serão interrompidas."
        ).classes("text-sm text-gray-600")
        revoke_feedback = ui.label("").classes("text-sm")

        def do_revoke() -> None:
            try:
                revoke_inference_access(system.id, actor=user)
            except Exception as exc:  # noqa: BLE001 - feedback direto ao operador
                revoke_feedback.classes(remove="text-green-600", add="text-red-600").set_text(str(exc))
                return
            revoke_dialog.close()
            notify("Acesso de inferência revogado; o container será recriado com o novo token.", kind="positive")

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=revoke_dialog.close).props("flat")
            ui.button("Revogar acesso", icon="key_off", on_click=do_revoke).props("color=negative data-testid=confirm-revoke-access")

    def open_revoke_dialog() -> None:
        revoke_feedback.set_text("")
        revoke_dialog.open()

    ui.button("Revogar acesso de inferência", icon="key_off", on_click=open_revoke_dialog).props(
        "color=negative outline data-testid=revoke-access"
    )


def _render_network(system, user) -> None:
    """Rede de saída e lista de domínios do modo restrito do proxy HTTP(S) (changes
    agent-https-forward-proxy, D7/D8, e add-deploy-only-system, D2). A lista pode ser editada com o
    modo restrito desligado."""
    deploy_only = system.kind == "deploy_only"
    if deploy_only:
        off_notice = "desabilitado — nenhum destino externo é liberado, nem os registros de pacote"
        internet_help = (
            "Desligado, o proxy de saída não libera nenhum destino externo, nem os registros de pacote: "
            "uma versão que muda o uv.lock não consegue ser implantada."
        )
        restricted_help = (
            "Ligado, substitui a allow-list padrão (registros de pacote) pela lista "
            "abaixo: só ela passa a valer. Para implantar uma versão que muda o uv.lock, inclua pypi.org e "
            "files.pythonhosted.org."
        )
    else:
        off_notice = "desabilitado — só o broker de inferência continua alcançável"
        internet_help = (
            "Desligado, o proxy de saída não libera nenhum destino externo; o broker de inferência "
            "(quando habilitado) não é afetado — ele nunca passa por este proxy."
        )
        restricted_help = (
            "Ligado, substitui a allow-list padrão (provedor de LLM/broker + registros de pacote) "
            "pela lista abaixo: só ela passa a valer."
        )

    def network_switch(label: str, help_text: str, attribute: str, setter, on_text: str, off_text: str, testid: str) -> None:
        def changed(e) -> None:
            if e.value == getattr(system, attribute):
                return
            try:
                setter(system.id, e.value, actor=user)
            except NotPermitted as exc:
                notify(str(exc), "negative")
                switch.set_value(getattr(system, attribute))
                return
            setattr(system, attribute, e.value)
            notify(on_text if e.value else off_text, "positive")

        with ui.column().classes("gap-0 max-w-md"):
            switch = ui.switch(label, value=getattr(system, attribute), on_change=changed).props(f"data-testid={testid}")
            ui.label(help_text).classes("text-xs text-gray-500")

    with ui.row().classes("items-start gap-6 mb-4"):
        network_switch("Acesso à internet", internet_help, "internet_enabled", network_policy.set_internet_enabled,
                       "Acesso à internet habilitado.", f"Acesso à internet {off_notice}.", "toggle-internet-enabled")
        network_switch("Modo restrito", restricted_help, "restricted_network", network_policy.set_restricted_network,
                       "Modo restrito ligado: só os domínios da lista são liberados.",
                       "Modo restrito desligado: voltou a usar a lista padrão.", "toggle-restricted-network")

    ui.label("Domínios do modo restrito").classes("font-semibold")
    domains_box = ui.column().classes("w-full gap-1")

    def refresh_domains() -> None:
        domains_box.clear()
        domains = network_policy.list_allowed_domains(system.id)
        with domains_box:
            if not domains:
                ui.label("Nenhum domínio cadastrado.").classes("text-sm text-gray-500")
            for d in domains:
                with ui.row().classes("items-center gap-2"):
                    ui.label(d["domain"]).classes("font-mono text-sm").props("data-testid=domain-item")
                    ui.button(icon="delete", on_click=lambda d=d: remove_domain(d["id"])).props(
                        "dense outline color=negative data-testid=domain-remove"
                    ).props["aria-label"] = f"Remover {d['domain']}"

    @checked
    def remove_domain(domain_id: str) -> None:
        network_policy.remove_allowed_domain(system.id, domain_id, actor=user)
        refresh_domains()

    @checked
    def add_domain() -> None:
        value = (new_domain.value or "").strip()
        if not value:
            return
        result = network_policy.add_allowed_domain(system.id, value, actor=user)
        new_domain.set_value("")
        if result is None:
            notify(f"'{value}' já está na lista.", kind="warning")
        refresh_domains()

    with ui.row().classes("items-center gap-2 mt-2"):
        new_domain = ui.input("Novo domínio (ex.: api.exemplo.com)").classes("w-80").props("data-testid=new-domain")
        ui.button("Adicionar", icon="add", on_click=add_domain).props("data-testid=add-domain")

    refresh_domains()


def _render_lifecycle(system, user) -> None:
    """Arquivar e excluir, cada um com confirmação que diz o que acontece com a app."""
    from .databases import ConfirmDialog

    confirm = ConfirmDialog()
    archived = system.status.value == "archived"

    @checked
    def archive() -> None:
        from ..provisioning import archive_system

        archive_system(system, actor=user)
        ui.navigate.to("/")

    @checked
    def delete() -> None:
        from ..provisioning import delete_system

        delete_system(system, actor=user)
        ui.navigate.to("/")

    if archived:
        ui.label("A app está arquivada: fora do ar, com os arquivos guardados.").classes("text-sm")
        ui.button("Excluir definitivamente", icon="delete_forever", on_click=lambda: confirm.ask(
            f"Excluir {system.name}",
            "A app, os arquivos, as versões e as conversas são apagados. O histórico de auditoria, as decisões "
            "do gate e o custo ficam registrados. Não há como desfazer.",
            "Excluir definitivamente", delete,
        )).props("color=negative data-testid=delete-system")
        return
    ui.label("A app sai do ar para todos e os arquivos ficam guardados. A exclusão definitiva só aparece "
             "depois do arquivamento.").classes("text-sm max-w-3xl")
    ui.button("Arquivar sistema", icon="archive", on_click=lambda: confirm.ask(
        f"Arquivar {system.name}",
        "A app sai do ar para todos agora e some das listas. Os arquivos ficam guardados, mas o portal não "
        "oferece desarquivar.",
        "Arquivar", archive,
    )).props("color=warning outline data-testid=archive-system")


def _render_editor(system, user) -> None:
    """Aba Editor: árvore do projeto gerado (`<workspace>/app`) à esquerda,
    conteúdo somente-leitura à direita (capability workspace-viewer)."""
    from .. import workspace_files
    from . import theme as _theme

    mode, _accent = _theme.parse_key(user.theme)
    # tema do CodeMirror segue o modo do portal: sem isso, o painel aparece
    # sempre com fundo claro (basicLight), destoando do resto da página no
    # modo escuro/pastel.
    cm_theme = "vscodeDark" if mode == "dark" else "vscodeLight"

    state: dict = {"selected": None}

    with ui.splitter(value=25).classes("w-full h-[32rem]") as splitter:
        with splitter.before:
            tree_box = ui.column().classes("w-full h-full overflow-auto")
        with splitter.after:
            # no-wrap + overflow oculto: o cabeçalho do arquivo mais o editor (antes h-full) passavam da
            # altura do painel e a rolagem do painel se somava à do CodeMirror (barra dupla)
            content_box = ui.column().classes("w-full h-full pl-4 no-wrap").style("overflow: hidden")

    def render_content() -> None:
        content_box.clear()
        with content_box:
            rel_path = state["selected"]
            if rel_path is None:
                ui.label("Selecione um arquivo na árvore para ver o conteúdo.").classes("text-gray-500 text-sm")
                return
            try:
                content = workspace_files.read_file(system, rel_path)
            except (ValueError, OSError):
                ui.label("Não foi possível ler este arquivo.").classes("text-gray-500 text-sm")
                return
            if content.binary:
                with ui.card().classes("w-full border border-amber-300 bg-amber-50 p-2").props("data-testid=editor-binary-warning"):
                    ui.label(f"Pré-visualização não disponível para {rel_path} (arquivo binário ou ilegível como texto).").classes("text-xs text-amber-800 font-medium")
                return
            with ui.row().classes("w-full items-center gap-2 q-mb-sm").props("data-testid=editor-file-header"):
                ui.icon(workspace_files.icon_for(rel_path)).classes("text-sm")
                ui.label(workspace_files.display_path(rel_path)).classes("text-sm font-medium")
                if content.language:
                    ui.badge(content.language, color="grey-6").props("data-testid=editor-file-language")
            ui.codemirror(content.text or "", language=content.language, theme=cm_theme).props("data-testid=editor-content").classes("w-full").style("flex: 1 1 0; min-height: 0").disable()

    def select_file(e) -> None:
        # clicar no nome de uma pasta abre ou fecha a pasta, em vez de "selecionar" algo que
        # não tem conteúdo (antes, só a setinha abria)
        if e.value in state.get("folders", set()):
            tree = state["tree"]
            if e.value in (tree._props.get("expanded") or []):
                tree.collapse([e.value])
            else:
                tree.expand([e.value])
            tree.deselect()
            return
        state["selected"] = e.value
        render_content()

    def _folder_ids(nodes: list[dict]) -> set[str]:
        ids: set[str] = set()
        for node in nodes:
            if node.get("children"):
                ids.add(node["id"])
                ids |= _folder_ids(node["children"])
        return ids

    def _node_ids(nodes: list[dict]) -> set[str]:
        ids: set[str] = set()
        for node in nodes:
            ids.add(node["id"])
            ids |= _node_ids(node.get("children", []))
        return ids

    def refresh_tree() -> None:
        """Reconstrói a árvore a partir do workspace atual. Preserva a seleção
        (D3: `id` é o caminho relativo, estável) quando o arquivo continuar
        existindo; limpa o painel quando ele sumiu.

        Só reconstrói quando a estrutura mudar: limpar e recriar a cada 2s
        derrubava cliques que caíam num nó prestes a ser removido."""
        nodes = workspace_files.list_tree(system)
        if state["selected"] is not None and state["selected"] not in _node_ids(nodes):
            state["selected"] = None
            render_content()
        fingerprint = json.dumps(nodes, sort_keys=True)
        if fingerprint == state.get("tree_fingerprint"):
            return
        state["tree_fingerprint"] = fingerprint
        tree_box.clear()
        with tree_box:
            if not nodes:
                ui.label("Nenhum arquivo gerado ainda.").props("data-testid=editor-empty").classes("text-gray-500 text-sm")
                return
            state["folders"] = _folder_ids(nodes)
            state["tree"] = ui.tree(nodes, on_select=select_file).props("data-testid=editor-tree")

    refresh_tree()
    render_content()
    ui.timer(2.0, refresh_tree)


# Estado do vínculo com o repositório remoto, como aparece para o editor.
_REPO_STATES = {
    "synced": ("sincronizado", "positive"),
    "pending": ("envio pendente", "warning"),
    "diverged": ("divergente", "negative"),
    "error": ("erro", "negative"),
}


def _render_repository(system, user) -> None:
    """Seção Git e branches (change add-system-git-remote): vínculo do sistema com um repositório git
    remoto. Chave privada e token nunca aparecem aqui; só a chave pública e o fato de haver token."""
    from nicegui import run as _run

    from .. import git_sync
    from ..services import git_remote

    view = git_remote.ensure_remote(system, user)
    state: dict = {"pending_host": None}

    def _error(exc: Exception) -> None:
        notify(str(exc), "negative")

    # --- chave de implantação ---------------------------------------------------------------
    with ui.card().classes("w-full max-w-3xl"):
        ui.label("Chave de implantação").classes("font-semibold")
        ui.label(
            "Cadastre esta chave pública no projeto do GitLab (Configurações > Repositório > Chaves "
            "de implantação), com permissão de escrita, por alguém que pode enviar à branch de trabalho."
        ).classes("text-sm text-gray-500")
        key_area = ui.textarea(value=view["public_key"]).props("readonly outlined autogrow data-testid=repo-public-key").classes("w-full font-mono text-xs")
        fp_label = ui.label(f"Impressão digital: {view['fingerprint']}").classes("text-xs text-gray-500 font-mono")
        with ui.row().classes("gap-2"):
            ui.button("Copiar chave", icon="content_copy",
                      on_click=lambda: (ui.clipboard.write(key_area.value), notify("Chave pública copiada.", "info"))
                      ).props("outline data-testid=repo-copy-key")

            with ui.dialog() as rotate_dialog, ui.card().classes("w-96"):
                ui.label("Gerar nova chave").classes("font-semibold text-lg")
                ui.label("A chave atual deixa de ser usada. Cadastre a nova no GitLab antes do próximo envio.").classes("text-sm")

                @checked
                def do_rotate() -> None:
                    new = git_remote.rotate_key(system, user)
                    key_area.set_value(new["public_key"])
                    fp_label.set_text(f"Impressão digital: {new['fingerprint']}")
                    rotate_dialog.close()
                    notify("Nova chave gerada.", "positive")

                with ui.row().classes("w-full justify-end gap-2"):
                    ui.button("Cancelar", on_click=rotate_dialog.close).props("flat")
                    ui.button("Gerar", on_click=do_rotate).props("color=warning data-testid=repo-rotate-confirm")
            ui.button("Gerar nova chave", icon="autorenew", on_click=rotate_dialog.open).props("outline data-testid=repo-rotate-key")

    # --- endereço e branches ----------------------------------------------------------------
    with ui.card().classes("w-full max-w-3xl mt-2"):
        ui.label("Repositório").classes("font-semibold")
        url_input = ui.input("Endereço SSH do repositório", value=view["url"],
                             placeholder="git@gitlab.exemplo.com:time/app.git").classes("w-full").props("data-testid=repo-url")
        with ui.row().classes("w-full gap-2"):
            working_input = ui.input("Branch de trabalho", value=view["working_branch"]).classes("w-56").props("data-testid=repo-working-branch")
            target_input = ui.input("Branch de destino", value=view["target_branch"]).classes("w-56").props("data-testid=repo-target-branch")
        api_input = ui.input("Endereço da API do GitLab (opcional)", value=view["api_url"],
                             placeholder="derivado do endereço: https://<host>").classes("w-full").props("data-testid=repo-api-url")

        def save() -> None:
            try:
                git_remote.configure(system, user, url=url_input.value, working_branch=working_input.value,
                                     target_branch=target_input.value, api_url=api_input.value)
            except (git_remote.InvalidRemote, git_remote.NotPermitted) as exc:
                _error(exc)
                return
            notify("Repositório salvo. Teste a conexão para confirmar o servidor.", "positive")
            refresh()

        ui.button("Salvar", icon="save", on_click=save).props("data-testid=repo-save")

    # --- conexão, identidade do servidor e ativação -----------------------------------------
    with ui.dialog() as host_dialog, ui.card().classes("w-[32rem]"):
        ui.label("Confirmar o servidor").classes("font-semibold text-lg")
        ui.label("Confira se a impressão digital abaixo é a do seu GitLab antes de continuar.").classes("text-sm")
        host_fp = ui.label("").classes("font-mono text-xs").props("data-testid=repo-host-fingerprint")

        @checked
        async def confirm_host() -> None:
            git_remote.confirm_host_key(system, user, state["pending_host"])
            host_dialog.close()
            await _check_access()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=host_dialog.close).props("flat")
            ui.button("Confirmar", on_click=confirm_host).props("data-testid=repo-confirm-host")

    async def _check_access() -> None:
        try:
            branches = await _run.io_bound(git_sync.test_access, system, user)
        except (git_remote.InvalidRemote, git_sync.RemoteError) as exc:
            _error(exc)
            return
        notify("Conexão válida. Branches no remoto: " + (", ".join(branches) or "nenhuma"), "positive")
        refresh()

    @checked
    async def test_connection() -> None:
        current = git_remote.get_view(system)
        if not current or not current["url"]:
            notify("Salve o endereço do repositório antes de testar.", "warning")
            return
        try:
            scanned = await _run.io_bound(git_sync.scan_host_key, git_remote.parse_remote_url(current["url"]))
        except git_sync.RemoteError as exc:
            _error(exc)
            return
        secrets = git_remote.load_secrets(system.id)
        if secrets.host_key and set(secrets.host_key.splitlines()) & set(scanned.key.splitlines()):
            await _check_access()
            return
        state["pending_host"] = scanned.key
        host_fp.set_text("\n".join(scanned.fingerprints))
        host_dialog.open()

    async def activate() -> None:
        try:
            await _run.io_bound(git_sync.activate, system, user)
        except (git_remote.InvalidRemote, git_remote.NotPermitted, git_sync.RemoteError) as exc:
            _error(exc)
            return
        notify("Vínculo ativado.", "positive")
        refresh()

    @checked
    def deactivate() -> None:
        git_remote.set_enabled(system, user, False)
        notify("Vínculo desativado. Nada foi alterado no remoto.", "info")
        refresh()

    @checked
    async def push_now() -> None:
        result = await _run.io_bound(git_sync.push_now, system, user)
        if result and result.get("error"):
            notify(result["error"], "warning")
        elif result and result.get("sent"):
            notify(f"Enviado: {result['sent'][:8]}", "positive")
        else:
            notify("Nada a enviar.", "info")
        refresh()

    async def _guarded(fn, *args, ok: str) -> None:
        try:
            await _run.io_bound(fn, *args)
        except (git_remote.InvalidRemote, git_remote.NotPermitted, git_sync.RemoteError) as exc:
            _error(exc)
            refresh()
            return
        notify(ok, "positive")
        refresh()

    @checked
    async def sync_now() -> None:
        try:
            result = await _run.io_bound(git_sync.sync_now, system, user)
        except git_sync.UnsavedChanges as exc:
            notify(str(exc), "warning")
            refresh()
            return
        except (git_remote.InvalidRemote, git_sync.RemoteError) as exc:
            _error(exc)
            refresh()
            return
        notify("Alterações do remoto trazidas para o workspace." if result.get("integrated")
               else "Nada novo no remoto.", "positive" if result.get("integrated") else "info")
        refresh()

    # --- token de API -------------------------------------------------------------------------
    with ui.card().classes("w-full max-w-3xl mt-2"):
        ui.label("Token de API do GitLab (opcional)").classes("font-semibold")
        ui.label(
            "Usado para abrir e acompanhar o merge request de \"Enviar para aprovação\". Recomendado: token de "
            "projeto com papel Developer e escopo api. Sem token, o envio mostra o link de criação."
        ).classes("text-sm text-gray-500")
        token_status = ui.label("").classes("text-sm").props("data-testid=repo-token-status")
        with ui.row().classes("items-center gap-2"):
            token_input = ui.input("Token", password=True, password_toggle_button=False).classes("w-80").props("data-testid=repo-token")

            @checked
            def save_token() -> None:
                try:
                    git_remote.set_api_token(system, user, token_input.value)
                except git_remote.InvalidRemote as exc:
                    _error(exc)
                    return
                token_input.set_value("")
                notify("Token cadastrado.", "positive")
                refresh()

            @checked
            def remove_token() -> None:
                try:
                    git_remote.remove_api_token(system, user)
                except git_remote.InvalidRemote as exc:
                    _error(exc)
                    return
                notify("Token removido.", "info")
                refresh()

            ui.button("Salvar token", on_click=save_token).props("data-testid=repo-token-save")

            @checked
            async def test_token() -> None:
                try:
                    message = await _run.io_bound(git_sync.check_api_token, system, user)
                except git_sync.RemoteError as exc:
                    _error(exc)
                    return
                notify(message, "positive")

            test_token_btn = ui.button("Testar token", on_click=test_token).props("outline data-testid=repo-token-test")
            remove_token_btn = ui.button("Remover", on_click=remove_token).props("outline color=negative data-testid=repo-token-remove")

    # --- estado ------------------------------------------------------------------------------
    with ui.card().classes("w-full max-w-3xl mt-2"):
        ui.label("Estado").classes("font-semibold")
        with ui.row().classes("items-center gap-2"):
            state_badge = render_dot("", "neutral").props("data-testid=repo-state")
            state_detail = ui.label("").classes("text-sm").props("data-testid=repo-state-detail")
        last_sent = ui.label("").classes("text-xs text-gray-500 font-mono").props("data-testid=repo-last-sent")
        with ui.row().classes("gap-2 mt-1"):
            ui.button("Testar conexão", icon="lan", on_click=test_connection).props("outline data-testid=repo-test")
            enable_btn = ui.button("Ativar vínculo", icon="link", on_click=activate).props("data-testid=repo-enable")
            disable_btn = ui.button("Desativar vínculo", icon="link_off", on_click=deactivate).props("outline data-testid=repo-disable")
            push_btn = ui.button("Enviar agora", icon="upload", on_click=push_now).props("outline data-testid=repo-push-now")
            sync_btn = ui.button("Sincronizar agora", icon="sync", on_click=lambda: sync_now()).props("outline data-testid=repo-sync-now")

    # --- alterações não salvas (design D4) ---------------------------------------------------
    with ui.dialog() as discard_dialog, ui.card().classes("w-96"):
        ui.label("Descartar alterações não salvas").classes("font-semibold text-lg")
        ui.label("O workspace volta ao último checkpoint. As alterações sem checkpoint são perdidas.").classes("text-sm")

        async def confirm_discard() -> None:
            discard_dialog.close()
            await _guarded(git_sync.discard_unsaved, system, user, ok="Alterações descartadas e repositório sincronizado.")

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=discard_dialog.close).props("flat")
            ui.button("Descartar", on_click=confirm_discard).props("color=negative data-testid=repo-discard-confirm")

    unsaved_card = ui.card().classes("w-full max-w-3xl mt-2").props("data-testid=repo-unsaved")
    with unsaved_card:
        ui.label("Alterações não salvas").classes("font-semibold")
        ui.label(
            "O repositório remoto tem alterações novas e o workspace tem alterações sem checkpoint. "
            "O agente só volta a executar depois que você decidir o que fazer com elas."
        ).classes("text-sm")
        with ui.row().classes("gap-2"):
            ui.button("Salvar como checkpoint", icon="save",
                      on_click=lambda: _guarded(git_sync.save_unsaved, system, user, ok="Alterações salvas e repositório sincronizado.")
                      ).props("data-testid=repo-save-unsaved")
            ui.button("Descartar alterações não salvas", icon="delete_sweep", on_click=discard_dialog.open
                      ).props("outline color=negative data-testid=repo-discard-unsaved")

    # --- divergência (design D5) -------------------------------------------------------------
    with ui.dialog() as adopt_dialog, ui.card().classes("w-[32rem]"):
        ui.label("Adotar a versão do remoto").classes("font-semibold text-lg")
        ui.label("O workspace passa a ter o conteúdo da branch remota. Estes checkpoints locais, não enviados, "
                 "ficam de lado (continuam restauráveis no painel Sua app, em Versões):").classes("text-sm")
        adopt_list = ui.column().classes("gap-0").props("data-testid=repo-adopt-list")

        async def confirm_adopt() -> None:
            adopt_dialog.close()
            await _guarded(git_sync.adopt_remote, system, user, ok="Versão do remoto adotada.")

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=adopt_dialog.close).props("flat")
            ui.button("Adotar", on_click=confirm_adopt).props("color=warning data-testid=repo-adopt-confirm")

    def open_adopt() -> None:
        adopt_list.clear()
        with adopt_list:
            pending = git_sync.unsent_checkpoints(system)
            if not pending:
                ui.label("(nenhum)").classes("text-sm text-gray-500")
            for cp in pending:
                ui.label(f"{cp['git_sha'][:8]} — {cp['message'][:80]}").classes("text-sm font-mono")
        adopt_dialog.open()

    diverged_card = ui.card().classes("w-full max-w-3xl mt-2").props("data-testid=repo-diverged")
    with diverged_card:
        ui.label("Divergência com o repositório remoto").classes("font-semibold")
        diverged_text = ui.label("").classes("text-sm")
        conflict_list = ui.label("").classes("text-sm font-mono").props("data-testid=repo-conflict-files")
        with ui.row().classes("gap-2"):
            resolve_btn = ui.button("Resolver no workspace", icon="merge",
                                    on_click=lambda: _guarded(git_sync.resolve_in_workspace, system, user,
                                                              ok="Conflito levado ao workspace: peça ao agente para resolver os arquivos marcados.")
                                    ).props("data-testid=repo-resolve")
            cancel_resolve_btn = ui.button("Cancelar resolução", icon="undo",
                                           on_click=lambda: _guarded(git_sync.cancel_resolution, system, user,
                                                                     ok="Resolução cancelada.")
                                           ).props("outline data-testid=repo-cancel-resolve")
            ui.button("Adotar a versão do remoto", icon="cloud_download", on_click=open_adopt
                      ).props("outline color=warning data-testid=repo-adopt")

    def refresh() -> None:
        current = git_remote.get_view(system)
        if current is None:
            return
        token_status.set_text("Token configurado." if current["has_api_token"] else "Nenhum token configurado.")
        remove_token_btn.set_visibility(current["has_api_token"])
        test_token_btn.set_visibility(current["has_api_token"])
        if not current["enabled"]:
            set_dot(state_badge, "desativado", "neutral")
            state_detail.set_text("" if current["url"] else "Configure o endereço do repositório.")
        else:
            label, color = _REPO_STATES.get(current["state"], (current["state"], "grey"))
            set_dot(state_badge, label, tone_for_color(color))
            state_detail.set_text(current["state_detail"])
        last_sent.set_text(f"Último commit enviado: {current['last_pushed_sha'][:12]}" if current["last_pushed_sha"] else "")
        enable_btn.set_visibility(not current["enabled"] and bool(current["url"]))
        disable_btn.set_visibility(current["enabled"])
        push_btn.set_visibility(current["enabled"] and current["state"] in ("pending", "error"))
        sync_btn.set_visibility(current["enabled"] and current["state"] != "diverged")
        unsaved_card.set_visibility(current["enabled"] and current["unsaved_blocked"])
        diverged = current["enabled"] and current["state"] == "diverged"
        diverged_card.set_visibility(diverged)
        if diverged:
            conflict_list.set_text("Arquivos em conflito: " + ", ".join(current["conflict_files"]))
            diverged_text.set_text(
                "Resolução em andamento: os arquivos estão com marcas de conflito. O próximo checkpoint "
                "sem marcas conclui a integração." if current["merge_in_progress"] else
                "O remoto e o sistema alteraram os mesmos trechos. Os envios estão suspensos; o chat continua disponível."
            )
            resolve_btn.set_visibility(not current["merge_in_progress"])
            cancel_resolve_btn.set_visibility(current["merge_in_progress"])

    refresh()
    ui.timer(3.0, refresh)


def _render_management_audit(system) -> None:
    """Ações de gestão deste sistema (capability management-audit), em formato de log com busca
    e rolagem (change auditoria-em-formato-de-log)."""
    from ..services import audit
    from .audit_log import management_line, render_log

    ui.element("div").classes("mt-6")
    render_log(
        "Ações de gestão",
        "Alterações de conexões, provedor, nome e checkpoints deste sistema",
        lambda: [management_line(e) for e in audit.list_by_system(system.id, limit=MANAGEMENT_LOG_LIMIT)],
        limit=MANAGEMENT_LOG_LIMIT,
        empty_text="Nenhuma ação de gestão ainda.",
        testid="management-log",
    )


def _render_usage(system) -> None:
    from sqlalchemy import select

    from ..db import session_scope
    from ..models import AgentRun, TokenUsage

    ui.label("Uso de tokens").classes("text-lg font-semibold mt-6")
    ui.label("Consumo de LLM agrupado por execução, para acompanhar custo").classes("text-sm text-gray-500 mb-2")
    total_label = ui.label("").classes("text-sm font-semibold")
    detail_box = ui.column().classes("w-full max-w-3xl gap-2")

    def refresh_usage() -> None:
        with session_scope() as s:
            rows = s.execute(
                select(TokenUsage, AgentRun.prompt)
                .outerjoin(AgentRun, AgentRun.id == TokenUsage.run_id)
                .where(TokenUsage.system_id == system.id)
                .order_by(TokenUsage.created_at.desc())
            ).all()
        total_in = sum(usage.input_tokens for usage, _ in rows)
        total_out = sum(usage.output_tokens for usage, _ in rows)
        total_label.set_text(f"total: {total_in:,} entrada / {total_out:,} saída")

        execs: dict[str, dict] = {}
        for usage, prompt in rows:
            group = execs.setdefault(
                usage.run_id,
                {"provider": usage.provider, "model": usage.model, "email": usage.user_email, "prompt": prompt, "tin": 0, "tout": 0},
            )
            group["tin"] += usage.input_tokens
            group["tout"] += usage.output_tokens

        grand_total = total_in + total_out
        detail_box.clear()
        with detail_box:
            if not execs:
                ui.label("Nenhum uso registrado ainda.").classes("text-gray-500 text-sm")
                return
            for run_id, group in execs.items():
                used = group["tin"] + group["tout"]
                share = (used / grand_total) if grand_total else 0.0
                with ui.card().classes("w-full"):
                    with ui.row().classes("w-full items-center gap-2"):
                        ui.icon("bolt").classes("text-gray-500")
                        ui.label(f"{group['provider']}/{group['model']}").classes("font-semibold text-sm")
                        ui.label((group["prompt"] or run_id)[:80]).classes("text-sm text-gray-600")
                        ui.label(f"{used:,} tokens").classes("text-sm")
                    ui.linear_progress(value=share).classes("w-full")
                    ui.label(
                        f"{group['tin']:,} entrada / {group['tout']:,} saída · {share * 100:.0f}% do total · "
                        f"{group['email'] or 'usuário removido'}"
                    ).classes("text-xs text-gray-500")

    refresh_usage()
    ui.timer(2.0, refresh_usage)


_GATE_SEVERITY = {"bloqueada": "danger", "recusada": "warn", "aprovada": "ok", "liberada": "warn"}
GATE_LOG_LIMIT = 200
MANAGEMENT_LOG_LIMIT = 500


def _render_gate_history(system) -> None:
    """Histórico de decisões do gate (spec destructive-gate: auditoria), em formato de log com busca
    e rolagem (change auditoria-em-formato-de-log). O `data-testid` de cada linha segue
    `gate-decision:<decisão>`."""
    from .. import gate as gate_service
    from .audit_log import LogLine, format_time, render_log

    def fetch() -> list:
        lines = []
        for d in gate_service.list_decisions(system.id, limit=GATE_LOG_LIMIT):
            tag = "liberada (schema_admin)" if d["decision"] == "liberada" else d["decision"]
            sql = " ".join(d["sql"].split())
            if len(sql) > 400:
                sql = sql[:400] + "…"
            lines.append(LogLine(
                time=format_time(d["created_at"]),
                tag=tag,
                text=sql,
                meta=f"{d['origin']} · autor: {d['author_email'] or 'sistema'}",
                severity=_GATE_SEVERITY.get(d["decision"], "neutral"),
                testid=f"gate-decision:{d['decision']}",
            ))
        return lines

    render_log(
        "Gate de destrutivas",
        "Decisões sobre comandos SQL que alteram ou apagam dados",
        fetch,
        limit=GATE_LOG_LIMIT,
        empty_text="Nenhuma decisão do gate ainda.",
        testid="gate-log",
    )
