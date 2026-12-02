"""Integração com Docker real do gateway de saída para segredos externos (change
gateway-de-segredos-externos, task 5.5).

Sobe uma API de teste HTTPS (container da imagem base, CA gerada aqui) na rede do portal, cadastra e
ativa um segredo para um sistema real e prova, de dentro do container do sistema, que:
- a app chama `EXTERNAL_API_<ALIAS>` e o destino recebe a credencial (só o SHA-256 volta);
- um processo com o mesmo confinamento de rede do agente não conecta na porta do gateway;
- o valor do segredo não está no ambiente nem nos arquivos de configuração do container do sistema,
  nem nos logs do gateway.

Requer a imagem base (appaiforge/base:<versão do portal>) com `/opt/apigateway`.
"""

import datetime
import hashlib
import json
import os
import time

import pytest

pytestmark = pytest.mark.integration

VALOR = "valor-ficticio-de-integracao-9f3a"

ECHO_SERVER = r"""
import hashlib, json, os, ssl, tempfile
from http.server import BaseHTTPRequestHandler, HTTPServer

def _tmp(content):
    f = tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False)
    f.write(content)
    f.close()
    return f.name

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        auth = self.headers.get("Authorization", "")
        body = json.dumps({"auth_sha": hashlib.sha256(auth.encode()).hexdigest(), "path": self.path}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass

server = HTTPServer(("0.0.0.0", 8443), Handler)
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.load_cert_chain(_tmp(os.environ["CERT_PEM"]), _tmp(os.environ["KEY_PEM"]))
server.socket = ctx.wrap_socket(server.socket, server_side=True)
server.serve_forever()
"""


def _client():
    import docker

    return docker.from_env()


def _certs(hostname: str) -> tuple[str, str, str]:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    now = datetime.datetime.now(datetime.timezone.utc)
    ca_key, key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "CA de teste de integração")])
    ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name).public_key(ca_key.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(minutes=1))
          .not_valid_after(now + datetime.timedelta(hours=2))
          .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
          .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True,
                                       content_commitment=False, key_encipherment=False, data_encipherment=False,
                                       key_agreement=False, encipher_only=False, decipher_only=False), critical=True)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
          .sign(ca_key, hashes.SHA256()))
    cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hostname)]))
            .issuer_name(ca_name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=1)).not_valid_after(now + datetime.timedelta(hours=2))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(hostname)]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(ca_key, hashes.SHA256()))
    pem = lambda c: c.public_bytes(serialization.Encoding.PEM).decode()
    key_pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
    return pem(ca), pem(cert), key_pem


@pytest.fixture()
def api_echo(docker_env):
    from appaiforge.config import get_settings
    from appaiforge.provisioning import ensure_network

    ensure_network()
    name = f"aidb-it-apiecho-{os.urandom(3).hex()}"
    ca, cert, key = _certs(name)
    container = _client().containers.run(
        get_settings().base_image, command=["python3", "-c", ECHO_SERVER], name=name, detach=True,
        network=get_settings().docker_network, environment={"CERT_PEM": cert, "KEY_PEM": key},
        labels={"appaiforge.test": "api-gateway"},
    )
    try:
        yield {"name": name, "ca": ca}
    finally:
        container.remove(force=True)


def _wait_port(container, port: int, deadline_s: float = 30) -> None:
    script = f"import socket; socket.create_connection(('127.0.0.1', {port}), timeout=1).close()"
    deadline = time.time() + deadline_s
    while time.time() < deadline:
        if container.exec_run(["python3", "-c", script]).exit_code == 0:
            return
        time.sleep(0.5)
    raise AssertionError(f"porta {port} não respondeu a tempo")


def test_app_usa_o_segredo_pelo_gateway_e_o_agente_nao_alcanca(system, api_echo, docker_env, monkeypatch):
    from appaiforge import auth
    from appaiforge.config import get_settings
    from appaiforge.edge import system_container_name
    from appaiforge.models import ExecutionMode, UserType
    from appaiforge.provisioning import apigateway_sidecar_name, provision_system
    from appaiforge.services import external_secrets as es

    assert system.execution_mode == ExecutionMode.sandboxed, "o host precisa suportar Landlock para este teste"

    ca_file = docker_env / "ca.pem"
    ca_file.write_text(api_echo["ca"])
    monkeypatch.setenv("APPAIFORGE_API_GATEWAY_ALLOW_PRIVATE_DESTINATIONS", "true")
    monkeypatch.setenv("APPAIFORGE_API_GATEWAY_EXTRA_CA_FILE", str(ca_file))
    get_settings.cache_clear()
    monkeypatch.setattr(es, "_refresh_systems", lambda ids: None)

    admin = auth.create_user("adm-it@gw.local", "pw", UserType.admin.value)
    secret_id = es.create_secret("Eco", f"https://{api_echo['name']}:8443/v1", "Authorization", VALOR,
                                 header_prefix="Bearer ", actor=admin)["id"]
    grant_id = es.grant_secret(secret_id, system.id, 30, actor=admin)["grant_id"]
    es.activate(system, grant_id, "eco", actor=admin)
    provision_system(system)

    container = _client().containers.get(system_container_name(system.slug))
    gateway = _client().containers.get(apigateway_sidecar_name(system.slug))
    _wait_port(container, es.API_GATEWAY_PORT)

    # app: cliente HTTP comum, respeitando HTTP_PROXY/NO_PROXY do container
    app_script = """
import json, os, urllib.request
with urllib.request.urlopen(os.environ["EXTERNAL_API_ECO"] + "/modelos?x=1", timeout=20) as r:
    print(json.dumps({"status": r.status, "body": json.loads(r.read())}))
"""
    result = container.exec_run(["python3", "-c", app_script])
    assert result.exit_code == 0, result.output.decode()
    out = json.loads(result.output.decode().strip().splitlines()[-1])
    assert out["status"] == 200
    assert out["body"]["auth_sha"] == hashlib.sha256(f"Bearer {VALOR}".encode()).hexdigest()
    assert out["body"]["path"] == "/v1/modelos?x=1"

    # agente: mesmo confinamento de rede do perfil gerado; a porta do gateway não está liberada
    profile = json.loads(container.exec_run(["cat", "/opencode-config/agent-profile.json"]).output.decode())
    assert es.API_GATEWAY_PORT not in profile["connect_tcp_ports"]
    agent_script = f"""
import json, socket, sys
sys.path.insert(0, "/opt/afsupervisor")
from afsupervisor import sandbox
sandbox.apply_landlock_net(connect_tcp_ports={profile["connect_tcp_ports"]!r}, bind_tcp_ports={profile["bind_tcp_ports"]!r})
try:
    socket.create_connection(("127.0.0.1", {es.API_GATEWAY_PORT}), timeout=5).close()
    print(json.dumps("PASSOU (inesperado)"))
except PermissionError as exc:
    print(json.dumps(f"negado: {{exc}}"))
"""
    result = container.exec_run(["python3", "-c", agent_script])
    assert result.exit_code == 0, result.output.decode()
    assert json.loads(result.output.decode().strip().splitlines()[-1]).startswith("negado:")

    # o valor não está no container do sistema nem nos logs do gateway
    container.reload()
    assert VALOR not in json.dumps(container.attrs["Config"]["Env"])
    env_out = container.exec_run(["env"]).output.decode()
    assert VALOR not in env_out and "EXTERNAL_API_ECO=http://127.0.0.1:15600/eco" in env_out
    grep = container.exec_run(["sh", "-c", f"grep -rl '{VALOR}' /opencode-config /workspace /etc 2>/dev/null; true"])
    assert grep.output.decode().strip() == ""
    assert VALOR not in gateway.logs().decode()
