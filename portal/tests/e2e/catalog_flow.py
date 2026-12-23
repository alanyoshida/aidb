"""Passos de navegador do catálogo de conexões (change add-db-manager-role), compartilhados pelos
testes E2E: cadastrar no catálogo, autorizar para um sistema e ligar na tela da app. Também os
passos de navegação da tela da app e da Administração.

O alvo das conexões é o próprio Postgres/MySQL do stack (hosts "postgres" e "mysql" na rede
interna). Nomes no catálogo são únicos na instalação inteira e o banco do stack é persistente,
então cada teste usa um sufixo próprio."""

ADMIN_EMAIL = "admin@appaiforge.local"
ADMIN_PASSWORD = "admin123"


def login(page, email: str, password: str) -> None:
    page.goto("/login")
    ready(page)
    page.locator('[data-testid=login-email]').fill(email)
    page.locator('[data-testid=login-password]').fill(password)
    page.get_by_role("button", name="Entrar").click()
    page.locator('[data-testid=user-menu]').wait_for(timeout=30_000)


def logout(page) -> None:
    page.locator('[data-testid=user-menu]').click()
    page.locator('[data-testid=logout]').click()
    page.get_by_role("button", name="Entrar").wait_for(timeout=30_000)


def pick(page, testid: str, text: str, scope=None) -> None:
    """Escolhe uma opção de um ui.select pelo texto (contém)."""
    root = scope if scope is not None else page
    page.locator(".q-menu:visible").wait_for(state="hidden", timeout=5_000)
    root.locator(f"[data-testid={testid}]").click()
    menu = page.locator(".q-menu:visible")
    menu.wait_for(timeout=5_000)
    menu.get_by_text(text).first.click()
    page.locator(".q-menu:visible").wait_for(state="hidden", timeout=5_000)


def ready(page) -> None:
    """Espera o canal do NiceGUI: um clique antes dele se perde."""
    page.wait_for_function("window.did_handshake === true", timeout=30_000)


def open_admin(page, page_id: str = "users") -> None:
    """Página da Administração pela engrenagem da barra superior."""
    ready(page)
    page.locator('[data-testid=nav-gear]').click()
    with page.expect_navigation(url=f"**/admin?tab={page_id}", timeout=30_000):
        page.locator(f'[data-testid=nav-admin-{page_id}]').click()
    page.locator(f'[data-testid=side-admin-{page_id}][aria-current=page]').wait_for(timeout=30_000)
    ready(page)


def open_side_page(page, group: str, page_id: str) -> None:
    """Outra página pela barra lateral, com o grupo dela aberto."""
    item = page.locator(f'[data-testid=side-{group}-{page_id}]')
    if not item.is_visible():
        page.locator(f'[data-testid=side-{group}]').click()
    item.click()
    page.locator(f'[data-testid=side-{group}-{page_id}][aria-current=page]').wait_for(timeout=30_000)


def wait_app_screen(page, timeout_ms: int = 60_000) -> None:
    """A tela da app com agente está pronta quando o campo da conversa aparece."""
    page.locator('[data-testid=chat-input]').wait_for(timeout=timeout_ms)
    ready(page)


def open_technical(page, section: str) -> None:
    """Seção dos ajustes técnicos (só admin), pela gaveta."""
    page.locator('[data-testid=technical-settings]').click()
    page.locator(f'[data-testid=tech-{section}]').click()
    page.locator(f'[data-testid=section-{section}]').wait_for(timeout=30_000)


def back_to_app(page) -> None:
    page.locator('[data-testid=back-to-app]').click()
    page.locator('[data-testid=app-panel]').wait_for(state="attached", timeout=30_000)


def archive_app(page, system_id: str) -> None:
    page.goto(f"/systems/{system_id}?tab=lifecycle")
    ready(page)
    page.locator('[data-testid=archive-system]').click()
    page.locator('[data-testid=confirm-action]').click()
    page.wait_for_url("**/", timeout=60_000)


def open_as_admin(page, section: str) -> None:
    """Sai da conta do dono e abre, como admin, uma seção técnica da app que está na tela."""
    system_id = page.url.split("/systems/")[1].split("?")[0]
    logout(page)
    login(page, ADMIN_EMAIL, ADMIN_PASSWORD)
    page.goto(f"/systems/{system_id}?tab={section}")
    page.locator(f'[data-testid=section-{section}]').wait_for(timeout=30_000)
    ready(page)


def open_conversations(page) -> None:
    page.locator('[data-testid=chat-sidebar-toggle]').click()
    page.locator('[data-testid=chat-sessions].af-open').wait_for(timeout=10_000)


def create_user(page, email: str, password: str, user_type: str, db_manager: bool = False) -> None:
    """Admin já logado cria um usuário (modo local)."""
    open_admin(page)
    page.get_by_role("button", name="Novo usuário").click()
    page.locator('[data-testid=new-user-email]').fill(email)
    page.locator('[data-testid=new-user-password]').fill(password)
    page.locator('[data-testid=new-user-type]').click()
    page.locator('.q-menu:visible').get_by_text(user_type, exact=True).click()
    if db_manager:
        page.locator('[data-testid=new-user-db-manager]').click()
    page.locator('[data-testid=create-user]').click()
    page.locator('[data-testid=new-user-email]').wait_for(state="hidden", timeout=30_000)
    page.locator(f'[data-testid="user-card:{email}"]').wait_for(timeout=30_000)


def create_system(page, name: str, slug: str) -> None:
    page.goto("/")
    page.get_by_role("button", name="Novo sistema").click()
    page.locator('[data-testid=system-name]').wait_for(timeout=30_000)
    ready(page)
    page.locator('[data-testid=system-name]').fill(name)
    page.locator('[data-testid=system-slug]').fill(slug)
    page.locator('[data-testid=create-system]').click()
    wait_app_screen(page, 30_000)


def open_catalog(page) -> None:
    page.goto("/databases")
    page.locator('[data-testid=new-catalog-connection]').wait_for(timeout=30_000)
    ready(page)


def fill_catalog_connection(page, name: str, database: str, password: str, host: str = "postgres",
                            port: str = "5432", kind: str = "PostgreSQL", user: str = "appaiforge",
                            description: str | None = None) -> None:
    """Abre "Nova conexão" no catálogo, preenche e clica em "Testar e salvar"."""
    field = page.locator('[data-testid=conn-name]')
    if field.is_visible():
        try:
            page.get_by_role("button", name="Cancelar").click(timeout=3_000)
        except Exception:
            pass
    field.wait_for(state="hidden", timeout=30_000)
    page.locator('[data-testid=new-catalog-connection]').click()
    field.wait_for(state="visible", timeout=30_000)
    if kind != "PostgreSQL":
        pick(page, "conn-kind", kind)
    field.fill(name)
    if kind == "BigQuery":
        page.locator('[data-testid=conn-bq-project]').fill(host)
        page.locator('[data-testid=conn-bq-dataset]').fill(database)
        page.locator('[data-testid=conn-bq-sa-json]').fill(password)
    else:
        page.locator('[data-testid=conn-host]').fill(host)
        page.locator('[data-testid=conn-port]').fill(port)
        page.locator('[data-testid=conn-database]').fill(database)
        page.locator('[data-testid=conn-user]').fill(user)
        page.locator('[data-testid=conn-password]').fill(password)
    if description:
        page.locator('[data-testid=conn-description]').fill(description)
    page.locator('[data-testid=save-connection]').click()


def create_catalog_connection(page, name: str, database: str = "appaiforge", password: str = "appaiforge",
                              **kw) -> None:
    open_catalog(page)
    fill_catalog_connection(page, name, database, password, **kw)
    catalog_card(page, name).wait_for(timeout=30_000)


def catalog_card(page, name: str):
    return page.locator(f'[data-testid="catalog-conn:{name}"]')


def open_grants(page, name: str):
    card = catalog_card(page, name)
    card.wait_for(timeout=30_000)
    header = card.locator(".q-expansion-item__container > .q-item").first
    if header.get_attribute("aria-expanded") != "true":
        header.click()
    card.locator('[data-testid=grant-submit]').wait_for(timeout=10_000)
    return card


def grant(page, conn_name: str, slug: str, alias: str | None = None, mode: str | None = None) -> None:
    """No catálogo, autoriza a conexão para o sistema pelo slug, com alias (senão, o sugerido) e modo (rótulo)."""
    card = open_grants(page, conn_name)
    pick(page, "grant-system", f"({slug})", scope=card)
    alias_field = card.locator('[data-testid=grant-alias-new]')
    page.wait_for_function("e => e.value !== ''", arg=alias_field.element_handle(), timeout=10_000)
    if alias:
        alias_field.fill(alias)
    if mode:
        pick(page, "grant-mode-new", mode, scope=card)
    card.locator('[data-testid=grant-submit]').click()
    card.locator(f'[data-testid="grant-row:{slug}"]').wait_for(timeout=30_000)


def open_app(page, slug: str) -> None:
    page.goto("/")
    page.get_by_text(f"/{slug}", exact=True).first.click()
    page.locator('[data-testid=app-databases]').wait_for(timeout=30_000)
    ready(page)


def app_switch(page, card_testid: str):
    """Chave de um banco ou de uma API no painel "Sua app"."""
    return page.locator(f'[data-testid="{card_testid}"]').locator('[data-testid=app-row-switch]')


def flip(page, card_testid: str, on: bool) -> None:
    """Liga ou desliga no painel "Sua app" e confirma o reinício."""
    switch = app_switch(page, card_testid)
    switch.click()
    page.locator('[data-testid=confirm-action]:visible').click()
    page.locator(
        f'[data-testid="{card_testid}"] [data-testid=app-row-switch][aria-checked={"true" if on else "false"}]'
    ).wait_for(timeout=60_000)
    page.locator(".q-dialog__backdrop").wait_for(state="hidden", timeout=10_000)


def activate(page, conn_name: str) -> None:
    flip(page, f"conn-card:{conn_name}", True)
