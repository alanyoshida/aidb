"""Administração de usuários, grupos, chaves de LLM, auditoria e guidelines
(specs portal-identity, llm-provider-keys, management-audit, agent-harness)."""

from zoneinfo import ZoneInfo

from nicegui import ui
from sqlalchemy import select

from .. import guidelines
from ..auth_mode import is_oidc
from ..config import get_settings
from ..db import session_scope
from ..models import System, User
from ..services import audit, branding, catalog, directory, images, provider_keys
from ..services.systems import NotPermitted
from .common import ADMIN_PAGES, get_current_user, redirect_to_login, notify, render_header
from .external_secrets_admin import render_external_secrets_panel
from .searchable_list import render_searchable_list
from .status import render_dot
from .sidebar import render_panels, render_sidebar

_USER_TYPES = ["admin", "editor", "app_user"]
AUDIT_LOG_LIMIT = 500

# Subtítulo de cada página da Administração (change menu-de-administracao-no-topo, D6)
ADMIN_PAGE_DESCRIPTIONS: dict[str, str] = {
    "users": "Contas do portal: tipo de usuário, acesso e capacidade de DB Manager.",
    "groups": "Agrupe usuários e vincule grupos a sistemas para controlar quem enxerga cada um.",
    "keys": "Chaves e modelos dos provedores de LLM usados pelos agentes dos sistemas.",
    "secrets": "Chaves de APIs externas que as apps usam pelo gateway de saída, sem que entrem no container.",
    "audit": "Registro das ações de escrita da gestão do portal.",
    "guidelines": "Regras de geração aplicadas a todos os agentes a partir das próximas execuções.",
    "brand": "Nome e logo exibidos na barra superior e na tela de login; sem logo, aparece o nome.",
}


def _system_slugs() -> list[str]:
    with session_scope() as s:
        return list(s.execute(select(System.slug).order_by(System.slug)).scalars().all())


def register() -> None:
    @ui.page("/admin")
    def admin_page() -> None:
        user = get_current_user()
        if user is None:
            redirect_to_login()
            return
        if not user.is_admin:
            render_header(user)
            ui.label("Permissão insuficiente.").classes("text-red-600 text-lg m-8")
            return

        menu: dict = {"toggle": None}

        async def toggle_menu() -> None:
            if menu["toggle"] is not None:
                await menu["toggle"]()

        render_header(user, on_menu=toggle_menu)
        builders = {
            "users": lambda: _users_panel(user),
            "groups": lambda: _groups_panel(user),
            "keys": lambda: _llm_keys_panel(user),
            "secrets": lambda: render_external_secrets_panel(user),
            "audit": _audit_panel,
            "guidelines": lambda: _guidelines_panel(user),
            "brand": lambda: _branding_panel(user),
        }
        sections = [
            (page_id, label, icon, "tab-brand" if page_id == "brand" else None, builders[page_id])
            for page_id, label, icon in ADMIN_PAGES
        ]
        with ui.column().classes("af-page w-full"):
            ui.label("Administração").classes("text-2xl font-bold")
            panels_slot = ui.element("div").classes("w-full")
        tabs, initial = render_sidebar(sections, menu, aria_label="Páginas da Administração")
        with panels_slot:
            render_panels(tabs, sections, initial, ADMIN_PAGE_DESCRIPTIONS)


def _users_panel(user: User) -> None:
    oidc_mode = is_oidc()

    def _last_login(dt) -> str:
        if dt is None:
            return "nunca entrou"
        local = dt.astimezone(ZoneInfo(get_settings().display_timezone))
        return "último login " + local.strftime("%d/%m/%Y %H:%M")

    def refresh() -> None:
        users_box.clear()
        with users_box:
            for row in directory.list_users_overview():
                email, utype, active = row["email"], row["type"], row["active"]
                with ui.card().classes("w-full").props(f"data-testid=user-card:{email}"):
                    with ui.row().classes("items-center gap-2"):
                        ui.icon("person").classes("text-gray-500")
                        ui.label(email).classes("font-semibold")
                        ui.label(utype).classes("text-xs text-gray-500")
                        render_dot("Sim" if active else "Não", "ok" if active else "neutral")
                        if row["break_glass"]:
                            ui.badge("break-glass").props("color=negative data-testid=user-breakglass")
                        if row["db_manager"]:
                            ui.badge("DB Manager").props("color=primary data-testid=user-db-manager")
                    if oidc_mode:
                        ui.label(_last_login(row["last_login_at"])).classes("text-xs text-gray-500").props(
                            "data-testid=user-last-login"
                        )
                        continue
                    if row["break_glass"]:
                        ui.label("Definido por configuração (ENV); não é editável aqui.").classes(
                            "text-xs text-gray-500"
                        )
                        continue
                    with ui.row().classes("gap-2"):
                        ui.button("Editar tipo", icon="badge", on_click=lambda e=email, t=utype: open_type_dialog(e, t)).props("dense outline data-testid=user-edit-type")
                        ui.button("Desativar" if active else "Ativar", icon="toggle_off" if active else "toggle_on", on_click=lambda e=email, a=active: toggle_active(e, a)).props("dense outline data-testid=user-toggle-active")
                        ui.button(
                            "Retirar DB Manager" if row["db_manager"] else "Tornar DB Manager", icon="storage",
                            on_click=lambda e=email, d=row["db_manager"]: toggle_db_manager(e, d),
                        ).props("dense outline data-testid=user-toggle-db-manager")
                        ui.button("Excluir", icon="delete", on_click=lambda e=email: ask_delete(e)).props("dense outline color=negative data-testid=user-delete")

    with ui.dialog() as dialog, ui.card().classes("w-96"):
        ui.label("Novo usuário").classes("font-semibold text-lg")
        email = ui.input("E-mail").classes("w-full").props("data-testid=new-user-email")
        password = ui.input("Senha", password=True).classes("w-full").props("data-testid=new-user-password")
        utype = ui.select(_USER_TYPES, value="app_user", label="Tipo").classes("w-full").props("data-testid=new-user-type")
        new_db_manager = ui.checkbox("DB Manager (gere o catálogo de bancos de dados)").props(
            "data-testid=new-user-db-manager"
        )
        feedback = ui.label("").classes("text-sm")

        def create() -> None:
            try:
                directory.create_user_as_admin(
                    email.value, password.value, utype.value, actor=user, db_manager=bool(new_db_manager.value),
                )
            except Exception as exc:
                feedback.classes(remove="text-green-600", add="text-red-600").set_text(f"falha: {exc}")
                return
            feedback.classes(remove="text-red-600", add="text-green-600").set_text("")
            refresh()
            dialog.close()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=dialog.close).props("flat")
            ui.button("Criar usuário", icon="person_add", on_click=create).props("data-testid=create-user")

    def open_create_dialog() -> None:
        email.set_value("")
        password.set_value("")
        utype.set_value("app_user")
        new_db_manager.set_value(False)
        feedback.set_text("")
        dialog.open()

    edit_target: dict = {"email": None}

    with ui.dialog() as type_dialog, ui.card().classes("w-96"):
        ui.label("Editar tipo de usuário").classes("font-semibold text-lg")
        type_select = ui.select(_USER_TYPES, label="Tipo").classes("w-full").props("data-testid=edit-user-type")

        def save_type() -> None:
            directory.update_user_type(edit_target["email"], type_select.value, user)
            refresh()
            type_dialog.close()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=type_dialog.close).props("flat")
            ui.button("Salvar", icon="save", on_click=save_type).props("data-testid=confirm-user-type")

    def open_type_dialog(target_email: str, current_type: str) -> None:
        edit_target["email"] = target_email
        type_select.set_options(_USER_TYPES, value=current_type)
        type_dialog.open()

    def toggle_active(target_email: str, active: bool) -> None:
        directory.set_user_active(target_email, not active, actor=user)
        refresh()

    def toggle_db_manager(target_email: str, current: bool) -> None:
        directory.set_db_manager(target_email, not current, user)
        refresh()

    delete_target: dict = {"email": None}

    with ui.dialog() as delete_dialog, ui.card().classes("w-96"):
        ui.label("Excluir usuário").classes("font-semibold text-lg")
        delete_message = ui.label("").classes("text-sm text-gray-600")

        def confirm_delete() -> None:
            directory.delete_user(delete_target["email"], user)
            delete_dialog.close()
            refresh()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=delete_dialog.close).props("flat")
            ui.button("Excluir", icon="delete", on_click=confirm_delete).props("color=negative data-testid=confirm-user-delete")

    def ask_delete(target_email: str) -> None:
        delete_target["email"] = target_email
        count = directory.owned_system_count(target_email)
        extra = f" {count} sistema(s) dele serão transferidos para você." if count else ""
        delete_message.set_text(f"Excluir o usuário '{target_email}'?{extra}")
        delete_dialog.open()

    if oidc_mode:
        ui.label(
            "Usuários, tipos, DB Managers e desativação são geridos pelo IdP (SSO). Aqui aparecem "
            "os que já entraram no portal."
        ).classes("text-sm text-gray-600 mb-3").props("data-testid=users-managed-by-idp")
    else:
        ui.button("Novo usuário", icon="add", on_click=open_create_dialog).classes("mb-3")
    users_box = ui.column().classes("w-full max-w-3xl gap-2")
    refresh()


def _groups_panel(user: User) -> None:
    oidc_mode = is_oidc()

    def refresh() -> None:
        listing.clear()
        groups = directory.list_groups()
        with listing:
            if not groups:
                ui.label("Nenhum grupo ainda.").classes("text-gray-500 text-sm")
                return
            for name, emails, slugs in groups:
                with ui.card().classes("w-full").props(f"data-testid=group-card:{name}"):
                    ui.label(name).classes("font-semibold")
                    if not oidc_mode:
                        ui.label(f"membros: {', '.join(emails) or '—'}").classes("text-sm text-gray-600")
                    ui.label(f"sistemas: {', '.join(slugs) or '—'}").classes("text-sm text-gray-600")
                    with ui.row().classes("gap-2"):
                        # Remover membro/Desvincular também levam color=negative: são
                        # ações de "tirar algo" como Excluir, e sem a cor ficavam
                        # indistinguíveis de Renomear (achado do critique — mesmo
                        # padrão de "remover X" usado em Conexões/Provedores).
                        ui.button("Renomear", icon="edit", on_click=lambda n=name: open_rename(n)).props("dense outline data-testid=group-rename")
                        if not oidc_mode:
                            ui.button("Remover membro", icon="person_remove", on_click=lambda n=name, e=emails: open_remove_member(n, e)).props("dense outline color=negative data-testid=group-remove-member")
                        ui.button("Desvincular sistema", icon="link_off", on_click=lambda n=name, s=slugs: open_unlink(n, s)).props("dense outline color=negative data-testid=group-unlink")
                        ui.button("Excluir", icon="delete", on_click=lambda n=name: open_delete(n)).props("dense outline color=negative data-testid=group-delete")

    def _simple_dialog(action, testid, label, icon, warning=None):
        with ui.dialog() as dlg, ui.card().classes("w-96"):
            ui.label(label).classes("font-semibold text-lg")
            if warning:
                ui.label(warning).classes("text-xs").style("color: var(--ap-warning, #b45309)").props(
                    f"data-testid={testid}-warning"
                )
            field = ui.input().classes("w-full").props(f"data-testid={testid}")
            with ui.row().classes("w-full justify-end gap-2"):
                ui.button("Cancelar", on_click=dlg.close).props("flat")
                ui.button("Salvar", icon="save", on_click=lambda: action(field.value, dlg)).props("data-testid=confirm-" + testid)
        return dlg, field

    with ui.dialog() as group_dialog, ui.card().classes("w-96"):
        ui.label("Novo grupo").classes("font-semibold text-lg")
        if oidc_mode:
            ui.label("Use exatamente o nome do grupo no IdP.").classes("text-xs text-gray-500")
        gname = ui.input("Nome do grupo").classes("w-full").props("data-testid=new-group-name")
        gname_hint = ui.label("").classes("text-xs").style("color: var(--ap-warning, #b45309)").props(
            "data-testid=new-group-hint"
        )
        suggestions_box = ui.row().classes("gap-1 flex-wrap")

        def update_hint() -> None:
            gname_hint.set_text(directory.group_name_hint(gname.value or "") or "")

        gname.on_value_change(lambda _: update_hint())

        def fill_suggestions() -> None:
            suggestions_box.clear()
            if not oidc_mode:
                return
            names = directory.suggested_group_names()
            with suggestions_box:
                if names:
                    ui.label("Vistos em logins, ainda não cadastrados:").classes("text-xs text-gray-500 w-full")
                for n in names:
                    ui.chip(n, icon="group_add", on_click=lambda n=n: gname.set_value(n)).props(
                        f"dense clickable data-testid=group-suggestion:{n}"
                    )

        def create_group_action() -> None:
            try:
                directory.create_group(gname.value, actor=user)
            except Exception as exc:
                notify(f"falha ao criar grupo: {exc}", "negative")
                return
            refresh()
            group_dialog.close()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=group_dialog.close).props("flat")
            ui.button("Criar grupo", icon="add", on_click=create_group_action).props("data-testid=create-group")

    def open_group_dialog() -> None:
        gname.set_value("")
        gname_hint.set_text("")
        fill_suggestions()
        group_dialog.open()

    with ui.dialog() as member_dialog, ui.card().classes("w-96"):
        ui.label("Adicionar membro a um grupo").classes("font-semibold text-lg")
        m_group = ui.select([], label="Grupo").classes("w-full").props("data-testid=member-group")
        m_email = ui.select([], label="Usuário").classes("w-full").props("data-testid=member-email")

        def add_member_action() -> None:
            directory.add_member(m_group.value, m_email.value, actor=user)
            refresh()
            member_dialog.close()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=member_dialog.close).props("flat")
            ui.button("Adicionar ao grupo", icon="person_add", on_click=add_member_action).props("data-testid=add-member")

    def open_member_dialog() -> None:
        group_names = [name for name, _, _ in directory.list_groups()]
        user_emails = [email for email, _, _ in directory.list_users()]
        m_group.set_options(group_names, value=None)
        m_email.set_options(user_emails, value=None)
        member_dialog.open()

    with ui.dialog() as link_dialog, ui.card().classes("w-96"):
        ui.label("Vincular grupo a sistema").classes("font-semibold text-lg")
        l_group = ui.select([], label="Grupo").classes("w-full").props("data-testid=link-group")
        l_slug = ui.select([], label="Sistema").classes("w-full").props("data-testid=link-slug")

        def link_action() -> None:
            directory.link_group_to_system(l_group.value, l_slug.value, actor=user)
            refresh()
            link_dialog.close()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=link_dialog.close).props("flat")
            ui.button("Vincular ao sistema", icon="link", on_click=link_action).props("data-testid=link-system")

    def open_link_dialog() -> None:
        group_names = [name for name, _, _ in directory.list_groups()]
        l_group.set_options(group_names, value=None)
        l_slug.set_options(_system_slugs(), value=None)
        link_dialog.open()

    rename_dialog, rename_input = _simple_dialog(
        lambda value, dlg: (directory.rename_group(group_target["name"], value, user), dlg.close(), refresh()),
        "group-rename-name", "Renomear grupo", "edit", warning=directory.rename_warning(),
    )
    group_target: dict = {"name": None}

    def open_rename(name: str) -> None:
        group_target["name"] = name
        rename_input.set_value(name)
        rename_dialog.open()

    with ui.dialog() as rmember_dialog, ui.card().classes("w-96"):
        ui.label("Remover membro").classes("font-semibold text-lg")
        rmember_select = ui.select([], label="Membro").classes("w-full").props("data-testid=group-remove-member-select")
        rmember_target: dict = {"name": None}

        def confirm_remove_member() -> None:
            directory.remove_member(rmember_target["name"], rmember_select.value, user)
            rmember_dialog.close()
            refresh()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=rmember_dialog.close).props("flat")
            ui.button("Remover", icon="person_remove", color="negative", on_click=confirm_remove_member).props("data-testid=confirm-group-remove-member")

    def open_remove_member(name: str, emails: list[str]) -> None:
        rmember_target["name"] = name
        rmember_select.set_options(emails, value=None)
        rmember_dialog.open()

    with ui.dialog() as unlink_dialog, ui.card().classes("w-96"):
        ui.label("Desvincular sistema").classes("font-semibold text-lg")
        unlink_select = ui.select([], label="Sistema").classes("w-full").props("data-testid=group-unlink-select")
        unlink_target: dict = {"name": None}

        def confirm_unlink() -> None:
            directory.unlink_group_from_system(unlink_target["name"], unlink_select.value, user)
            unlink_dialog.close()
            refresh()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=unlink_dialog.close).props("flat")
            ui.button("Desvincular", icon="link_off", color="negative", on_click=confirm_unlink).props("data-testid=confirm-group-unlink")

    def open_unlink(name: str, slugs: list[str]) -> None:
        unlink_target["name"] = name
        unlink_select.set_options(slugs, value=None)
        unlink_dialog.open()

    with ui.dialog() as gdelete_dialog, ui.card().classes("w-96"):
        ui.label("Excluir grupo").classes("font-semibold text-lg")
        gdelete_message = ui.label("").classes("text-sm text-gray-600")
        gdelete_target: dict = {"name": None}

        def confirm_group_delete() -> None:
            directory.delete_group(gdelete_target["name"], user)
            gdelete_dialog.close()
            refresh()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=gdelete_dialog.close).props("flat")
            ui.button("Excluir", icon="delete", on_click=confirm_group_delete).props("color=negative data-testid=confirm-group-delete")

    def open_delete(name: str) -> None:
        gdelete_target["name"] = name
        gdelete_message.set_text(f"Excluir o grupo '{name}'? Membros perdem o acesso aos sistemas vinculados.")
        gdelete_dialog.open()

    with ui.row().classes("mb-3 gap-2"):
        ui.button("Novo grupo", icon="add", on_click=open_group_dialog)
        if not oidc_mode:
            ui.button("Adicionar membro a um grupo", icon="person_add", on_click=open_member_dialog)
        ui.button("Vincular a sistema", icon="link", on_click=open_link_dialog)

    listing = ui.column().classes("w-full max-w-3xl gap-2")
    refresh()


def _llm_keys_panel(user: User) -> None:
    def refresh() -> None:
        keys_box.clear()
        with keys_box:
            for item in provider_keys.list_keys():
                provider = item["provider"]
                definition = catalog.get_provider(provider) or {}
                models = definition.get("models") or []
                with ui.card().classes("w-full max-w-3xl").props(f"data-testid=key-card:{provider}"):
                    with ui.row().classes("items-center gap-2"):
                        ui.icon("vpn_key").classes("text-gray-500")
                        ui.label(item["label"]).classes("font-semibold")
                        ui.label(provider).classes("text-xs text-gray-500")
                        ui.badge("preset" if definition.get("is_preset") else definition.get("kind", "")).props("color=neutral text-color=neutraltext")
                        render_dot("configurada" if item["configured"] else "sem chave", "ok" if item["configured"] else "neutral")
                    if definition.get("base_url"):
                        ui.label(definition["base_url"]).classes("text-xs text-gray-500")
                    render_searchable_list(
                        models, title="Modelos", testid=f"models-list:{provider}",
                        empty_text="Nenhum modelo cadastrado; use \"Buscar modelos\".",
                    )
                    # Mesmo peso (dense outline) pros 5-6 botões, "Remover" logo
                    # depois do botão mais clicado: destrutivo não se destacava
                    # de ações seguras (achado do critique). Ações seguras/info
                    # (Testar, Buscar modelos, Editar) viram flat — outline fica
                    # só pra risco médio/alto (DESIGN.md), e as duas ações de
                    # remover vão pro fim da fileira.
                    with ui.row().classes("gap-2"):
                        ui.button("Cadastrar/Trocar", icon="key", on_click=lambda p=provider: open_key_dialog(p)).props("dense outline data-testid=key-set")
                        ui.button("Testar", icon="science", on_click=lambda p=provider: do_test(p)).props("dense flat data-testid=key-test")
                        ui.button("Buscar modelos", icon="sync", on_click=lambda p=provider: do_discover(p)).props("dense flat data-testid=provider-models")
                        ui.button("Editar", icon="edit", on_click=lambda p=provider: open_edit_provider(p)).props("dense flat data-testid=provider-edit")
                        ui.button("Remover", icon="delete", on_click=lambda p=provider: ask_remove_key(p)).props("dense outline color=negative data-testid=key-remove")
                        if not definition.get("is_preset"):
                            ui.button("Excluir provedor", icon="delete_forever", on_click=lambda p=provider: ask_remove_provider(p)).props("dense outline color=negative data-testid=provider-remove")

    key_target: dict = {"provider": None}

    with ui.dialog() as key_dialog, ui.card().classes("w-96"):
        key_label = ui.label("").classes("font-semibold text-lg")
        key_input = ui.input("Chave de API", password=True).classes("w-full").props("data-testid=key-input")

        def save_key() -> None:
            provider_keys.set_key(key_target["provider"], key_input.value, actor=user)
            key_dialog.close()
            refresh()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=key_dialog.close).props("flat")
            ui.button("Salvar", icon="save", on_click=save_key).props("data-testid=confirm-key-set")

    def open_key_dialog(provider: str) -> None:
        key_target["provider"] = provider
        key_label.set_text(f"Chave do provedor {provider}")
        key_input.set_value("")
        key_dialog.open()

    with ui.dialog() as remove_key_dialog, ui.card().classes("w-96"):
        ui.label("Remover chave").classes("font-semibold text-lg")
        remove_key_message = ui.label("").classes("text-sm text-gray-600")
        remove_key_target: dict = {"provider": None}

        def confirm_remove_key() -> None:
            provider_keys.remove_key(remove_key_target["provider"], actor=user)
            remove_key_dialog.close()
            refresh()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=remove_key_dialog.close).props("flat")
            ui.button("Remover", icon="delete", on_click=confirm_remove_key).props("color=negative data-testid=confirm-key-remove")

    def ask_remove_key(provider: str) -> None:
        remove_key_target["provider"] = provider
        remove_key_message.set_text(f"Remover a chave do provedor '{provider}'?")
        remove_key_dialog.open()

    def do_test(provider: str) -> None:
        ok, message = provider_keys.test_stored_key(provider)
        notify(f"{provider}: {message}", "positive" if ok else "negative")

    def do_discover(provider: str) -> None:
        try:
            models = catalog.discover_models(provider, actor=user)
        except catalog.DiscoveryFailed as exc:
            notify(f"{provider}: {exc}", "negative")
            return
        refresh()
        notify(f"{provider}: {len(models)} modelo(s) encontrados", "positive")

    with ui.dialog() as new_provider_dialog, ui.card().classes("w-96"):
        ui.label("Novo provedor").classes("font-semibold text-lg")
        np_id = ui.input("Id (kebab-case)").classes("w-full").props("data-testid=provider-id")
        np_label = ui.input("Rótulo").classes("w-full").props("data-testid=provider-label")
        np_kind = ui.select(["openai-compatible", "native"], value="openai-compatible", label="Tipo").classes("w-full").props("data-testid=provider-kind")
        np_base = ui.input("Base URL (OpenAI-compatible)").classes("w-full").props("data-testid=provider-base-url")
        np_feedback = ui.label("").classes("text-sm")

        def create_provider_action() -> None:
            try:
                catalog.create_provider(np_id.value, np_label.value, np_kind.value, np_base.value, actor=user)
            except (catalog.InvalidProvider, Exception) as exc:
                np_feedback.classes(remove="text-green-600", add="text-red-600").set_text(str(exc))
                return
            new_provider_dialog.close()
            refresh()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=new_provider_dialog.close).props("flat")
            ui.button("Criar provedor", icon="add", on_click=create_provider_action).props("data-testid=confirm-provider-create")

    def open_new_provider() -> None:
        np_id.set_value("")
        np_label.set_value("")
        np_kind.set_value("openai-compatible")
        np_base.set_value("")
        np_feedback.set_text("")
        new_provider_dialog.open()

    edit_target: dict = {"provider": None}

    with ui.dialog() as edit_provider_dialog, ui.card().classes("w-96"):
        ui.label("Editar provedor").classes("font-semibold text-lg")
        ep_label = ui.input("Rótulo").classes("w-full").props("data-testid=provider-edit-label")
        ep_base = ui.input("Base URL").classes("w-full").props("data-testid=provider-edit-base-url")
        ep_models = ui.input("Modelos (separados por vírgula)").classes("w-full").props("data-testid=provider-edit-models")

        def save_provider() -> None:
            models = [m.strip() for m in ep_models.value.split(",") if m.strip()]
            catalog.update_provider(edit_target["provider"], ep_label.value, ep_base.value, models=models, actor=user)
            edit_provider_dialog.close()
            refresh()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=edit_provider_dialog.close).props("flat")
            ui.button("Salvar", icon="save", on_click=save_provider).props("data-testid=confirm-provider-edit")

    def open_edit_provider(provider: str) -> None:
        definition = catalog.get_provider(provider) or {}
        edit_target["provider"] = provider
        ep_label.set_value(definition.get("label", ""))
        ep_base.set_value(definition.get("base_url") or "")
        ep_models.set_value(", ".join(definition.get("models") or []))
        edit_provider_dialog.open()

    with ui.dialog() as remove_provider_dialog, ui.card().classes("w-96"):
        ui.label("Excluir provedor").classes("font-semibold text-lg")
        remove_provider_message = ui.label("").classes("text-sm text-gray-600")
        remove_provider_target: dict = {"provider": None}

        def confirm_remove_provider() -> None:
            catalog.delete_provider(remove_provider_target["provider"], actor=user)
            remove_provider_dialog.close()
            refresh()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancelar", on_click=remove_provider_dialog.close).props("flat")
            ui.button("Excluir", icon="delete", on_click=confirm_remove_provider).props("color=negative data-testid=confirm-provider-remove")

    def ask_remove_provider(provider: str) -> None:
        remove_provider_target["provider"] = provider
        remove_provider_message.set_text(f"Excluir o provedor '{provider}'?")
        remove_provider_dialog.open()

    ui.label("Catálogo de provedores e chaves (global por provedor).").classes("text-sm text-gray-500 mb-2")
    ui.button("Novo provedor", icon="add", on_click=open_new_provider).classes("mb-3").props("data-testid=provider-new")
    keys_box = ui.column().classes("w-full")
    refresh()


def _audit_panel() -> None:
    """Auditoria de gestão global, em formato de log com busca e rolagem (change
    auditoria-em-formato-de-log). Os filtros de autor, recurso e ação rodam no servidor, antes da busca."""
    from .audit_log import management_line, render_log

    def fetch() -> list:
        entries = audit.list_global(
            limit=AUDIT_LOG_LIMIT,
            actor_email=actor_filter.value or None,
            resource_type=resource_filter.value if resource_filter.value else None,
            action=action_filter.value or None,
        )
        return [management_line(e) for e in entries]

    with ui.row().classes("w-full items-center gap-2 mb-3"):
        actor_filter = ui.input("Autor (e-mail)").classes("w-56").props("data-testid=audit-actor")
        resource_filter = ui.select(["", "user", "group", "system", "connection", "checkpoint", "provider_key", "guidelines"], value="", label="Recurso").classes("w-48").props("data-testid=audit-resource")
        action_filter = ui.input("Ação").classes("w-56").props("data-testid=audit-action")

    log = render_log(
        "Registros",
        "Dos mais recentes aos mais antigos",
        fetch,
        limit=AUDIT_LOG_LIMIT,
        empty_text="Nenhuma ação de gestão registrada ainda.",
        interval=5.0,
        testid="admin-audit-log",
    )
    actor_filter.on_value_change(log.refresh)
    resource_filter.on_value_change(log.refresh)
    action_filter.on_value_change(log.refresh)


def _guidelines_panel(user: User) -> None:
    """Editor de guidelines de geração (somente admin; spec agent-harness)."""
    editor = ui.textarea(value=guidelines.current_content()).classes(
        "w-full max-w-4xl mx-4"
    ).props("rows=20 data-testid=guidelines-editor")
    feedback = ui.label("").classes("mx-4 text-sm")

    def save() -> None:
        version = guidelines.update_content(editor.value, user.id, user.email)
        feedback.classes("text-green-600 text-sm").set_text(f"guidelines v{version} salvas")

    ui.button("Salvar", icon="save", on_click=save).props("data-testid=save-guidelines mx-4")


def _branding_panel(user: User) -> None:
    """Nome e logo do portal (somente admin; change logo-e-nome-do-portal, D6).

    O limite e o `accept` do upload são só conforto de UX; o serviço valida de novo. A
    pré-visualização mostra o logo sobre fundo claro e escuro, porque a imagem não é tematizada."""

    with ui.row().classes("items-end gap-2 m-4"):
        name_input = ui.input("Nome da marca", value=branding.get_branding().name).props(
            f"maxlength={branding.NAME_MAX} data-testid=brand-name-input"
        ).classes("w-64")

        def save_name() -> None:
            try:
                branding.set_brand_name(name_input.value, user)
            except (branding.InvalidBrandName, NotPermitted) as exc:
                notify(str(exc), kind="negative")
                return
            name_input.set_value(name_input.value.strip())
            notify("Nome da marca salvo.", kind="positive")
            refresh_preview()

        ui.button("Salvar nome", icon="save", on_click=save_name).props("data-testid=brand-name-save")

    ui.label("Logo").classes("font-semibold mx-4")
    with ui.row().classes("items-start gap-4 mx-4"):
        with ui.column().classes("gap-1"):
            upload = ui.upload(
                label="Enviar logo",
                auto_upload=True,
                max_files=1,
                max_file_size=branding.LOGO_MAX_BYTES,
                on_upload=lambda e: handle_upload(e),
                on_rejected=lambda: (
                    notify("Arquivo recusado: use PNG, JPEG ou WebP de até 1 MB.", kind="negative"),
                    upload.reset(),
                ),
            ).classes("af-upload w-64").props(
                'accept=".png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp" flat bordered data-testid=brand-logo-upload'
            )
            remove_btn = ui.button("Remover logo", icon="delete", on_click=lambda: do_remove()).props(
                "dense outline data-testid=brand-logo-remove"
            )
            ui.label("PNG, JPEG ou WebP, até 1 MB.").classes("text-xs text-gray-500")
        preview = ui.row().classes("gap-3").props("data-testid=brand-preview")

    def refresh_preview() -> None:
        current = branding.get_branding()
        preview.clear()
        with preview:
            for label, background, color in (("fundo claro", "#ffffff", "#111827"), ("fundo escuro", "#111827", "#f9fafb")):
                with ui.column().classes("gap-1"):
                    with ui.element("div").style(
                        f"background: {background}; color: {color}; height: 3rem; min-width: 10rem; padding: 0 1rem;"
                        " display: flex; align-items: center; border: 1px solid rgba(128,128,128,.4); border-radius: 8px"
                    ):
                        if current.logo_version is None:
                            ui.label(current.name).classes("text-xl font-bold").style(f"color: {color}")
                        else:
                            img = ui.element("img").style("height: 32px; max-width: 14rem; object-fit: contain")
                            img.props["src"] = f"/branding/logo?v={current.logo_version}"
                            img.props["alt"] = current.name
                    ui.label(label).classes("text-xs text-gray-500")
        remove_btn.set_visibility(current.logo_version is not None)

    async def handle_upload(e) -> None:
        data = await e.file.read()
        try:
            branding.set_logo(data, user)
        except (images.ImageTooLarge, images.InvalidImage, NotPermitted) as exc:
            notify(str(exc), kind="negative")
        else:
            notify("Logo atualizado; a barra mostra o novo logo na próxima página aberta.", kind="positive")
        upload.reset()
        refresh_preview()

    def do_remove() -> None:
        try:
            branding.remove_logo(user)
        except NotPermitted as exc:
            notify(str(exc), kind="negative")
            return
        notify("Logo removido; o portal volta a mostrar o nome da marca.", kind="positive")
        refresh_preview()

    refresh_preview()
