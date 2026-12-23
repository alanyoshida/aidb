"""E2E browser: criação de sistema (task 3.4).

O cadastro de conexões saiu da página do sistema para o catálogo (change add-db-manager-role):
os fluxos de conexão estão em test_databases.py.
"""

import uuid

import pytest
from catalog_flow import create_system, open_admin, open_as_admin, ready, wait_app_screen

pytestmark = pytest.mark.e2e

ADMIN_EMAIL = "admin@appaiforge.local"
ADMIN_PASSWORD = "admin123"


@pytest.fixture()
def suffix() -> str:
    return uuid.uuid4().hex[:8]


def _login(page, email: str, password: str) -> None:
    page.goto("/login")
    ready(page)
    page.locator('[data-testid=login-email]').fill(email)
    page.locator('[data-testid=login-password]').fill(password)
    page.get_by_role("button", name="Entrar").click()
    page.locator('[data-testid=user-menu]').wait_for(timeout=30_000)


def _logout(page) -> None:
    page.locator('[data-testid=user-menu]').click()
    page.locator('[data-testid=logout]').click()
    page.get_by_role("button", name="Entrar").wait_for(timeout=30_000)


def _create_editor_via_admin(page, email: str) -> None:
    _login(page, ADMIN_EMAIL, ADMIN_PASSWORD)
    open_admin(page)
    page.get_by_role("button", name="Novo usuário").click()
    page.locator('[data-testid=new-user-email]').fill(email)
    page.locator('[data-testid=new-user-password]').fill("pw-editor")
    page.locator('[data-testid=new-user-type]').click()
    page.locator('.q-menu:visible').get_by_text("editor", exact=True).click()
    page.locator('[data-testid=create-user]').click()
    page.locator('[data-testid=new-user-email]').wait_for(state="hidden", timeout=30_000)
    page.get_by_text(email).first.wait_for(timeout=30_000)
    _logout(page)


def test_editor_cria_sistema_renomeia_e_admin_troca_provedor(page, suffix):
    editor_email = f"sys-editor-{suffix}@e2e.local"
    slug = f"sys-{suffix}"
    _create_editor_via_admin(page, editor_email)

    _login(page, editor_email, "pw-editor")
    page.get_by_role("button", name="Novo sistema").click()
    page.locator('[data-testid=system-name]').wait_for(timeout=30_000)
    ready(page)
    page.locator('[data-testid=system-name]').fill("Sistema E2E")
    page.locator('[data-testid=system-slug]').fill(slug)
    page.locator('[data-testid=create-system]').click()

    # renomeia pelo lápis e confere no cabeçalho, sem recarregar
    wait_app_screen(page, 30_000)
    page.locator('[data-testid=edit-identity]').click()
    page.locator('[data-testid=rename-system-name]').fill("Sistema E2E Renomeado")
    page.locator('[data-testid=confirm-rename-system]').click()
    page.locator('[data-testid=system-title]').get_by_text("Sistema E2E Renomeado").wait_for(timeout=30_000)

    # conexões não são cadastradas aqui (change add-db-manager-role): sem autorização, o painel
    # mostra o estado vazio e nenhum formulário de cadastro
    page.locator('[data-testid=conn-empty]').wait_for(timeout=30_000)
    assert page.locator('[data-testid=save-connection]').count() == 0

    # o provedor é do admin: não chega ao navegador do dono
    assert "provedor:" not in page.content()
    open_as_admin(page, "model")
    page.locator('[data-testid=edit-provider-select]').click()
    page.locator('.q-menu:visible').get_by_text("anthropic", exact=True).click()
    page.locator('.q-menu:visible').wait_for(state="hidden", timeout=5_000)
    page.locator('[data-testid=edit-model-select]').click()
    page.locator('.q-menu:visible').get_by_text("claude-3-5-sonnet-latest", exact=True).click()
    page.locator('.q-menu:visible').wait_for(state="hidden", timeout=5_000)
    page.locator('[data-testid=confirm-provider]').click()
    page.get_by_text("provedor: anthropic").wait_for(timeout=30_000)

    # o novo nome reflete na lista de sistemas
    page.goto("/")
    page.get_by_text("Sistema E2E Renomeado").first.wait_for(timeout=30_000)


def test_dono_nao_recebe_ajustes_tecnicos_e_pede_ao_administrador(page, suffix):
    editor_email = f"pede-editor-{suffix}@e2e.local"
    name = f"Sistema Pedido {suffix}"
    _create_editor_via_admin(page, editor_email)
    _login(page, editor_email, "pw-editor")
    create_system(page, name, f"pede-{suffix}")
    system_id = page.url.split("/systems/")[1].split("?")[0]

    # links antigos e das seções técnicas: o servidor não manda nada delas ao dono, e a conversa abre
    for tab in ("repo", "model", "net", "editor", "audit", "lifecycle", "settings", "checkpoints", "deploy"):
        html = page.goto(f"/systems/{system_id}?tab={tab}").text()
        for marker in ("technical-settings", "tech-repo", "section-", "ssh-ed25519", "archive-system"):
            assert marker not in html, f"{marker} em ?tab={tab}"
        assert "chat-input" in html
    ready(page)

    # sem GitLab, o dono pede; o pedido fica na tela no lugar do botão
    card = page.locator('[data-testid=app-publication]')
    card.locator('[data-testid=ask-admin]').click()
    card.locator('[data-testid=ask-admin-sent]').wait_for(timeout=15_000)
    assert card.locator('[data-testid=ask-admin]').count() == 0
    _logout(page)

    # o admin vê o contador, dispensa, e o dono pode pedir de novo
    _login(page, ADMIN_EMAIL, ADMIN_PASSWORD)
    ready(page)
    page.locator('[data-testid=nav-gear-count]').wait_for(timeout=15_000)
    page.locator('[data-testid=nav-gear]').click()
    request = page.locator('[data-testid^="admin-request:"]', has_text=name)
    request.locator('[data-testid=admin-request-dismiss]').click()
    request.wait_for(state="detached", timeout=15_000)
    page.goto(f"/systems/{system_id}?tab=repo")
    page.locator('[data-testid=section-repo]').wait_for(timeout=30_000)
    _logout(page)
    _login(page, editor_email, "pw-editor")
    page.goto(f"/systems/{system_id}")
    page.locator('[data-testid=app-publication] [data-testid=ask-admin]').wait_for(timeout=30_000)


def test_slug_duplicado_mostra_feedback(page, suffix):
    editor_email = f"slug-editor-{suffix}@e2e.local"
    slug = f"dupsys-{suffix}"
    _create_editor_via_admin(page, editor_email)

    _login(page, editor_email, "pw-editor")
    page.get_by_role("button", name="Novo sistema").click()
    page.locator('[data-testid=system-name]').wait_for(timeout=30_000)
    ready(page)
    page.locator('[data-testid=system-name]').fill("Primeiro")
    page.locator('[data-testid=system-slug]').fill(slug)
    page.locator('[data-testid=create-system]').click()
    wait_app_screen(page, 30_000)

    page.goto("/systems/new")
    page.locator('[data-testid=system-name]').wait_for(timeout=30_000)
    ready(page)
    page.locator('[data-testid=system-name]').fill("Segundo")
    page.locator('[data-testid=system-slug]').fill(slug)
    page.locator('[data-testid=create-system]').click()
    page.get_by_text("já existe").wait_for(timeout=30_000)


def test_provedor_na_criacao_so_para_o_admin(page, suffix):
    provider = f"prov-{suffix}"

    # admin cadastra um provedor custom no catálogo
    _login(page, ADMIN_EMAIL, ADMIN_PASSWORD)
    open_admin(page, "keys")
    page.locator('[data-testid=provider-new]').click()
    page.locator('[data-testid=provider-id]').fill(provider)
    page.locator('[data-testid=provider-label]').fill("Provedor Custom")
    page.locator('[data-testid=provider-base-url]').fill("http://127.0.0.1:9/v1")
    page.locator('[data-testid=confirm-provider-create]').click()
    page.locator(f'[data-testid="key-card:{provider}"]').wait_for(timeout=30_000)

    # o admin vê o provedor do catálogo no select de criação; o editor nem vê o campo
    page.goto("/systems/new")
    page.locator('[data-testid=system-provider]').click()
    page.locator(".q-menu:visible").get_by_text(provider, exact=True).wait_for(timeout=30_000)
    page.keyboard.press("Escape")
    page.goto("/")
    _logout(page)
    editor_email = f"cat-editor-{suffix}@e2e.local"
    _create_editor_via_admin(page, editor_email)
    _login(page, editor_email, "pw-editor")
    page.get_by_role("button", name="Novo sistema").click()
    page.locator('[data-testid=create-system]').wait_for(timeout=30_000)
    assert page.locator('[data-testid=system-provider]').count() == 0
    _logout(page)
