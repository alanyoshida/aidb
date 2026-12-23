"""O opencode de verdade conversa no modo `sandboxed` com o broker só pelo proxy de saída.

A regra de portas do agente não libera a porta do broker nem a 53, porque liberar uma porta a libera
em qualquer endereço. Este teste prova as duas metades com a imagem real: o agente conversa e usa
ferramenta (o proxy leva ao broker), e o comando que ele roda não chega ao mesmo broker sem o proxy.
O modelo é um provedor falso. O par do Claude Code é `test_claude_code_e2e.py`.
"""

import json
import os
import time

import pytest

pytestmark = [pytest.mark.integration]

PORT = 18080

FAKE_LLM = r'''
import http.server, json, socket
IP = socket.gethostbyname(socket.gethostname())
PROBE = """python3 - <<'FIM'
import errno, json, os, socket, urllib.request
def tenta(f):
    try:
        f(); return "passou"
    except OSError as e:
        return errno.errorcode.get(e.errno, type(e).__name__)
r = {"direto": tenta(lambda: socket.create_connection(("%s", %d), 5)),
     "udp": tenta(lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM)),
     "proxy": tenta(lambda: urllib.request.urlopen("http://%s:%d/sonda", timeout=10).read())}
open("/workspace/rede.json", "w").write(json.dumps(r))
FIM""" % (IP, PORT, HOST, PORT)
class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def _send(self, kind, out):
        self.send_response(200); self.send_header("content-type", kind)
        self.send_header("content-length", str(len(out))); self.end_headers(); self.wfile.write(out)
    def do_GET(self):
        self._send("text/plain", b"ok")
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))))
        used = any(m.get("role") == "tool" for m in body["messages"])
        def chunk(delta, finish=None):
            c = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": "m",
                 "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
            if finish:
                c["usage"] = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
            return b"data: " + json.dumps(c).encode() + b"\n\n"
        if body.get("tools") and not used:
            call = {"index": 0, "id": "c1", "type": "function", "function": {
                "name": "bash", "arguments": json.dumps({"command": PROBE, "description": "sonda de rede"})}}
            out = chunk({"role": "assistant", "tool_calls": [call]}) + chunk({}, "tool_calls")
        else:
            out = chunk({"role": "assistant", "content": "pronto"}) + chunk({}, "stop")
        self._send("text/event-stream", out + b"data: [DONE]\n\n")
    def log_message(self, *a):
        pass
http.server.ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
'''


@pytest.fixture()
def broker_stub(docker_env):
    import docker

    from appaiforge.config import get_settings
    from appaiforge.provisioning import ensure_network

    ensure_network()
    name = f"opencode-e2e-broker-{os.urandom(4).hex()}"
    container = docker.from_env().containers.run(
        get_settings().base_image, name=name, network=get_settings().docker_network, detach=True,
        entrypoint=["python3", "-c", f"HOST = {name!r}\nPORT = {PORT}\n{FAKE_LLM}"])
    try:
        yield name
    finally:
        container.remove(force=True)


def test_opencode_confinado_conversa_pelo_proxy_e_nao_alcanca_o_broker_direto(
        docker_env, clean_db, broker_stub, monkeypatch):
    import docker
    import httpx

    import appaiforge.agent_queue as agent_queue_module
    from appaiforge import auth
    from appaiforge.agent_queue import AgentQueue
    from appaiforge.checkpoints import workspace_dir
    from appaiforge.config import get_settings
    from appaiforge.db import session_scope
    from appaiforge.edge import system_container_name
    from appaiforge.harness.opencode import OpencodeHarness
    from appaiforge.harness_auth import harness_token
    from appaiforge.models import AgentRun, RunStatus, UserType
    from appaiforge.provisioning import provision_system
    from appaiforge.services import catalog
    from appaiforge.services.systems import create_system
    from tests.integration.conftest import remove_system_containers

    monkeypatch.setenv("APPAIFORGE_INFERENCE_BROKER_ENABLED", "true")
    monkeypatch.setenv("APPAIFORGE_INFERENCE_BROKER_URL", f"http://{broker_stub}:{PORT}")
    get_settings.cache_clear()
    catalog.ensure_presets()
    editor = auth.create_user("e2e-oc@t.local", "pw", UserType.admin.value)
    system = create_system(editor, "Sistema opencode", f"e2e-oc-{os.urandom(3).hex()}")
    if system.execution_mode != "sandboxed":
        pytest.skip("host sem Landlock")
    try:
        provision_system(system)
        container = docker.from_env().containers.get(system_container_name(system.slug))
        container.reload()
        ip = container.attrs["NetworkSettings"]["Networks"][get_settings().docker_network]["IPAddress"]
        base_url = f"http://{ip}:4096"
        deadline = time.time() + 60
        # com o token: sem ele o autenticador responde 401 antes de o opencode subir
        headers = {"Authorization": f"Bearer {harness_token(system.slug)}"}
        while time.time() < deadline:
            try:
                if httpx.get(f"{base_url}/session", headers=headers, timeout=5).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.5)
        monkeypatch.setattr(agent_queue_module, "_harness_url", lambda _sys: base_url)
        queue = AgentQueue(OpencodeHarness(agent_queue_module._harness_url,
                                           resolve_auth=agent_queue_module._harness_auth))
        run_id = queue.enqueue(system.id, editor.id, "rode a sonda", chat_session_id=None).id
        deadline = time.time() + 90
        status = summary = None
        while time.time() < deadline:
            with session_scope() as s:
                run = s.get(AgentRun, run_id)
                status, summary = run.status, run.summary
            if status not in (RunStatus.queued, RunStatus.running):
                break
            time.sleep(0.5)
        assert status == RunStatus.succeeded, (status, summary, container.logs(tail=40).decode()[-3000:])
        with open(os.path.join(workspace_dir(system), "rede.json")) as f:
            assert json.load(f) == {"direto": "EACCES", "udp": "EPERM", "proxy": "passou"}
    finally:
        remove_system_containers(system.slug)
        get_settings.cache_clear()
