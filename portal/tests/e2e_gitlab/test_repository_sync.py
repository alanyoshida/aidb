"""E2E com GitLab local: sincronização com merges humanos, alterações não salvas e divergência
(change add-system-git-remote, tarefas 5.4, 6.2 e 7.4)."""

import subprocess
import time
import uuid

import pytest

import gitlab
from catalog_flow import create_system, create_user, login, ready
from conftest import PORTAL_CONTAINER
from test_repository_link import (
    _link_repository,
    _open_repository,
    _send,
    _system_id,
    _wait_active,
    _wait_badge,
    _wait_publication,
)

pytestmark = pytest.mark.e2e


def _agent_write(slug: str, path: str, content: str) -> None:
    """Escreve no workspace fora de uma execução, no lugar do agente. Como root: no stack E2E o
    harness fake roda dentro do portal e cria os arquivos como root, então o uid do agente não
    conseguiria sobrescrevê-los (no ambiente real o agente é dono do que escreve)."""
    subprocess.run(["docker", "exec", PORTAL_CONTAINER, "sh", "-c",
                    f'mkdir -p "$(dirname /workspaces/{slug}/{path})" && printf "%s" "$1" > /workspaces/{slug}/{path}',
                    "sh", content], check=True)


def _agent_read(slug: str, path: str) -> str | None:
    r = subprocess.run(["docker", "exec", PORTAL_CONTAINER, "cat", f"/workspaces/{slug}/{path}"],
                       capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def _linked_system(page, admin, suffix: str):
    """Editor, sistema e projeto vazio no GitLab, ligados pelo admin e com um primeiro envio."""
    editor = f"sync-editor-{suffix}@e2e.local"
    slug = f"sync-{suffix}"
    create_user(admin, editor, "pw-e2e", "editor")
    project = gitlab.create_system_project(f"sincronia-{suffix}")
    login(page, editor, "pw-e2e")
    create_system(page, "Sistema Sincronia", slug)
    _wait_active(page)
    _link_repository(admin, _system_id(page), project)
    _send(page, "anote base")
    gitlab.wait_branch(project["id"], "homolog")
    gitlab.bootstrap_main(project["id"])
    return slug, project


def test_merge_humano_chega_antes_da_execucao_seguinte(page, admin):
    suffix = uuid.uuid4().hex[:8]
    slug, project = _linked_system(page, admin, suffix)
    try:
        merged = gitlab.human_merge_request(project["id"], "homolog", "humano.txt", "do merge request\n",
                                            "adiciona humano.txt")
        assert merged["state"] == "merged"
        _send(page, "anote depois do merge")
        assert _agent_read(slug, "humano.txt") == "do merge request\n"
        tip = gitlab.wait_branch(project["id"], "homolog")["commit"]["id"]
        local = subprocess.run(["docker", "exec", PORTAL_CONTAINER, "git", "--git-dir", f"/gitdirs/{slug}",
                                "rev-parse", "main"], capture_output=True, text=True).stdout.strip()
        deadline = time.time() + 60
        while tip != local and time.time() < deadline:
            time.sleep(2)
            tip = gitlab.branch(project["id"], "homolog")["commit"]["id"]
        assert tip == local, "o envio depois do merge humano foi aceito"
        page.locator('[data-testid="checkpoint-entry:remote"]').first.wait_for(timeout=30_000)
    finally:
        gitlab.delete_project(project["id"])


def test_alteracoes_nao_salvas_bloqueiam_e_o_editor_decide(page, admin):
    suffix = uuid.uuid4().hex[:8]
    slug, project = _linked_system(page, admin, suffix)
    notice = page.locator('[data-testid=unsaved-notice]')
    try:
        # guardar: o pedido volta ao campo e a decisão fica na conversa, para o próprio editor
        gitlab.commit_file(project["id"], "homolog", "remoto-1.txt", "um\n", "mudança no remoto")
        _agent_write(slug, "rascunho.txt", "guardar\n")
        field = page.locator('[data-testid=chat-input]')
        field.fill("crie o painel")
        page.locator('[data-testid=chat-send]').click()
        notice.wait_for(timeout=60_000)
        page.wait_for_function("e => e.value === 'crie o painel'", arg=field.element_handle(), timeout=15_000)
        page.reload()
        notice.wait_for(timeout=30_000)
        ready(page)
        page.locator('[data-testid=unsaved-save]').click()
        page.get_by_text("Alterações guardadas numa versão").wait_for(timeout=60_000)
        notice.wait_for(state="detached", timeout=60_000)
        assert _agent_read(slug, "rascunho.txt") == "guardar\n" and _agent_read(slug, "remoto-1.txt") == "um\n"

        # descartar: o admin sincroniza, o editor decide
        gitlab.commit_file(project["id"], "homolog", "remoto-2.txt", "dois\n", "outra mudança no remoto")
        _agent_write(slug, "lixo.txt", "jogar fora\n")
        _open_repository(admin, _system_id(page))
        admin.locator('[data-testid=repo-sync-now]').click()
        admin.locator('[data-testid=repo-unsaved]').wait_for(state="visible", timeout=60_000)
        notice.wait_for(timeout=15_000)
        page.locator('[data-testid=unsaved-discard]').click()
        page.locator('[data-testid=confirm-action]:visible').click()
        page.get_by_text("Alterações descartadas").wait_for(timeout=60_000)
        notice.wait_for(state="detached", timeout=60_000)
        assert _agent_read(slug, "lixo.txt") is None and _agent_read(slug, "remoto-2.txt") == "dois\n"
        admin.locator('[data-testid=repo-unsaved]').wait_for(state="hidden", timeout=15_000)
    finally:
        gitlab.delete_project(project["id"])


def test_divergencia_avisa_o_dono_e_o_admin_adota_o_remoto(page, admin):
    suffix = uuid.uuid4().hex[:8]
    slug, project = _linked_system(page, admin, suffix)
    try:
        gitlab.commit_file(project["id"], "homolog", "notas.txt", "do humano\n", "humano altera as notas")
        _agent_write(slug, "notas.txt", "do agente\n")
        page.locator('[data-testid=version-create]').click()

        # o dono vê que precisa de um administrador, sem detalhe de git, e o avisa
        _wait_publication(page, "blocked")
        card = page.locator('[data-testid=app-publication]')
        card.locator('[data-testid=ask-admin]').click()
        card.locator('[data-testid=ask-admin-sent]').wait_for(timeout=15_000)

        _open_repository(admin, _system_id(page))
        _wait_badge(admin, "divergente")
        admin.locator('[data-testid=repo-diverged]').wait_for(state="visible", timeout=15_000)
        assert "notas.txt" in admin.locator('[data-testid=repo-conflict-files]').inner_text()
        assert _agent_read(slug, "notas.txt") == "do agente\n", "sem marcas de conflito"

        admin.locator('[data-testid=repo-adopt]').click()
        admin.locator('[data-testid=repo-adopt-list]').get_by_text("versão guardada na tela da app").wait_for(timeout=15_000)
        admin.locator('[data-testid=repo-adopt-confirm]').click()
        admin.get_by_text("Versão do remoto adotada").wait_for(timeout=60_000)
        _wait_badge(admin, "sincronizado")
        assert _agent_read(slug, "notas.txt") == "do humano\n"
        page.locator('[data-testid=app-publication] [data-state=blocked]').wait_for(state="detached", timeout=30_000)
    finally:
        gitlab.delete_project(project["id"])
