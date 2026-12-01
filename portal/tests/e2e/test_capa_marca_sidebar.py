"""E2E browser: capa e ações no card, marca do portal e barra lateral do sistema
(changes capa-e-acoes-no-card-de-sistema, logo-e-nome-do-portal e sidebar-lateral-do-sistema).

Stack fake: não depende de LLM. Usa o admin de demonstração; cada teste devolve o estado que mudou
(capa removida, marca no padrão)."""

import base64
import re
import time
import uuid

import pytest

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
    page.locator('[data-testid=login-email]').fill(email)
    page.locator('[data-testid=login-password]').fill(password)
    page.get_by_role("button", name="Entrar").click()
    page.locator('[data-testid=user-menu]').wait_for(timeout=30_000)


def _create_system(page, name: str, slug: str) -> str:
    """Cria um sistema com agente (stack fake) e devolve o id."""
    page.goto("/systems/new")
    page.locator('[data-testid=system-name]').fill(name)
    page.locator('[data-testid=system-slug]').fill(slug)
    page.locator('[data-testid=create-system]').click()
    page.wait_for_url("**/systems/*", timeout=30_000)
    page.get_by_role("tab", name="Chat").wait_for(timeout=60_000)
    start = time.time()
    while time.time() - start < 60:
        if "ativo" in page.locator(".q-badge").all_inner_texts():
            break
        page.wait_for_timeout(1000)
    return page.url.split("/systems/")[1].split("?")[0]


def _archive_current_system(page) -> None:
    page.get_by_role("tab", name="Configurações").click()
    page.get_by_role("button", name="Arquivar sistema").click()
    page.wait_for_url("**/", timeout=30_000)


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
        page.get_by_role("tab", name="Configurações").click()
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
        page.get_by_role("tab", name="Configurações").click()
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


def test_barra_lateral_recolhe_lembra_o_estado_e_guarda_a_secao_na_url(page, suffix):
    name = f"Barra {suffix}"
    _login(page)
    system_id = _create_system(page, name, f"barra-{suffix}")
    try:
        page.goto(f"/systems/{system_id}")
        sidebar = page.locator("aside.q-drawer")
        sidebar.wait_for(timeout=30_000)
        assert sidebar.bounding_box()["width"] > 200  # expandida, com nomes
        for section in ("Chat", "Editor", "Conexões", "Domínios", "Checkpoints", "Repositório", "Configurações", "Auditoria"):
            page.get_by_role("tab", name=section).wait_for()

        # hambúrguer recolhe para a coluna de ícones; o estado sobrevive ao recarregamento
        page.locator('[data-testid=sidebar-toggle]').click()
        page.wait_for_function("document.querySelector('aside.q-drawer').getBoundingClientRect().width < 100")
        page.reload()
        page.wait_for_function("document.querySelector('aside.q-drawer.q-drawer--mini')")
        page.locator('[data-testid=sidebar-toggle]').click()
        page.wait_for_function("document.querySelector('aside.q-drawer').getBoundingClientRect().width > 200")

        # a seção aberta vai para a URL e o recarregamento a mantém
        page.get_by_role("tab", name="Auditoria").click()
        page.wait_for_function("location.search.includes('tab=audit')")
        page.reload()
        page.wait_for_function("document.querySelector('.af-sidebar-tabs .q-tab--active')?.getAttribute('aria-label') === 'Auditoria'")

        # seção desconhecida cai no Chat
        page.goto(f"/systems/{system_id}?tab=naoexiste")
        page.wait_for_function("document.querySelector('.af-sidebar-tabs .q-tab--active')?.getAttribute('aria-label') === 'Chat'")
    finally:
        page.evaluate("localStorage.removeItem('af-sidebar-mini')")
        page.goto(f"/systems/{system_id}")
        _archive_current_system(page)


def _reset_brand(page) -> None:
    """Marca no padrão: sem logo e com o nome AIDB (espera o painel montar antes de olhar o botão)."""
    page.goto("/admin")
    page.locator('[data-testid=tab-brand]').click()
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
        page.locator('[data-testid=tab-brand]').click()
        page.locator('[data-testid=brand-name-input]').fill("Marca E2E")
        page.locator('[data-testid=brand-name-save]').click()
        page.get_by_text("Nome da marca salvo.").wait_for(timeout=15_000)

        page.goto("/")
        assert page.locator('[data-testid=brand-name]').inner_text() == "Marca E2E"

        # logo inválido é recusado; PNG válido substitui o texto na barra e no login
        page.goto("/admin")
        page.locator('[data-testid=tab-brand]').click()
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
