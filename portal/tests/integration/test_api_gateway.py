"""Integração com Docker real do gateway de saída para segredos externos (changes
gateway-de-segredos-externos, task 5.5, e gateway-credencial-sob-demanda).

Sobe uma API de teste HTTPS (container da imagem base, CA gerada aqui) na rede do portal, cadastra e
ativa um segredo para um sistema real e prova, de dentro do container do sistema, que:
- a app chama `EXTERNAL_API_<ALIAS>` e o destino recebe a credencial (só o SHA-256 volta);
- um processo com o mesmo confinamento de rede do agente não conecta na porta do gateway;
- o valor do segredo não está no ambiente nem nos arquivos de configuração do container do sistema,
  nem nos logs, nos arquivos, no ambiente, nos argumentos e nos rótulos do gateway, nem no tráfego
  dele com o portal (configuração, credencial e registro das chamadas);
- trocar o valor e revogar valem em segundos, e nada é recriado;
- com o portal fora do ar, as chamadas seguem;
- a reconciliação troca um sidecar do modelo antigo sem tocar no sistema, e mantém o vigente.

O sidecar busca as credenciais nas rotas internas reais do portal, servidas pelo processo do teste.

Requer a imagem base (appaiforge/base:<versão do portal>) com `/opt/apigateway`.
"""

import datetime
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.integration

VALOR = "valor-ficticio-de-integracao-9f3a"
VALOR_NOVO = "valor-ficticio-trocado-5b1c"
PRAZO = 6  # segundos: a conferência de 5 s do gateway, com folga
# Uma conferência isolada que se atrase usa o que o gateway tinha; a seguinte, 5 s depois, tem de valer.
# O limite exato de 5 s é provado com relógio controlado em base-image/apigateway/test_state.py.
PRAZO_MAXIMO = PRAZO + 5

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


def _ambiente(container) -> dict[str, str]:
    return dict(item.split("=", 1) for item in container.attrs["Config"]["Env"])


def _escutar(app, trafego: list[bytes]):
    """Guarda tudo o que o portal recebe e envia, como veria quem lesse a rede."""

    async def escuta(scope, receive, send):
        if scope["type"] != "http":
            return await app(scope, receive, send)
        trafego.extend([scope["path"].encode(), scope["query_string"], *(b": ".join(h) for h in scope["headers"])])

        async def recebe():
            message = await receive()
            trafego.append(message.get("body", b""))
            return message

        async def envia(message):
            trafego.extend([message.get("body", b""), *(b": ".join(h) for h in message.get("headers", []))])
            await send(message)

        await app(scope, recebe, envia)

    return escuta


@pytest.fixture()
def ligado(system, api_echo, docker_env, serve_portal, monkeypatch):
    """Sistema no ar com duas APIs ativas (`eco` e `outra`) e o gateway atendendo."""
    from fastapi import FastAPI

    from appaiforge import auth
    from appaiforge.api_gateway_routes import router
    from appaiforge.config import get_settings
    from appaiforge.edge import system_container_name
    from appaiforge.models import UserType
    from appaiforge.provisioning import apigateway_sidecar_name, provision_system
    from appaiforge.services import external_secrets as es
    from appaiforge.services.systems import get_system

    ca_file = docker_env / "ca.pem"
    ca_file.write_text(api_echo["ca"])
    monkeypatch.setenv("APPAIFORGE_API_GATEWAY_ALLOW_PRIVATE_DESTINATIONS", "true")
    monkeypatch.setenv("APPAIFORGE_API_GATEWAY_EXTRA_CA_FILE", str(ca_file))
    get_settings.cache_clear()
    app = FastAPI()
    app.include_router(router)
    trafego: list[bytes] = []
    portal = serve_portal(_escutar(app, trafego))

    admin = auth.create_user("adm-it@gw.local", "pw", UserType.admin.value)
    url = f"https://{api_echo['name']}:8443/v1"
    ids = {}
    # só ativar e desativar passam por aqui; o sistema é criado uma vez, abaixo
    monkeypatch.setattr(es, "_refresh_systems", lambda ids: None)
    for alias in ("eco", "outra"):
        secret_id = es.create_secret(alias.capitalize(), url, "Authorization", VALOR, header_prefix="Bearer ",
                                     actor=admin)["id"]
        grant_id = es.grant_secret(secret_id, system.id, 30, alias, actor=admin)["grant_id"]
        es.activate(system, grant_id, actor=admin)
        ids[alias] = SimpleNamespace(secret=secret_id, grant=grant_id)
    provision_system(system)

    def containers():
        return (_client().containers.get(system_container_name(system.slug)),
                _client().containers.get(apigateway_sidecar_name(system.slug)))

    _wait_port(containers()[0], es.API_GATEWAY_PORT)
    yield SimpleNamespace(system=get_system(system.id), admin=admin, url=url, ids=ids, portal=portal,
                          trafego=trafego, containers=containers)
    _esperar_refresh()


def _esperar_refresh() -> None:
    """Espera a conferência do sidecar que revogar e editar disparam fora do request."""
    for thread in threading.enumerate():
        if thread.name.startswith("refresh-apigw-"):
            thread.join(60)
            assert not thread.is_alive()


def _chamar(container, alias: str = "eco", path: str = "/modelos") -> dict:
    """Chamada da app: cliente HTTP comum, respeitando HTTP_PROXY/NO_PROXY do container."""
    script = f"""
import json, os, urllib.error, urllib.request
try:
    with urllib.request.urlopen(os.environ["EXTERNAL_API_{alias.upper()}"] + "{path}", timeout=20) as r:
        print(json.dumps({{"status": r.status, "body": json.loads(r.read())}}))
except urllib.error.HTTPError as e:
    print(json.dumps({{"status": e.code, "body": e.read().decode()}}))
"""
    result = container.exec_run(["python3", "-c", script])
    assert result.exit_code == 0, result.output.decode()
    return json.loads(result.output.decode().strip().splitlines()[-1])


def _esperar(condicao, prazo: float, descricao: str) -> None:
    fim = time.monotonic() + prazo
    while not condicao():
        assert time.monotonic() < fim, f"{descricao}: não aconteceu em {prazo} s"
        time.sleep(1)


def _sha(valor: str) -> str:
    return hashlib.sha256(f"Bearer {valor}".encode()).hexdigest()


def _execucao(container) -> tuple[str, str]:
    """Muda se o container for recriado ou reiniciado."""
    return container.id, container.attrs["State"]["StartedAt"]


def _conferir_intocados(ligado, antes) -> None:
    _esperar_refresh()
    assert [_execucao(c) for c in ligado.containers()] == [_execucao(c) for c in antes]


def test_app_usa_o_segredo_pelo_gateway_e_o_agente_nao_alcanca(system, ligado):
    from appaiforge.models import ExecutionMode
    from appaiforge.services import external_secrets as es

    assert system.execution_mode == ExecutionMode.sandboxed, "o host precisa suportar Landlock para este teste"
    container, gateway = ligado.containers()

    out = _chamar(container, path="/modelos?x=1")
    assert out["status"] == 200
    assert out["body"]["auth_sha"] == _sha(VALOR)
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
    assert VALOR not in json.dumps(container.attrs)
    env_out = container.exec_run(["env"]).output.decode()
    assert VALOR not in env_out and "EXTERNAL_API_ECO=http://127.0.0.1:15600/eco" in env_out
    grep = container.exec_run(["sh", "-c", f"grep -rl '{VALOR}' /opencode-config /workspace /etc 2>/dev/null; true"])
    assert grep.output.decode().strip() == ""
    assert VALOR not in gateway.logs().decode()

    # nem no que se vê do sidecar (ambiente, argumentos, rótulos); a chave dele só está no ambiente dele
    assert VALOR not in json.dumps(gateway.attrs)
    chave = _ambiente(gateway)["APPAIFORGE_API_GATEWAY_KEY"]
    assert chave and chave not in json.dumps({**gateway.attrs, "Config": {**gateway.attrs["Config"], "Env": []}})
    assert chave not in json.dumps(container.attrs) and chave not in env_out
    assert chave not in gateway.logs().decode()
    pastas = "/opt /etc /tmp /var /run /root /home /workspace"
    busca = lambda texto: gateway.exec_run(  # noqa: E731
        ["sh", "-c", f"grep -rlF -- '{texto}' {pastas} 2>/dev/null; true"], user="root").output.decode().split()
    assert "/opt/apigateway/sidecar.py" in busca("APPAIFORGE_API_GATEWAY_KEY")  # a busca enxerga os arquivos
    assert busca(VALOR) == []

    # nem no tráfego entre o sidecar e o portal, que passa em HTTP pela rede da app; o registro da
    # chamada sai até 2 s depois dela, e só está inteiro no tráfego quando o portal o gravou
    _esperar(lambda: es.list_calls(system.id), 15, "registro da chamada")
    trafego = b"".join(ligado.trafego)
    for rota in (b"config", b"credential", b"calls"):
        assert b"/internal/api-gateway/v1/" + rota in trafego
    assert VALOR.encode() not in trafego and chave.encode() not in trafego


def test_sidecar_roda_com_as_versoes_do_dockerfile(ligado):
    """Os unitários rodam com as bibliotecas do portal; aqui vale o que a imagem traz."""
    dockerfile = (Path(__file__).parents[3] / "base-image" / "Dockerfile").read_text()
    container, gateway = ligado.containers()
    assert _chamar(container)["status"] == 200
    gateway.reload()
    assert gateway.status == "running" and gateway.attrs["RestartCount"] == 0
    for lib in ("httpx", "cryptography"):
        [esperada] = re.findall(rf"\b{lib}==([\w.]+)", dockerfile)
        out = gateway.exec_run(["python", "-c", f"import {lib}; print({lib}.__version__)"])
        assert out.output.decode().strip() == esperada


def test_reconciliacao_repetida_mantem_o_sidecar(ligado):
    from appaiforge.drivers.docker_driver import DockerProvisioningDriver

    antes = ligado.containers()
    assert antes[1].attrs["HostConfig"]["NetworkMode"] == f"container:{antes[0].id}"
    for _ in range(2):
        DockerProvisioningDriver().reconcile_one(ligado.system.id, ligado.system.slug)
        _conferir_intocados(ligado, antes)
    assert _chamar(antes[0])["status"] == 200


def test_trocar_o_valor_vale_em_segundos_sem_recriar(ligado):
    from appaiforge.services import external_secrets as es

    antes = ligado.containers()
    assert _chamar(antes[0])["body"]["auth_sha"] == _sha(VALOR)
    es.update_secret(ligado.ids["eco"].secret, name="Eco", base_url=ligado.url, header_name="Authorization",
                     header_prefix="Bearer ", value=VALOR_NOVO, actor=ligado.admin)

    def _com_o_valor_novo() -> bool:
        out = _chamar(antes[0])  # um 503 isolado (portal lento) não traz `auth_sha`
        return out["status"] == 200 and out["body"]["auth_sha"] == _sha(VALOR_NOVO)

    _esperar(_com_o_valor_novo, PRAZO_MAXIMO, "troca do valor")
    assert _chamar(antes[0])["body"]["auth_sha"] == _sha(VALOR_NOVO)  # e não volta ao anterior
    assert _chamar(antes[0], "outra")["body"]["auth_sha"] == _sha(VALOR)
    _conferir_intocados(ligado, antes)


def test_revogar_vale_em_segundos_sem_recriar(ligado):
    from appaiforge.services import external_secrets as es

    antes = ligado.containers()
    assert _chamar(antes[0])["status"] == 200
    es.revoke_grant(ligado.ids["eco"].grant, actor=ligado.admin)
    _esperar(lambda: _chamar(antes[0])["status"] == 404, PRAZO_MAXIMO, "revogação")
    assert _chamar(antes[0])["status"] == 404  # e continua recusada
    assert _chamar(antes[0], "outra")["status"] == 200  # a outra API do sistema segue
    _conferir_intocados(ligado, antes)


def test_portal_fora_do_ar_nao_derruba_as_chamadas(ligado):
    antes = ligado.containers()
    assert _chamar(antes[0])["status"] == 200
    ligado.portal.stop()
    time.sleep(PRAZO)
    out = _chamar(antes[0])
    assert out["status"] == 200 and out["body"]["auth_sha"] == _sha(VALOR)
    # a conferência foi tentada e falhou: um alias ainda sem credencial não tem o que usar
    assert _chamar(antes[0], "outra")["status"] == 503
    _conferir_intocados(ligado, antes)


def _trocar_pelo_modelo_antigo(ligado):
    """No lugar do gateway, um container como o da versão anterior: o valor no ambiente, sem os rótulos novos."""
    from appaiforge.config import get_settings

    container, gateway = ligado.containers()
    labels = {k: v for k, v in gateway.labels.items() if not k.startswith("appaiforge.apigw-")}
    gateway.remove(force=True)
    return _client().containers.run(
        get_settings().base_image, command=["sleep", "600"], name=gateway.name, detach=True, labels=labels,
        network_mode=f"container:{container.id}", environment={"ROUTES_JSON": json.dumps([{"value": VALOR}])},
    )


def test_sidecar_do_modelo_antigo_e_trocado(ligado):
    from appaiforge.drivers.docker_driver import DockerProvisioningDriver
    from appaiforge.services import external_secrets as es

    antigo = _trocar_pelo_modelo_antigo(ligado)
    app = ligado.containers()[0]
    DockerProvisioningDriver().reconcile_one(ligado.system.id, ligado.system.slug)
    depois, novo = ligado.containers()
    assert _execucao(depois) == _execucao(app)
    assert novo.id != antigo.id and novo.labels["appaiforge.apigw-key"].startswith("v1-")
    assert VALOR not in json.dumps(novo.attrs)
    _wait_port(depois, es.API_GATEWAY_PORT)
    assert _chamar(depois)["body"]["auth_sha"] == _sha(VALOR)


def test_revogar_sem_a_imagem_para_o_sidecar_antigo(ligado, monkeypatch):
    import docker

    from appaiforge.config import get_settings
    from appaiforge.services import external_secrets as es

    _trocar_pelo_modelo_antigo(ligado)
    app = ligado.containers()[0]
    # registro local inexistente: a imagem não está no host e baixá-la falha na hora
    monkeypatch.setenv("APPAIFORGE_BASE_IMAGE", "127.0.0.1:1/appaiforge/base:ausente")
    get_settings.cache_clear()
    es.revoke_grant(ligado.ids["eco"].grant, actor=ligado.admin)
    _esperar_refresh()
    with pytest.raises(docker.errors.NotFound):
        ligado.containers()
    app.reload()
    assert app.status == "running"
