"""E2E com GitLab local: promoção por merge request, pipeline e tag; promoção sem token; chave só
leitura (change add-system-git-remote, tarefa 9.1). O dono envia e acompanha pelo cartão Publicação; o
token é do admin (change permissoes-e-conversa-em-foco)."""

import subprocess
import time
import uuid

import pytest

import gitlab
from conftest import PORTAL_CONTAINER
from test_repository_link import _open_repository, _send, _system_id, _wait_badge, _wait_publication
from test_repository_sync import _linked_system

pytestmark = pytest.mark.e2e


def _expect_notification(page, expected: str, timeout_ms: int = 30_000) -> None:
    """Espera uma notificação com `expected`; se outra aparecer, falha mostrando o texto dela."""
    deadline = time.time() + timeout_ms / 1000
    seen: list[str] = []
    while time.time() < deadline:
        texts = page.locator(".q-notification").all_inner_texts()
        seen.extend(t for t in texts if t not in seen)
        if any(expected in t for t in texts):
            return
        page.wait_for_timeout(300)
    raise AssertionError(f"notificação {expected!r} não apareceu; apareceram: {seen}")


def _wait_sent(slug: str, pid: int) -> None:
    """O envio do checkpoint termina logo depois da execução: espera ele chegar ao GitLab."""
    local = subprocess.run(["docker", "exec", PORTAL_CONTAINER, "git", "--git-dir", f"/gitdirs/{slug}",
                            "rev-parse", "main"], capture_output=True, text=True).stdout.strip()
    gitlab.wait_branch(pid, "homolog", sha=local)


def test_promocao_merge_e_tag_da_versao(page, admin):
    suffix = uuid.uuid4().hex[:8]
    slug, project = _linked_system(page, admin, suffix)
    pid = project["id"]
    send = page.locator('[data-testid=publication-send]')
    try:
        # token de projeto (Developer, api), cadastrado e testado pelo admin
        _open_repository(admin, _system_id(page))
        admin.locator('[data-testid=repo-token]').fill(gitlab.project_token(pid))
        admin.locator('[data-testid=repo-token-save]').click()
        _expect_notification(admin, "Token cadastrado")
        admin.locator('[data-testid=repo-token-test]').click()
        _expect_notification(admin, "Token válido")

        # o dono envia para aprovação e acompanha no cartão
        _send(page, "anote mudança para promover")
        _wait_sent(slug, pid)
        _wait_publication(page, "new")
        send.click()
        _expect_notification(page, "Enviado para aprovação")
        _wait_publication(page, "waiting")
        mrs = gitlab.open_mrs(pid)
        assert len(mrs) == 1
        assert page.locator('[data-testid=publication-link]').get_attribute("href") == mrs[0]["web_url"]

        # uma versão nova entra no mesmo pedido
        _send(page, "anote mais uma mudança")
        _wait_sent(slug, pid)
        page.get_by_text("A versão nova entra no mesmo pedido.").wait_for(timeout=30_000)
        assert len(gitlab.open_mrs(pid)) == 1, "nenhum MR duplicado"

        # pipeline de validação verde, merge pelo humano e tag criada pelo pipeline da main
        merged = gitlab.merge_when_green(pid, mrs[0]["iid"])
        assert merged["state"] == "merged"
        main_tip = gitlab.branch(pid, "main")["commit"]["id"]
        tag = gitlab.wait_tag(pid, main_tip)
        assert tag["name"].startswith("v1.0.")
        _wait_publication(page, "approved", timeout_ms=120_000)

        # pedido encerrado sem aprovação: o dono vê e pode enviar de novo
        _send(page, "anote mudança recusada")
        _wait_sent(slug, pid)
        _wait_publication(page, "new")
        send.click()
        _wait_publication(page, "waiting")
        gitlab.api("PUT", f"/projects/{pid}/merge_requests/{gitlab.open_mrs(pid)[0]['iid']}", {"state_event": "close"})
        _wait_publication(page, "closed", timeout_ms=120_000)

        # sem token, o envio só mostra o link de criação
        admin.locator('[data-testid=repo-token-remove]').click()
        _expect_notification(admin, "Token removido")
        send.click()
        link = page.locator('[data-testid=publication-fallback]')
        link.wait_for(timeout=30_000)
        href = link.get_attribute("href")
        assert "/-/merge_requests/new?" in href and "source_branch%5D=homolog" in href
        assert gitlab.open_mrs(pid) == []
    finally:
        gitlab.delete_project(pid)


def test_chave_somente_leitura_e_recusada_no_envio(page, admin):
    suffix = uuid.uuid4().hex[:8]
    slug, project = _linked_system(page, admin, suffix)
    pid = project["id"]
    try:
        # troca a chave de implantação por uma só de leitura
        for key in gitlab.api("GET", f"/projects/{pid}/deploy_keys"):
            gitlab.api("PUT", f"/projects/{pid}/deploy_keys/{key['id']}", {"can_push": False})
        before = gitlab.branch(pid, "homolog")["commit"]["id"]
        _send(page, "anote com chave só de leitura")
        _open_repository(admin, _system_id(page))
        _wait_badge(admin, "envio pendente")
        assert gitlab.branch(pid, "homolog")["commit"]["id"] == before
    finally:
        gitlab.delete_project(pid)
