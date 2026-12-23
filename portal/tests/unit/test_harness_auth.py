"""Autenticação da API do agente (change authenticate-agent-harness-api).

Cobre o caminho inteiro sem container: o proxy autenticador real do supervisor
(`afsupervisor.harness_auth`) na frente de um opencode falso que exige a senha interna, e os
clientes do portal (`OpencodeHarness`, `ClaudeCodeHarness`) falando com ele com e sem o token do
sistema; mais a geração/guarda do token no portal e a entrega, no provisionamento, só do resumo
SHA-256 dele (change keep-harness-token-out-of-container)."""

import base64
import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import httpx
import pytest

from afsupervisor import harness_auth as proxy_auth
from appaiforge.harness.base import RunEvent
from appaiforge.harness.claude_code import ClaudeCodeHarness
from appaiforge.harness.opencode import UNAUTHORIZED_MESSAGE, OpencodeHarness

TOKEN = "token-do-sistema-a"
OTHER_TOKEN = "token-do-sistema-b"
BACKEND_PASSWORD = "senha-interna-do-boot"
SESSION = "ses_1"
BEARER = {"Authorization": f"Bearer {TOKEN}"}
# O container só tem o resumo do token (change keep-harness-token-out-of-container).
DIGEST = hashlib.sha256(TOKEN.encode()).hexdigest()


def _sse(events: list[dict]) -> bytes:
    return "".join(f"data: {json.dumps(e)}\n\n" for e in events).encode()


def _serve(handler) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    return server


@pytest.fixture()
def backend():
    """opencode falso: como o real com `OPENCODE_SERVER_PASSWORD`, só atende Basic com a senha."""
    state = {"calls": [], "auth": [], "events": [], "gate": threading.Event(), "hold_second_event": False}
    expected = "Basic " + base64.b64encode(f"opencode:{BACKEND_PASSWORD}".encode()).decode()

    class Handler(BaseHTTPRequestHandler):
        def _json(self, payload, code=200):
            body = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _enter(self) -> bool:
            state["auth"].append(self.headers.get("Authorization"))
            if self.headers.get("Authorization") != expected:
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="Secure Area"')
                self.send_header("Content-Length", "0")
                self.end_headers()
                return False
            state["calls"].append((self.command, self.path))
            return True

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if not self._enter():
                return
            state["last_body"] = body
            if self.path == "/session":
                return self._json({"id": SESSION})
            if self.path == f"/session/{SESSION}/prompt_async":
                self.send_response(204)
                self.end_headers()
                return
            self._json(True)

        def do_GET(self):
            if not self._enter():
                return
            if self.path == "/command":
                return self._json([])
            if self.path == "/event":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                events = state["events"]
                if state["hold_second_event"]:
                    self.wfile.write(_sse(events[:1]))
                    self.wfile.flush()
                    state["gate"].wait(5)
                    events = events[1:]
                self.wfile.write(_sse(events))
                return
            self._json({"error": "not found"}, 404)

        def log_message(self, *a):
            pass

    server = _serve(Handler)
    state["port"] = server.server_port
    yield state
    state["gate"].set()
    server.shutdown()


@pytest.fixture()
def proxy(backend):
    server = proxy_auth.start_proxy(DIGEST, 0, backend["port"], BACKEND_PASSWORD, listen_host="127.0.0.1")
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


# --- proxy autenticador do supervisor ---------------------------------------------------------

@pytest.mark.parametrize("headers", [
    {},
    {"Authorization": f"Bearer {OTHER_TOKEN}"},
    {"Authorization": "Bearer"},
    {"Authorization": TOKEN},
    # nem a senha interna, apresentada direto na porta do harness, abre a API
    {"Authorization": "Basic " + base64.b64encode(f"opencode:{BACKEND_PASSWORD}".encode()).decode()},
], ids=["sem-token", "token-de-outro-sistema", "bearer-vazio", "sem-esquema", "senha-interna"])
@pytest.mark.parametrize("method,path", [
    ("GET", "/session"), ("GET", "/event"), ("GET", "/config"), ("POST", "/session"),
    ("POST", f"/session/{SESSION}/permissions/per_1"), ("POST", f"/session/{SESSION}/prompt_async"),
    ("OPTIONS", "/session"), ("DELETE", f"/session/{SESSION}"),
])
def test_proxy_recusa_com_401_e_nada_chega_ao_agente(proxy, backend, headers, method, path):
    resp = httpx.request(method, proxy + path, headers=headers, timeout=5)
    assert resp.status_code == 401
    assert resp.headers["www-authenticate"] == "Bearer"
    assert backend["calls"] == [] and backend["auth"] == []


def test_proxy_com_token_repassa_e_troca_a_credencial(proxy, backend):
    resp = httpx.post(proxy + "/session", json={"title": "x"}, headers=BEARER, timeout=5)
    assert resp.status_code == 200 and resp.json() == {"id": SESSION}
    assert backend["calls"] == [("POST", "/session")]
    assert json.loads(backend["last_body"]) == {"title": "x"}
    # o agente recebe só a senha interna; o token do portal não passa do proxy
    assert backend["auth"][0].startswith("Basic ")
    assert TOKEN not in backend["auth"][0]


def test_proxy_repassa_o_fluxo_de_eventos_sem_esperar_o_fim(proxy, backend):
    backend["events"] = [{"n": 1}, {"n": 2}]
    backend["hold_second_event"] = True
    with httpx.stream("GET", proxy + "/event", headers=BEARER, timeout=5) as sse:
        assert sse.status_code == 200
        lines = sse.iter_lines()
        first = next(line for line in lines if line.startswith("data: "))
        assert json.loads(first[6:]) == {"n": 1}  # chegou com o agente ainda segurando o segundo
        backend["gate"].set()
        second = next(line for line in lines if line.startswith("data: "))
        assert json.loads(second[6:]) == {"n": 2}


def test_proxy_responde_502_com_o_agente_fora_do_ar():
    import socket

    with socket.socket() as s:  # porta livre, sem ninguém escutando
        s.bind(("127.0.0.1", 0))
        dead_port = s.getsockname()[1]
    server = proxy_auth.start_proxy(DIGEST, 0, dead_port, BACKEND_PASSWORD, listen_host="127.0.0.1")
    try:
        resp = httpx.get(f"http://127.0.0.1:{server.server_address[1]}/session", headers=BEARER, timeout=5)
        assert resp.status_code == 502
    finally:
        server.shutdown()


def test_proxy_nao_esconde_falha_de_credencial_interna(backend):
    """Senha interna divergente: o 401 do agente volta ao cliente, mas sem pedir Basic."""
    server = proxy_auth.start_proxy(DIGEST, 0, backend["port"], "outra-senha", listen_host="127.0.0.1")
    try:
        resp = httpx.get(f"http://127.0.0.1:{server.server_address[1]}/session", headers=BEARER, timeout=5)
        assert resp.status_code == 401
        assert "www-authenticate" not in resp.headers
    finally:
        server.shutdown()


def test_proxy_nao_sobe_sem_o_resumo_do_token():
    with pytest.raises(ValueError):
        proxy_auth.start_proxy("", 0, 1, BACKEND_PASSWORD, listen_host="127.0.0.1")


def test_comparacao_do_token_e_em_tempo_constante(monkeypatch):
    seen = []
    real = proxy_auth.hmac.compare_digest
    monkeypatch.setattr(proxy_auth.hmac, "compare_digest", lambda a, b: seen.append((a, b)) or real(a, b))
    assert proxy_auth.bearer_matches(f"Bearer {TOKEN}", DIGEST) is True
    assert proxy_auth.bearer_matches("Bearer errado", DIGEST) is False
    assert proxy_auth.bearer_matches(None, DIGEST) is False
    assert proxy_auth.bearer_matches("Bearer ", "") is False  # resumo vazio nunca casa
    assert len(seen) == 3 and all(b == DIGEST.encode() for _, b in seen)


def test_o_resumo_confere_mas_nao_serve_de_credencial():
    """Quem lê o resumo (a env do container, um exec) não abre a API apresentando-o."""
    assert proxy_auth.bearer_matches(f"Bearer {DIGEST}", DIGEST) is False
    assert proxy_auth.bearer_matches(f"Bearer {TOKEN}", TOKEN) is False  # token em claro não é resumo


@pytest.mark.parametrize("value", [None, "", "abc", "g" * 64, "a" * 63, "a" * 65, TOKEN])
def test_resumo_malformado_vale_como_ausente(value):
    assert proxy_auth.normalize_digest(value) == ""


def test_resumo_e_normalizado():
    assert proxy_auth.normalize_digest(f" {DIGEST.upper()}\n") == DIGEST


def test_proxy_recusa_quem_apresenta_o_resumo(proxy, backend):
    """O que a env do container mostra não autentica ninguém."""
    resp = httpx.get(proxy + "/session", headers={"Authorization": f"Bearer {DIGEST}"}, timeout=5)
    assert resp.status_code == 401 and backend["calls"] == []


# --- portal -> proxy -> agente ----------------------------------------------------------------

SYSTEM = {"slug": "sistema-a", "provider": "glm", "model": "glm-4.6"}


def _evt(type_, **props):
    return {"type": type_, "properties": {"sessionID": SESSION, **props}}


def _run(harness, prompt="faça") -> list[RunEvent]:
    events: list[RunEvent] = []
    harness.run(SYSTEM, SESSION, prompt, events.append)
    return events


def test_portal_com_token_conversa_com_o_agente(proxy, backend):
    backend["events"] = [
        _evt("message.updated", info={"id": "m1", "role": "assistant"}),
        _evt("message.part.updated", part={"type": "text", "text": "pronto", "messageID": "m1"}),
        _evt("session.status", status={"type": "idle"}),
    ]
    harness = OpencodeHarness(lambda s: proxy, resolve_auth=lambda s: BEARER)
    assert harness.create_session(SYSTEM) == SESSION
    kinds = [e.kind for e in _run(harness)]
    assert kinds == ["run_started", "message", "run_finished"]
    harness.reply_gate(SYSTEM, SESSION, "per_1", approve=True)
    harness.reply_question(SYSTEM, SESSION, "q_1", "sim")
    harness.reject_question(SYSTEM, SESSION, "q_2")
    harness.interrupt(SYSTEM, SESSION)
    assert harness.list_commands(SYSTEM) == []
    assert ("POST", f"/session/{SESSION}/permissions/per_1") in backend["calls"]
    assert ("POST", f"/session/{SESSION}/prompt_async") in backend["calls"]
    assert ("POST", f"/session/{SESSION}/abort") in backend["calls"]
    assert ("POST", "/question/q_1/reply") in backend["calls"]
    assert ("POST", "/question/q_2/reject") in backend["calls"]


@pytest.mark.parametrize("auth", [{}, {"Authorization": f"Bearer {OTHER_TOKEN}"}], ids=["sem-token", "token-errado"])
def test_portal_sem_o_token_certo_recebe_401_em_todo_o_caminho(proxy, backend, auth):
    harness = OpencodeHarness(lambda s: proxy, resolve_auth=lambda s: auth)
    with pytest.raises(httpx.HTTPStatusError) as exc:
        harness.create_session(SYSTEM)
    assert exc.value.response.status_code == 401
    events = _run(harness)
    assert [e.kind for e in events] == ["run_started", "run_error"]
    assert events[-1].text == UNAUTHORIZED_MESSAGE
    harness.reply_gate(SYSTEM, SESSION, "per_1", approve=True)  # registra a falha, não levanta
    harness.interrupt(SYSTEM, SESSION)
    assert backend["calls"] == []  # nenhuma permissão respondida, nenhuma sessão tocada


def test_harness_sem_resolvedor_de_autenticacao_nao_envia_cabecalho(proxy, backend):
    with pytest.raises(httpx.HTTPStatusError):
        OpencodeHarness(lambda s: proxy).create_session(SYSTEM)


# --- portal -> shim do claude-code ------------------------------------------------------------

@pytest.fixture()
def bearer_shim():
    """Shim falso que, como o real, recusa toda rota sem o token do sistema."""
    state = {"calls": []}

    class Handler(BaseHTTPRequestHandler):
        def _json(self, payload, code=200):
            body = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _ok(self) -> bool:
            if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                self._json({"error": "401"}, 401)
                return False
            state["calls"].append((self.command, self.path))
            return True

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if self._ok():
                self._json({"id": SESSION} if self.path == "/session" else {"ok": True})

        def do_GET(self):
            if self._ok():
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(_sse([{"type": "result", "subtype": "success", "session_id": SESSION}]))

        def log_message(self, *a):
            pass

    server = _serve(Handler)
    state["base"] = f"http://127.0.0.1:{server.server_port}"
    yield state
    server.shutdown()


def test_claude_code_com_token_conversa_com_o_shim(bearer_shim):
    harness = ClaudeCodeHarness(lambda s: bearer_shim["base"], resolve_auth=lambda s: BEARER)
    assert harness.create_session(SYSTEM) == SESSION
    events = _run(harness)
    assert events[0].kind == "run_started" and events[-1].kind == "run_finished"
    harness.interrupt(SYSTEM, SESSION)
    assert bearer_shim["calls"] == [
        ("POST", "/session"), ("POST", f"/session/{SESSION}/prompt"), ("GET", "/event"),
        ("POST", f"/session/{SESSION}/abort"),
    ]


def test_claude_code_sem_token_recebe_401(bearer_shim):
    harness = ClaudeCodeHarness(lambda s: bearer_shim["base"])
    with pytest.raises(httpx.HTTPStatusError) as exc:
        harness.create_session(SYSTEM)
    assert exc.value.response.status_code == 401
    with pytest.raises(httpx.HTTPStatusError):
        _run(harness)
    assert bearer_shim["calls"] == []


# --- token no portal --------------------------------------------------------------------------

@pytest.fixture()
def editor(clean_db):
    from appaiforge import auth
    from appaiforge.models import UserType

    return auth.create_user("harness-auth@t.local", "pw", UserType.editor.value)


def test_token_e_gerado_uma_vez_cifrado_e_diferente_por_sistema(editor):
    from appaiforge.db import session_scope
    from appaiforge.harness_auth import auth_headers, harness_token
    from appaiforge.models import System
    from appaiforge.services.systems import create_system

    a = create_system(editor, "A", "auth-a")
    b = create_system(editor, "B", "auth-b")
    token_a = harness_token(a.slug)
    assert token_a and len(token_a) >= 43  # 32 bytes aleatórios em base64url
    assert harness_token(a.slug) == token_a  # estável entre leituras (e reprovisionamentos)
    assert harness_token(b.slug) != token_a
    with session_scope() as s:
        stored = s.get(System, a.id).harness_token_encrypted
    assert stored and token_a not in stored  # cifrado em repouso
    assert auth_headers({"slug": a.slug}) == {"Authorization": f"Bearer {token_a}"}


def test_sistema_desconhecido_nao_ganha_cabecalho(clean_db):
    from appaiforge.harness_auth import auth_headers, harness_token

    assert harness_token("nao-existe") is None
    assert auth_headers({"slug": "nao-existe"}) == {}
    assert auth_headers({}) == {}


def test_fila_do_agente_monta_os_harness_com_o_token_do_sistema(editor):
    from appaiforge import agent_queue
    from appaiforge.harness_auth import harness_token
    from appaiforge.services.systems import create_system

    system = create_system(editor, "Fila", "auth-fila")
    for protocol, factory in agent_queue.HARNESS_IMPLEMENTATIONS.items():
        harness = factory()
        assert harness.resolve_auth({"slug": system.slug}) == {
            "Authorization": f"Bearer {harness_token(system.slug)}"
        }, protocol


class _CapturingDriver:
    def __init__(self):
        self.env = None

    def ensure_ready(self):
        pass

    def provision(self, system, *, env, manifest):
        self.env = env
        return "unit"


def _provision(system, monkeypatch) -> dict:
    driver = _CapturingDriver()
    monkeypatch.setattr("appaiforge.drivers.get_driver", lambda: driver)
    monkeypatch.setattr("appaiforge.provisioning.set_container", lambda *a: None)
    monkeypatch.setattr("appaiforge.provisioning.write_opencode_config", lambda *a, **kw: None)
    monkeypatch.setattr("appaiforge.provisioning.write_agent_profile", lambda *a, **kw: None)
    monkeypatch.setattr("appaiforge.provisioning._provider_env", lambda *a: {})
    monkeypatch.setattr("appaiforge.provisioning._connection_env", lambda *a: {})
    from appaiforge.provisioning import provision_system

    provision_system(system)
    return driver.env


def test_provisionamento_entrega_so_o_resumo_do_token_ao_driver(editor, monkeypatch):
    """A env que o driver recebe (e que todo exec no container herda) não tem o token."""
    from appaiforge.harness_auth import harness_token
    from appaiforge.services.systems import create_system

    system = create_system(editor, "Prov", "auth-prov")
    env = _provision(system, monkeypatch)
    token = harness_token(system.slug)
    assert "AIDB_HARNESS_TOKEN" not in env
    assert all(token not in str(value) for value in env.values())
    assert env["AIDB_HARNESS_TOKEN_SHA256"] == hashlib.sha256(token.encode()).hexdigest()
    # estável entre reprovisionamentos: o container reiniciado ou recriado confere o mesmo token
    assert _provision(system, monkeypatch)["AIDB_HARNESS_TOKEN_SHA256"] == env["AIDB_HARNESS_TOKEN_SHA256"]


def test_supervisor_confere_o_token_do_portal_com_o_resumo_provisionado(editor, monkeypatch):
    """De ponta a ponta sem container: o que o provisionamento entrega basta ao supervisor para
    aceitar o token que o portal envia, e só ele."""
    from appaiforge.harness_auth import auth_headers
    from appaiforge.services.systems import create_system

    system = create_system(editor, "Ponta", "auth-ponta")
    other = create_system(editor, "Outro", "auth-outro")
    digest = proxy_auth.normalize_digest(_provision(system, monkeypatch)["AIDB_HARNESS_TOKEN_SHA256"])
    assert digest
    assert proxy_auth.bearer_matches(auth_headers({"slug": system.slug})["Authorization"], digest) is True
    assert proxy_auth.bearer_matches(auth_headers({"slug": other.slug})["Authorization"], digest) is False
    assert proxy_auth.bearer_matches(f"Bearer {digest}", digest) is False


def test_sistema_so_implantacao_nao_recebe_resumo(editor, monkeypatch, tmp_path):
    from appaiforge.config import get_settings
    from appaiforge.services.systems import KIND_DEPLOY_ONLY, create_system

    monkeypatch.setattr(get_settings(), "configs_dir", str(tmp_path))
    system = create_system(editor, "Deploy", "auth-deploy", kind=KIND_DEPLOY_ONLY)
    env = _provision(system, monkeypatch)
    assert "AIDB_HARNESS_TOKEN_SHA256" not in env and "AIDB_HARNESS_TOKEN" not in env


def test_perfil_entregue_declara_a_autenticacao_e_nao_carrega_o_token(editor, tmp_path):
    from appaiforge.harness_auth import harness_token
    from appaiforge.provisioning import write_agent_profile
    from appaiforge.services.systems import create_system

    system = create_system(editor, "Perfil", "auth-perfil")
    token = harness_token(system.slug)
    payload = write_agent_profile(system, str(tmp_path), [])
    assert payload["harness_auth"] == "supervisor-proxy"
    assert payload["harness_port"] == 4096 and payload["harness_backend_port"] == 4097
    assert payload["backend_password_env"] == "OPENCODE_SERVER_PASSWORD"
    # o agente escuta só em loopback, na porta interna; é essa que ele pode abrir no Landlock
    assert payload["command"] == ["opencode", "serve", "--hostname", "127.0.0.1", "--port", "4097"]
    assert payload["bind_tcp_ports"] == [4097]
    assert 4096 not in payload["connect_tcp_ports"] and 4097 not in payload["connect_tcp_ports"]
    assert token not in (tmp_path / "agent-profile.json").read_text()


# --- Service do driver Kubernetes -------------------------------------------------------------

def _published_ports(monkeypatch, system) -> list[str]:
    from appaiforge.drivers import kubernetes_driver as kd

    seen = {}

    class _Core:
        def replace_namespaced_service(self, name, namespace, body):
            seen["ports"] = [p.name for p in body.spec.ports]

    class _Custom:
        def get_namespaced_custom_object(self, *a):
            from kubernetes.client.rest import ApiException

            raise ApiException(status=404)

        def create_namespaced_custom_object(self, *a):
            pass

        def delete_namespaced_custom_object(self, *a):
            from kubernetes.client.rest import ApiException

            raise ApiException(status=404)

    monkeypatch.setattr(kd, "_api", lambda: _Core())
    monkeypatch.setattr(kd, "_custom_api", lambda: _Custom())
    kd.KubernetesProvisioningDriver().publish(system)
    return seen["ports"]


def test_service_de_sistema_com_agente_publica_a_porta_do_harness(monkeypatch):
    system = SimpleNamespace(slug="erp", agent_profile="opencode", kind="agent")
    assert _published_ports(monkeypatch, system) == ["app", "harness"]


def test_service_de_sistema_so_implantacao_nao_publica_porta_de_harness(monkeypatch):
    system = SimpleNamespace(slug="erp", agent_profile="opencode", kind="deploy_only")
    assert _published_ports(monkeypatch, system) == ["app"]
