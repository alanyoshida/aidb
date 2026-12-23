"""E2E browser: capa e ações no card, marca do portal e ajustes técnicos
(changes capa-e-acoes-no-card-de-sistema, logo-e-nome-do-portal e permissoes-e-conversa-em-foco).

Stack fake: não depende de LLM. Usa o admin de demonstração; cada teste devolve o estado que mudou
(capa removida, marca no padrão)."""

import base64
import re
import time
import uuid

import pytest
from catalog_flow import archive_app, open_side_page, open_technical, ready, wait_app_screen

pytestmark = pytest.mark.e2e

ADMIN_EMAIL = "admin@appaiforge.local"
ADMIN_PASSWORD = "admin123"

# PNG 1x1 válido (o servidor só confere a assinatura, mas o navegador também precisa decodificá-lo)
PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
SVG = b"<svg xmlns='http://www.w3.org/2000/svg' width='10' height='10'/>"


@pytest.fixture()
def suffix() -> str:
    return uuid.uuid4().hex[:8]


def _login(page, email: str = ADMIN_EMAIL, password: str = ADMIN_PASSWORD) -> None:
    page.goto("/login")
    ready(page)
    page.locator('[data-testid=login-email]').fill(email)
    page.locator('[data-testid=login-password]').fill(password)
    page.get_by_role("button", name="Entrar").click()
    page.locator('[data-testid=user-menu]').wait_for(timeout=30_000)


def _create_system(page, name: str, slug: str) -> str:
    """Cria um sistema com agente (stack fake) e devolve o id."""
    page.goto("/systems/new")
    page.locator('[data-testid=system-name]').wait_for(timeout=30_000)
    ready(page)
    page.locator('[data-testid=system-name]').fill(name)
    page.locator('[data-testid=system-slug]').fill(slug)
    page.locator('[data-testid=create-system]').click()
    page.wait_for_url("**/systems/*", timeout=30_000)
    wait_app_screen(page)
    start = time.time()
    while time.time() - start < 60:
        if "ativo" in page.locator(".q-badge").all_inner_texts():
            break
        page.wait_for_timeout(1000)
    return page.url.split("/systems/")[1].split("?")[0]


def _archive_current_system(page) -> None:
    page.wait_for_url("**/systems/*", timeout=30_000)
    archive_app(page, page.url.split("/systems/")[1].split("?")[0])


def test_card_tem_capa_padrao_botoes_com_icone_e_upload_de_capa(page, suffix):
    name = f"Capa {suffix}"
    _login(page)
    _create_system(page, name, f"capa-{suffix}")
    try:
        page.goto("/")
        card = page.locator('[data-testid=system-card]', has_text=name)
        card.wait_for(timeout=30_000)
        # capa padrão (Aurora) com o nome, e os dois botões com ícone
        default_cover = card.locator('[data-testid=system-cover-default]')
        assert default_cover.is_visible() and name in default_cover.inner_text()
        assert card.locator('[data-testid=card-open-app] .q-icon').inner_text() == "open_in_new"
        assert card.locator('[data-testid=card-edit] .q-icon').inner_text() == "edit"

        # Editar leva à tela do sistema (e só ela: o clique no botão não dispara o clique do card duas vezes)
        card.locator('[data-testid=card-edit]').click()
        page.wait_for_url("**/systems/*", timeout=30_000)

        # imagem inválida (SVG renomeado) é recusada; PNG válido vira a capa
        page.locator('[data-testid=edit-identity]').click()
        upload = page.locator('[data-testid=cover-upload] input[type=file]')
        upload.set_input_files({"name": "capa.png", "mimeType": "image/png", "buffer": SVG})
        page.get_by_text("formato não aceito").wait_for(timeout=15_000)
        upload.set_input_files({"name": "capa.png", "mimeType": "image/png", "buffer": PNG_1X1})
        page.get_by_text("Capa atualizada.").wait_for(timeout=15_000)
        page.locator('[data-testid=cover-preview] img').wait_for(timeout=15_000)

        page.goto("/")
        card = page.locator('[data-testid=system-card]', has_text=name)
        card.locator('[data-testid=system-cover-image] img').wait_for(timeout=15_000)
        assert card.locator('[data-testid=system-cover-default]').count() == 0

        # remover volta à capa padrão
        card.locator('[data-testid=card-edit]').click()
        page.wait_for_url("**/systems/*", timeout=30_000)
        page.locator('[data-testid=edit-identity]').click()
        page.locator('[data-testid=cover-remove]').click()
        page.get_by_text("Capa removida").wait_for(timeout=15_000)
        page.goto("/")
        page.locator('[data-testid=system-card]', has_text=name).locator(
            '[data-testid=system-cover-default]'
        ).wait_for(timeout=15_000)
    finally:
        page.goto("/")
        card = page.locator('[data-testid=system-card]', has_text=name)
        if card.count():
            card.locator('[data-testid=card-edit]').click()
            _archive_current_system(page)


def test_ajustes_tecnicos_guardam_a_secao_na_url_e_voltam_a_conversa(page, suffix):
    _login(page)
    system_id = _create_system(page, f"Ajustes {suffix}", f"ajustes-{suffix}")
    try:
        page.goto(f"/systems/{system_id}")
        wait_app_screen(page)
        assert page.locator("aside.q-drawer").count() == 0
        for card in ("app-databases", "app-publication", "app-versions"):
            assert page.locator(f"[data-testid={card}]").is_visible()

        for section in ("repo", "model", "net", "editor", "audit", "lifecycle"):
            open_technical(page, section)
            page.wait_for_function(f"location.search.includes('tab={section}')")
            assert page.locator("[data-testid=system-title]").is_visible()
            assert not page.locator("[data-testid=app-panel]").is_visible()

        # recarregar mantém a seção; voltar limpa a URL
        page.goto(f"/systems/{system_id}?tab=audit")
        page.reload()
        page.locator("[data-testid=section-audit]").wait_for(timeout=30_000)
        page.locator("[data-testid=back-to-app]").click()
        wait_app_screen(page)
        page.wait_for_function("!location.search.includes('tab=')")

        # id antigo ou desconhecido abre a conversa
        for old in ("conn", "cfg", "naoexiste"):
            page.goto(f"/systems/{system_id}?tab={old}")
            wait_app_screen(page)
            assert page.locator("[data-testid=back-to-app]").count() == 0
    finally:
        archive_app(page, system_id)


def _reset_brand(page) -> None:
    """Marca no padrão: sem logo e com o nome AIDB (espera o painel montar antes de olhar o botão)."""
    page.goto("/admin")
    open_side_page(page, "admin", "brand")
    page.locator('[data-testid=brand-name-input]').wait_for(timeout=15_000)
    page.wait_for_timeout(500)
    if page.locator('[data-testid=brand-logo-remove]').is_visible():
        page.locator('[data-testid=brand-logo-remove]').click()
        page.get_by_text("Logo removido").wait_for(timeout=15_000)
    page.locator('[data-testid=brand-name-input]').fill("AIDB")
    page.locator('[data-testid=brand-name-save]').click()
    page.get_by_text("Nome da marca salvo.").wait_for(timeout=15_000)


def test_admin_troca_logo_e_nome_da_marca_e_volta_ao_padrao(page):
    _login(page)
    _reset_brand(page)  # parte do padrão, mesmo que uma execução anterior tenha parado no meio
    try:
        page.goto("/admin")
        open_side_page(page, "admin", "brand")
        page.locator('[data-testid=brand-name-input]').fill("Marca E2E")
        page.locator('[data-testid=brand-name-save]').click()
        page.get_by_text("Nome da marca salvo.").wait_for(timeout=15_000)

        page.goto("/")
        assert page.locator('[data-testid=brand-name]').inner_text() == "Marca E2E"

        # logo inválido é recusado; PNG válido substitui o texto na barra e no login
        page.goto("/admin")
        open_side_page(page, "admin", "brand")
        upload = page.locator('[data-testid=brand-logo-upload] input[type=file]')
        upload.set_input_files({"name": "logo.png", "mimeType": "image/png", "buffer": SVG})
        page.get_by_text("formato não aceito").wait_for(timeout=15_000)
        upload.set_input_files({"name": "logo.png", "mimeType": "image/png", "buffer": PNG_1X1})
        page.get_by_text("Logo atualizado").wait_for(timeout=15_000)

        page.goto("/")
        logo = page.locator('[data-testid=brand-logo]')
        logo.wait_for(timeout=15_000)
        assert logo.get_attribute("alt") == "Marca E2E"
        assert page.locator('[data-testid=brand-name]').count() == 0
        # o logo leva à lista de sistemas: clica a partir de outra página, senão não há navegação
        # observável e a ida seguinte a /admin disputava com ela (falha intermitente de goto)
        page.goto("/systems/new")
        page.locator('[data-testid=brand-logo]').click()
        page.wait_for_url(re.compile(r"/$"), timeout=15_000)
        page.locator('[data-testid=user-menu]').wait_for(timeout=15_000)

        # a rota do logo é pública: a tela de login o exibe sem sessão
        status = page.evaluate("fetch('/branding/logo', {credentials: 'omit', cache: 'no-store'}).then(r => r.status)")
        assert status == 200
    finally:
        _reset_brand(page)
    page.goto("/")
    assert page.locator('[data-testid=brand-name]').inner_text() == "AIDB"
    assert page.evaluate("fetch('/branding/logo', {cache: 'no-store'}).then(r => r.status)") == 404
