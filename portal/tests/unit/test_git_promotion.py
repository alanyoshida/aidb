"""Promoção pela API do GitLab e teste do token (change add-system-git-remote, tarefa 8.1),
contra um servidor HTTP falso que imita a API."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from appaiforge import auth
from appaiforge.models import UserType
from appaiforge.services import git_remote
from tests.conftest import admin_user

TOKEN = "tok-token-de-teste"


class FakeGitLab:
    def __init__(self):
        self.open_mrs: list[dict] = []
        self.created: list[dict] = []
        self.access_level = 30
        self.reject_token = False
        self.mr_state = "opened"
        self.checks = 0

        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _auth(self):
                if fake.reject_token or self.headers.get("PRIVATE-TOKEN") != TOKEN:
                    self._send(401, {"message": "401 Unauthorized"})
                    return False
                return True

            def do_GET(self):
                if not self._auth():
                    return
                if self.path == "/api/v4/projects/time%2Fapp/merge_requests/7":
                    fake.checks += 1
                    return self._send(200, {"iid": 7, "state": fake.mr_state, "sha": "c" * 40})
                if self.path.startswith("/api/v4/projects/time%2Fapp/merge_requests"):
                    assert "source_branch=homolog" in self.path and "target_branch=main" in self.path
                    return self._send(200, fake.open_mrs)
                if self.path == "/api/v4/projects/time%2Fapp":
                    return self._send(200, {"path_with_namespace": "time/app",
                                            "permissions": {"project_access": {"access_level": fake.access_level},
                                                            "group_access": None}})
                self._send(404, {"message": "404"})

            def do_POST(self):
                if not self._auth():
                    return
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.created.append(body)
                mr = {"iid": 7, "web_url": "http://gitlab.test/time/app/-/merge_requests/7"}
                fake.open_mrs.append(mr)
                self._send(201, mr)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}"


@pytest.fixture()
def gitlab():
    fake = FakeGitLab()
    yield fake
    fake.server.shutdown()


@pytest.fixture()
def linked_system(clean_db, gitlab, monkeypatch):
    from appaiforge import git_sync
    from appaiforge.services.systems import create_system

    owner = auth.create_user("promo@t.local", "pw", UserType.editor.value)
    system = create_system(owner, "Promo", "promo-api")
    git_remote.configure(system, admin_user(), url="git@gitlab.test:time/app.git", api_url=gitlab.url)
    git_sync._update_remote(system.id, enabled=True, host_key="ssh-ed25519 AAAA", state="synced")
    monkeypatch.setattr(git_sync, "_has_unsent", lambda system, branch: False)
    monkeypatch.setattr(git_sync, "system_tip", lambda system: "b" * 40)
    return owner, system


def test_sem_token_mostra_o_link_de_criacao(linked_system, gitlab):
    from appaiforge import git_sync

    owner, system = linked_system
    result = git_sync.request_promotion(system, owner)
    assert result["fallback"] and not gitlab.created
    assert result["url"].endswith("/time/app/-/merge_requests/new?merge_request%5Bsource_branch%5D=homolog"
                                  "&merge_request%5Btarget_branch%5D=main")


def test_com_token_abre_o_mr_e_depois_mostra_o_existente(linked_system, gitlab):
    from appaiforge import git_sync

    owner, system = linked_system
    git_remote.set_api_token(system, admin_user(), TOKEN)
    first = git_sync.request_promotion(system, owner)
    assert first["created"] and first["url"].endswith("/merge_requests/7")
    assert gitlab.created[0]["source_branch"] == "homolog" and gitlab.created[0]["target_branch"] == "main"
    second = git_sync.request_promotion(system, owner)
    assert second["existing"] and second["url"] == first["url"]
    assert len(gitlab.created) == 1, "nenhum MR duplicado"
    assert git_remote.get_view(system)["last_mr_url"] == first["url"]


def test_token_recusado_cai_no_link(linked_system, gitlab):
    from appaiforge import git_sync

    owner, system = linked_system
    git_remote.set_api_token(system, admin_user(), "tok-errado")
    result = git_sync.request_promotion(system, owner)
    assert result["fallback"] and "recusou" in result["message"]
    with pytest.raises(git_sync.RemoteError, match="recusou"):
        git_sync.check_api_token(system, admin_user())


def test_teste_do_token_confere_permissao(linked_system, gitlab):
    from appaiforge import git_sync

    owner, system = linked_system
    git_remote.set_api_token(system, admin_user(), TOKEN)
    assert "Token válido" in git_sync.check_api_token(system, admin_user())
    gitlab.access_level = 20  # Reporter
    with pytest.raises(git_sync.RemoteError, match="Developer"):
        git_sync.check_api_token(system, admin_user())
    assert not gitlab.created, "o teste não escreve nada"


@pytest.mark.parametrize("state", ["diverged", "error"])
def test_envio_recusado_quando_so_o_admin_resolve(linked_system, gitlab, state):
    from appaiforge import git_sync

    owner, system = linked_system
    git_sync._update_remote(system.id, state=state)
    with pytest.raises(git_remote.InvalidRemote, match="administrador precisa resolver"):
        git_sync.request_promotion(system, owner)
    assert not gitlab.created


def test_envio_pendente_e_concluido_antes(linked_system, gitlab, monkeypatch):
    from appaiforge import git_sync

    owner, system = linked_system
    git_remote.set_api_token(system, admin_user(), TOKEN)
    git_sync._update_remote(system.id, state="pending")
    calls = []
    monkeypatch.setattr(git_sync, "sync", lambda *a: calls.append("sync"))
    monkeypatch.setattr(git_sync, "_push", lambda *a: calls.append("push") or {"sent": "abc", "error": None, "kind": None})
    assert git_sync.request_promotion(system, owner)["created"]
    assert calls == ["sync", "push"]


def test_envio_com_o_remoto_fora_do_ar_nao_abre_nada(linked_system, gitlab, monkeypatch):
    from appaiforge import git_sync

    owner, system = linked_system
    git_remote.set_api_token(system, admin_user(), TOKEN)
    git_sync._update_remote(system.id, state="pending")

    def fora_do_ar(*a):
        raise git_sync.RemoteError("sem rota", "unreachable")

    monkeypatch.setattr(git_sync, "sync", fora_do_ar)
    monkeypatch.setattr(git_sync, "push", fora_do_ar)
    with pytest.raises(git_sync.RemoteError, match="não respondeu. Suas versões estão guardadas"):
        git_sync.request_promotion(system, owner)
    assert not gitlab.created


# --- acompanhamento da aprovação (change permissoes-e-conversa-em-foco, D6) -----------------------

@pytest.fixture()
def sent(linked_system, gitlab, monkeypatch):
    """Um envio já feito, com três versões no histórico (a mais nova veio depois do envio)."""
    from datetime import datetime, timedelta, timezone

    from appaiforge import git_sync
    from appaiforge.db import session_scope
    from appaiforge.models import Checkpoint

    owner, system = linked_system
    git_remote.set_api_token(system, admin_user(), TOKEN)
    monkeypatch.setattr(git_sync, "_system_has", lambda system, sha: True)
    monkeypatch.setattr(git_sync, "_approval_attempts", {})

    def version(letter, minutes):
        with session_scope() as s:
            s.add(Checkpoint(system_id=system.id, git_sha=letter * 40, message=letter, author_id=owner.id,
                             author_email=owner.email, created_at=datetime.now(timezone.utc) + timedelta(minutes=minutes)))

    version("a", -10)
    version("b", -5)
    git_sync.request_promotion(system, owner)
    return owner, system, version, lambda: git_sync._approval_attempts.clear()


def _publication(system) -> dict:
    from appaiforge.publication import publication

    return publication(system)


def test_versoes_novas_contam_a_partir_do_envio(sent):
    _, system, version, _ = sent
    view = _publication(system)
    assert (view["state"], view["new"]) == ("waiting", 0)
    assert view["url"].endswith("/merge_requests/7") and view["sent_at"]
    version("c", 1)
    assert (_publication(system)["state"], _publication(system)["new"]) == ("waiting", 1)


def test_pedido_aprovado_inclui_o_que_entrou_depois_do_envio(sent, gitlab):
    from appaiforge import git_sync

    _, system, version, _ = sent
    version("c", 1)  # enviada com o pedido aberto: o GitLab devolve ela como o último commit
    gitlab.mr_state = "merged"
    assert git_sync.refresh_approval(system)
    assert (_publication(system)["state"], _publication(system)["new"]) == ("approved", 0)
    version("d", 2)
    assert (_publication(system)["state"], _publication(system)["new"]) == ("new", 1)


def test_pedido_fechado_sem_aprovacao_permite_enviar_de_novo(sent, gitlab):
    from appaiforge import git_sync

    owner, system, _, again = sent
    gitlab.mr_state = "closed"
    git_sync.refresh_approval(system)
    assert _publication(system)["state"] == "closed"
    gitlab.open_mrs.clear()
    assert git_sync.request_promotion(system, owner)["created"]
    assert _publication(system)["state"] == "waiting"


def test_consulta_no_maximo_uma_vez_por_minuto(sent, gitlab):
    from appaiforge import git_sync

    _, system, _, again = sent
    assert git_sync.refresh_approval(system) and not git_sync.refresh_approval(system)
    assert gitlab.checks == 1
    again()
    assert git_sync.refresh_approval(system) and gitlab.checks == 2


def test_gitlab_fora_do_ar_mantem_o_ultimo_estado(sent, gitlab):
    from appaiforge import git_sync

    _, system, _, again = sent
    git_sync.refresh_approval(system)
    before = _publication(system)
    again()
    gitlab.reject_token = True
    assert not git_sync.refresh_approval(system)
    assert _publication(system) == before and before["checked_at"]


def test_trocar_o_repositorio_esquece_o_envio_anterior(sent):
    _, system, _, _ = sent
    git_remote.configure(system, admin_user(), url="git@gitlab.test:time/outra.git")
    view = git_remote.get_view(system)
    assert view["mr_state"] is None and view["last_mr_url"] is None


def test_api_inacessivel_vira_mensagem_com_o_endereco(linked_system, gitlab):
    """Piloto: com a URL da API errada (https://gitlab num GitLab só http), "Testar token" falhava
    sem nada na tela, porque o erro de conexão do httpx escapava do tratamento."""
    from appaiforge import git_sync

    owner, system = linked_system
    git_remote.configure(system, admin_user(), url="git@gitlab.test:time/app.git", api_url="http://127.0.0.1:9")
    git_remote.set_api_token(system, admin_user(), TOKEN)
    with pytest.raises(git_sync.RemoteError, match="inacessível em http://127.0.0.1:9") as exc:
        git_sync.check_api_token(system, admin_user())
    assert exc.value.kind == "unreachable"
    with pytest.raises(git_sync.RemoteError, match="inacessível"):
        git_sync.request_promotion(system, owner)
