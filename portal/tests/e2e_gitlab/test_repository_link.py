"""E2E com GitLab local: ligação ao repositório e envio dos checkpoints (change add-system-git-remote,
tarefas 4.1-4.3; o admin configura desde a change permissoes-e-conversa-em-foco). O teste faz o papel do humano no GitLab pela API."""

import time
import uuid

import pytest

import gitlab
from catalog_flow import create_system, create_user, login, logout, ready
from conftest import portal_python

pytestmark = pytest.mark.e2e

def _wait_active(page, timeout_s: int = 90) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if "ativo" in page.locator(".q-badge").all_inner_texts():
            return
        page.wait_for_timeout(1000)
    raise AssertionError("provisionamento não concluiu")


def _send(page, prompt: str) -> None:
    page.locator('[data-testid=chat-input]').fill(prompt)
    page.locator('[data-testid=chat-send]').click()
    page.get_by_text(f"Entendi o pedido: {prompt}").wait_for(timeout=30_000)
    page.get_by_text("agente livre").wait_for(timeout=60_000)


def _badge_text(page) -> str:
    return page.locator('[data-testid=repo-state]').inner_text().strip().lower()


def _wait_badge(page, expected: str, timeout_s: int = 60) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if _badge_text(page) == expected:
            return
        page.wait_for_timeout(1000)
    raise AssertionError(f"estado esperado {expected!r}, ficou {_badge_text(page)!r}")


def _system_id(page) -> str:
    return page.url.split("/systems/")[1].split("?")[0]


def _open_repository(admin, system_id: str) -> None:
    admin.goto(f"/systems/{system_id}?tab=repo")
    admin.locator('[data-testid=section-repo]').wait_for(timeout=30_000)
    ready(admin)


def _link_repository(admin, system_id: str, project: dict) -> None:
    """O admin cadastra a chave no GitLab, salva o endereço, confirma o servidor e ativa."""
    _open_repository(admin, system_id)
    public_key = admin.locator('[data-testid=repo-public-key]').input_value()
    assert public_key.startswith("ssh-ed25519 ")
    assert _badge_text(admin) == "desativado"
    gitlab.add_deploy_key(project["id"], public_key)

    admin.locator('[data-testid=repo-url]').fill(gitlab.ssh_url(project))
    admin.locator('[data-testid=repo-api-url]').fill(gitlab.INTERNAL_API)
    admin.locator('[data-testid=repo-save]').click()
    admin.get_by_text("Repositório salvo").wait_for(timeout=15_000)

    # teste de conexão: confirma a identidade do servidor no primeiro uso
    admin.locator('[data-testid=repo-test]').click()
    admin.locator('[data-testid=repo-host-fingerprint]').wait_for(timeout=30_000)
    assert "SHA256:" in admin.locator('[data-testid=repo-host-fingerprint]').inner_text()
    admin.locator('[data-testid=repo-confirm-host]').click()
    admin.get_by_text("Conexão válida").wait_for(timeout=30_000)

    admin.locator('[data-testid=repo-enable]').click()
    admin.get_by_text("Vínculo ativado").wait_for(timeout=60_000)
    _wait_badge(admin, "sincronizado")


def _wait_publication(page, state: str, timeout_ms: int = 90_000) -> None:
    page.locator(f'[data-testid=app-publication] [data-state={state}]').wait_for(timeout=timeout_ms)


def test_editor_pede_a_ligacao_e_o_admin_liga(page, admin):
    suffix = uuid.uuid4().hex[:8]
    editor = f"repo-editor-{suffix}@e2e.local"
    viewer = f"repo-viewer-{suffix}@e2e.local"
    slug = f"repo-{suffix}"
    create_user(admin, editor, "pw-e2e", "editor")
    create_user(admin, viewer, "pw-e2e", "app_user")
    project = gitlab.create_system_project(f"sistema-{suffix}")
    try:
        login(page, editor, "pw-e2e")
        create_system(page, "Sistema Repositório", slug)
        _wait_active(page)
        system_id = _system_id(page)

        # o dono não configura o repositório: pede ao administrador, e o pedido fica na tela
        assert page.locator('[data-testid=technical-settings]').count() == 0
        page.goto(f"/systems/{system_id}?tab=repo")
        page.locator('[data-testid=chat-input]').wait_for(timeout=30_000)
        ready(page)
        assert page.locator('[data-testid=repo-public-key]').count() == 0
        card = page.locator('[data-testid=app-publication]')
        card.locator('[data-testid=ask-admin]').click()
        card.locator('[data-testid=ask-admin-sent]').wait_for(timeout=15_000)

        # o admin encontra o pedido na engrenagem, que o leva à configuração
        admin.goto("/")
        ready(admin)
        admin.locator('[data-testid=nav-gear]').click()
        request = admin.locator('[data-testid^="admin-request:"]', has_text="Sistema Repositório")
        request.locator('[data-testid=admin-request-open]').click()
        admin.wait_for_url(f"**/systems/{system_id}?tab=repo", timeout=30_000)
        _link_repository(admin, system_id, project)

        # ligar encerra o pedido e muda o cartão do dono sem recarregar
        card.locator('[data-testid=ask-admin-sent]').wait_for(state="detached", timeout=30_000)
        admin.goto("/")
        ready(admin)
        admin.locator('[data-testid=nav-gear]').click()
        admin.locator('[data-testid=nav-admin-users]').wait_for(timeout=10_000)
        assert admin.locator('[data-testid^="admin-request:"]', has_text="Sistema Repositório").count() == 0

        # pedido no chat -> checkpoint -> commit na homolog do GitLab, com o editor como autor
        _send(page, "crie o painel de clientes")
        homolog = gitlab.wait_branch(project["id"], "homolog")
        commit = gitlab.api("GET", f"/projects/{project['id']}/repository/commits/{homolog['commit']['id']}")
        assert commit["author_email"] == editor
        _open_repository(admin, system_id)
        _wait_badge(admin, "sincronizado")
        admin.locator('[data-testid=repo-last-sent]').get_by_text(homolog["commit"]["id"][:12]).wait_for(timeout=15_000)
        logout(page)

        # 4.1: quem tem acesso mas não gerencia o sistema não vê a configuração
        portal_python(
            "from appaiforge.services import directory\n"
            f"directory.create_group('e2e-repo-{suffix}')\n"
            f"directory.add_member('e2e-repo-{suffix}', '{viewer}')\n"
            f"directory.link_group_to_system('e2e-repo-{suffix}', '{slug}')\n"
        )
        login(page, viewer, "pw-e2e")
        page.goto(f"/systems/{system_id}?tab=repo")
        page.wait_for_timeout(2000)
        assert page.locator('[data-testid=section-repo]').count() == 0
        assert page.locator('[data-testid=app-panel]').count() == 0
    finally:
        gitlab.delete_project(project["id"])
