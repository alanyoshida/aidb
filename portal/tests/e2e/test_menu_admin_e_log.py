"""E2E browser: engrenagem, barra lateral de administração e auditoria em formato de log
(changes permissoes-e-conversa-em-foco, D8, e auditoria-em-formato-de-log).

Stack fake. O log é exercitado com 300 registros inseridos direto no banco do stack E2E (a
limpeza da suíte apaga a auditoria dos sistemas de teste)."""

import os
import subprocess
import uuid

import pytest
from catalog_flow import archive_app, open_side_page, ready, wait_app_screen

pytestmark = pytest.mark.e2e

ADMIN_EMAIL = "admin@appaiforge.local"
ADMIN_PASSWORD = "admin123"
PG_CONTAINER = os.environ.get("APPAIFORGE_E2E_PG_CONTAINER", "appaiforge-e2e-postgres-1")

ADMIN_PAGES = ["Usuários", "Grupos", "Provedores de LLM", "Segredos externos", "Auditoria de gestão", "Guidelines", "Marca"]

ADMIN_IDS = ["users", "groups", "keys", "secrets", "audit", "guidelines", "brand"]


@pytest.fixture()
def suffix() -> str:
    return uuid.uuid4().hex[:8]


def _login(page) -> None:
    page.goto("/login")
    ready(page)
    page.locator('[data-testid=login-email]').fill(ADMIN_EMAIL)
    page.locator('[data-testid=login-password]').fill(ADMIN_PASSWORD)
    page.get_by_role("button", name="Entrar").click()
    page.locator('[data-testid=user-menu]').wait_for(timeout=30_000)


def test_engrenagem_leva_a_cada_pagina_dos_dois_grupos(page):
    _login(page)
    page.goto("/")
    page.locator('[data-testid=nav-gear]').click()
    for page_id, label in zip(ADMIN_IDS, ADMIN_PAGES):
        assert page.locator(f'[data-testid=nav-admin-{page_id}]').inner_text().strip().endswith(label)
    for page_id, label in (("catalog", "Catálogo"), ("degraded", "Conexões degradadas")):
        assert page.locator(f'[data-testid=nav-databases-{page_id}]').inner_text().strip().endswith(label)
    page.locator('[data-testid=nav-admin-audit]').click()
    page.wait_for_url("**/admin?tab=audit", timeout=15_000)
    page.locator('[data-testid=side-admin-audit][aria-current=page]').wait_for(timeout=15_000)

    page.locator('[data-testid=nav-gear]').click()
    page.locator('[data-testid=nav-databases-catalog]').click()
    page.wait_for_url("**/databases?tab=catalog", timeout=15_000)
    page.locator('[data-testid=new-catalog-connection]').wait_for(timeout=30_000)


def test_engrenagem_funciona_so_com_o_teclado(page):
    _login(page)
    page.goto("/")
    gear = page.locator('[data-testid=nav-gear]')
    gear.focus()
    page.keyboard.press("Enter")
    page.locator('[data-testid=nav-admin-users]').wait_for(timeout=10_000)
    page.wait_for_function("document.activeElement.closest('.q-menu') !== null")
    assert gear.get_attribute("aria-expanded") == "true"
    first = page.evaluate("document.querySelector('.af-gear-menu .q-item').dataset.testid")
    page.keyboard.press("ArrowDown")
    assert page.evaluate("document.activeElement.dataset.testid") == first
    page.keyboard.press("End")
    assert page.evaluate("document.activeElement.dataset.testid") == "nav-databases-degraded"
    page.keyboard.press("ArrowUp")
    assert page.evaluate("document.activeElement.dataset.testid") == "nav-databases-catalog"
    page.keyboard.press("Enter")
    page.wait_for_url("**/databases?tab=catalog", timeout=15_000)


def test_barra_lateral_com_os_dois_grupos_em_acordeao(page):
    _login(page)
    page.goto("/admin")
    admin, databases = page.locator('[data-testid=side-admin]'), page.locator('[data-testid=side-databases]')
    admin.wait_for(timeout=30_000)
    users, catalog = page.locator('[data-testid=side-admin-users]'), page.locator('[data-testid=side-databases-catalog]')
    assert users.is_visible() and not catalog.is_visible()
    assert admin.get_attribute("aria-expanded") == "true" and databases.get_attribute("aria-expanded") == "false"

    # abrir um fecha o outro, sem trocar de página
    databases.click()
    catalog.wait_for(timeout=10_000)
    users.wait_for(state="hidden", timeout=10_000)
    assert "/admin" in page.url

    # recolher o aberto deixa só os dois títulos
    databases.click()
    catalog.wait_for(state="hidden", timeout=10_000)
    assert admin.is_visible() and databases.is_visible() and not users.is_visible()

    # página do outro grupo navega, e lá o grupo dela começa aberto
    databases.focus()
    page.keyboard.press("Enter")
    catalog.wait_for(timeout=10_000)
    page.locator('[data-testid=side-databases-degraded]').click()
    page.wait_for_url("**/databases?tab=degraded", timeout=15_000)
    page.locator('[data-testid=side-databases-degraded][aria-current=page]').wait_for(timeout=15_000)
    assert page.locator('[data-testid=side-databases]').get_attribute("aria-expanded") == "true"


def test_administracao_recolhe_e_guarda_a_pagina_na_url(page):
    _login(page)
    try:
        page.goto("/admin")
        sidebar = page.locator("aside.q-drawer")
        sidebar.wait_for(timeout=30_000)
        page.locator('[data-testid=side-admin-users]').wait_for()
        assert sidebar.bounding_box()["width"] > 200

        # trocar de página atualiza o endereço e recarregar mantém
        open_side_page(page, "admin", "groups")
        page.wait_for_function("location.search.includes('tab=groups')")
        page.reload()
        page.locator('[data-testid=side-admin-groups][aria-current=page]').wait_for(timeout=30_000)

        # recolhida: só ícones, das páginas dos dois grupos; o estado é lembrado
        page.locator('[data-testid=sidebar-toggle]').click()
        page.wait_for_function("document.querySelector('aside.q-drawer').getBoundingClientRect().width < 100")
        page.reload()
        page.wait_for_function("document.querySelector('aside.q-drawer.q-drawer--mini')")
        assert page.evaluate("localStorage.getItem('af-sidebar-mini')") == "1"
        assert page.locator('[data-testid=side-admin-users]').is_visible()
        assert page.locator('[data-testid=side-databases-catalog]').is_visible()
        assert not page.locator('[data-testid=side-admin]').is_visible()

        # página desconhecida cai na primeira do grupo
        page.goto("/admin?tab=naoexiste")
        page.locator('[data-testid=side-admin-users][aria-current=page]').wait_for(timeout=30_000)
    finally:
        page.evaluate("localStorage.removeItem('af-sidebar-mini')")


def test_barra_lateral_em_tela_estreita_abre_e_fecha_ao_escolher(page):
    _login(page)
    page.set_viewport_size({"width": 390, "height": 800})
    page.goto("/admin")
    page.wait_for_timeout(2_000)  # o Quasar mede a largura e assenta o drawer
    item = page.locator('[data-testid=side-admin-groups]')
    in_view = "e => { const r = e.getBoundingClientRect(); return r.left >= 0 && r.right > 0 }"
    assert not item.evaluate(in_view)
    page.locator('[data-testid=sidebar-toggle]').click()
    page.wait_for_function(in_view, arg=item.element_handle())
    item.click()
    page.locator(".af-page-title:visible", has_text="Grupos").wait_for(timeout=10_000)
    page.wait_for_function("e => e.getBoundingClientRect().right <= 0", arg=item.element_handle())


def _create_system(page, name: str, slug: str) -> str:
    page.goto("/systems/new")
    page.locator('[data-testid=system-name]').wait_for(timeout=30_000)
    ready(page)
    page.locator('[data-testid=system-name]').fill(name)
    page.locator('[data-testid=system-slug]').fill(slug)
    page.locator('[data-testid=create-system]').click()
    page.wait_for_url("**/systems/*", timeout=30_000)
    wait_app_screen(page)
    return page.url.split("/systems/")[1].split("?")[0]


def _seed_audit(system_id: str, count: int) -> None:
    sql = (
        "INSERT INTO management_audit (id, actor_email, action, resource_type, resource_id, system_id, details, created_at) "
        "SELECT md5(random()::text || g::text), 'seed@e2e.local', "
        "CASE WHEN g % 50 = 0 THEN 'system.unico.marcador' ELSE 'system.update' END, "
        f"'system', '{system_id}', '{system_id}', '{{}}'::json, now() - (g || ' seconds')::interval "
        f"FROM generate_series(1, {count}) g;"
    )
    subprocess.run(["docker", "exec", PG_CONTAINER, "psql", "-U", "appaiforge", "-c", sql],
                   check=True, capture_output=True, text=True, timeout=60)


def test_auditoria_em_log_rola_filtra_por_busca_e_nao_perde_a_posicao(page, suffix):
    _login(page)
    system_id = _create_system(page, f"Log {suffix}", f"log-{suffix}")
    try:
        _seed_audit(system_id, 300)
        page.goto(f"/systems/{system_id}?tab=audit")
        log = page.locator('[data-testid=management-log]')
        log.wait_for(timeout=30_000)
        page.wait_for_function("document.querySelector('[data-testid=management-log-count]').innerText.includes(' de ')")

        # aspecto de log: monoespaçada, altura limitada e rolagem (a página não cresce com 300 linhas)
        assert page.locator('[data-testid=management-log] .af-log-row').count() >= 300
        metrics = log.evaluate("e => ({h: e.clientHeight, sh: e.scrollHeight, font: getComputedStyle(e).fontFamily})")
        assert metrics["sh"] > metrics["h"] and metrics["h"] <= 448 + 2
        assert "mono" in metrics["font"].lower() or "menlo" in metrics["font"].lower() or "consolas" in metrics["font"].lower()

        # a posição de rolagem sobrevive às atualizações automáticas (timer de 2 s)
        log.evaluate("e => { e.scrollTop = 400 }")
        page.wait_for_timeout(5_000)
        assert log.evaluate("e => e.scrollTop") == 400

        # busca: um termo raro, o contador e a limpeza; sem resultado, a mensagem
        search = page.locator('[data-testid=management-log-search]')
        search.fill("unico.marcador")
        page.wait_for_function("document.querySelectorAll('[data-testid=management-log] .af-log-row').length === 6")
        assert page.locator('[data-testid=management-log-count]').inner_text().startswith("6 de ")
        search.fill("termo-que-nao-existe")
        page.get_by_text("Nada encontrado").wait_for(timeout=5_000)
        assert page.locator('[data-testid=management-log-count]').inner_text().startswith("0 de ")
        search.fill("")
        page.wait_for_function("document.querySelectorAll('[data-testid=management-log] .af-log-row').length >= 300")
    finally:
        archive_app(page, system_id)


def test_cada_pagina_da_administracao_tem_cabecalho_com_titulo_e_subtitulo(page):
    """change menu-de-administracao-no-topo, task 2.3: título = rótulo da barra lateral + subtítulo."""
    _login(page)
    page.goto("/admin")
    for page_id, label in zip(ADMIN_IDS, ADMIN_PAGES):
        open_side_page(page, "admin", page_id)
        header = page.locator(".af-page-header:visible")
        page.locator(".af-page-title:visible", has_text=label).wait_for(timeout=10_000)
        page.wait_for_function("document.querySelectorAll('.af-page-header').length === 1")
        assert header.locator(".af-page-title").inner_text() == label
        assert len(header.locator(".af-page-subtitle").inner_text()) > 20
        assert page.get_by_role("heading", name=label, level=2).count() >= 1


def _psql(sql: str) -> str:
    out = subprocess.run(["docker", "exec", PG_CONTAINER, "psql", "-U", "appaiforge", "-t", "-A", "-c", sql],
                         check=True, capture_output=True, text=True, timeout=60)
    return out.stdout.strip()


def test_modelos_do_provedor_em_lista_com_rolagem_e_busca(page):
    """change lista-de-modelos-do-provedor, task 2.1: 300 modelos viram uma lista de altura fixa com busca."""
    import json

    original = _psql("SELECT models::text FROM llm_provider WHERE id = 'openai'")
    models = [f"vendor/modelo-{i:03d}" for i in range(300)] + ["vendor/gpt-unico-sol"]
    _psql(f"UPDATE llm_provider SET models = $json${json.dumps(models)}$json$::json WHERE id = 'openai'")
    try:
        _login(page)
        page.goto("/admin?tab=keys")
        lst = page.locator('[data-testid="models-list:openai"]')
        lst.wait_for(timeout=30_000)
        assert page.locator('[data-testid="models-list:openai"] .af-list-row').count() == 301
        metrics = lst.evaluate("e => ({h: e.clientHeight, sh: e.scrollHeight})")
        assert metrics["sh"] > metrics["h"] and metrics["h"] <= 224 + 2  # 14rem de altura fixa, com rolagem
        assert page.get_by_text("Modelos (301)").count() == 1

        search = page.locator('[data-testid="models-list:openai-search"]')
        search.fill("unico sol")
        page.wait_for_function("document.querySelectorAll('[data-testid=\"models-list:openai\"] .af-list-row').length === 1")
        assert page.locator('[data-testid="models-list:openai-count"]').inner_text() == "1 de 301"
        search.fill("termo-que-nao-existe")
        page.get_by_text("Nada encontrado").wait_for(timeout=5_000)
        assert page.locator('[data-testid="models-list:openai-count"]').inner_text() == "0 de 301"
        search.fill("")
        page.wait_for_function("document.querySelectorAll('[data-testid=\"models-list:openai\"] .af-list-row').length === 301")
    finally:
        _psql(f"UPDATE llm_provider SET models = $json${original}$json$::json WHERE id = 'openai'")
