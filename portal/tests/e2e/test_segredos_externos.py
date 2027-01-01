"""E2E: segredo externo do cadastro à chamada da app (change gateway-de-segredos-externos, task 8.1).

Admin cadastra e autoriza, o dono ativa pela tela do sistema, a app (simulada por `docker exec` no
container do sistema) chama uma API de teste HTTPS pelo gateway, a chamada aparece na Auditoria, o
admin revoga e, em segundos, as chamadas são recusadas, sem recriar o container da app. A API de teste roda na rede do stack E2E com uma CA
gerada aqui e copiada para o portal (APPAIFORGE_API_GATEWAY_EXTRA_CA_FILE no compose E2E)."""

import datetime
import hashlib
import json
import os
import re
import subprocess
import time
import uuid

import pytest
from catalog_flow import archive_app, flip, ready

from appaiforge import __version__

pytestmark = pytest.mark.e2e

ADMIN_EMAIL = "admin@appaiforge.local"
ADMIN_PASSWORD = "admin123"
PORTAL_CONTAINER = os.environ.get("APPAIFORGE_E2E_PORTAL_CONTAINER", "appaiforge-e2e-portal-1")
NETWORK = "appaiforge-e2e-net"
BASE_IMAGE = os.environ.get("APPAIFORGE_E2E_BASE_IMAGE", f"appaiforge/base:{__version__}")
VALOR = "valor-ficticio-e2e-7c1d"

ECHO_SERVER = r"""
import hashlib, json, os, ssl, tempfile
from http.server import BaseHTTPRequestHandler, HTTPServer
def _tmp(content):
    f = tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False); f.write(content); f.close(); return f.name
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        auth = self.headers.get("Authorization", "")
        body = json.dumps({"auth_sha": hashlib.sha256(auth.encode()).hexdigest(), "path": self.path}).encode()
        self.send_response(200); self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a):
        pass
server = HTTPServer(("0.0.0.0", 8443), Handler)
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.load_cert_chain(_tmp(os.environ["CERT_PEM"]), _tmp(os.environ["KEY_PEM"]))
server.socket = ctx.wrap_socket(server.socket, server_side=True)
server.serve_forever()
"""


def _certs(hostname: str):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    now = datetime.datetime.now(datetime.timezone.utc)
    ca_key, key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "CA de teste E2E")])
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


def _docker(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=120, check=check)


@pytest.fixture()
def api_echo(tmp_path):
    name = f"aidb-e2e-apiecho-{uuid.uuid4().hex[:6]}"
    ca, cert, key = _certs(name)
    _docker("run", "-d", "--name", name, "--network", NETWORK, "--label", "appaiforge.test=api-gateway",
            "-e", f"CERT_PEM={cert}", "-e", f"KEY_PEM={key}", BASE_IMAGE, "python3", "-c", ECHO_SERVER)
    ca_file = tmp_path / "ca.pem"
    ca_file.write_text(ca)
    _docker("cp", str(ca_file), f"{PORTAL_CONTAINER}:/tmp/e2e-apigw-ca.pem")
    try:
        yield name
    finally:
        _docker("rm", "-f", name, check=False)


def _login(page) -> None:
    page.goto("/login")
    ready(page)
    page.locator('[data-testid=login-email]').fill(ADMIN_EMAIL)
    page.locator('[data-testid=login-password]').fill(ADMIN_PASSWORD)
    page.get_by_role("button", name="Entrar").click()
    page.locator('[data-testid=user-menu]').wait_for(timeout=30_000)


def _app_call(slug: str, alias_env: str) -> dict:
    script = f"""
import json, os, urllib.request, urllib.error
try:
    with urllib.request.urlopen(os.environ["{alias_env}"] + "/modelos", timeout=20) as r:
        print(json.dumps({{"status": r.status, "body": json.loads(r.read())}}))
except urllib.error.HTTPError as e:
    print(json.dumps({{"status": e.code, "body": e.read().decode()}}))
except Exception as e:
    print(json.dumps({{"status": None, "body": type(e).__name__}}))
"""
    out = _docker("exec", f"appaiforge-sys-{slug}", "python3", "-c", script).stdout.strip().splitlines()[-1]
    return json.loads(out)


def _app_container(slug: str) -> str:
    """Id e início: mudam se o container do sistema for recriado ou reiniciado."""
    return _docker("inspect", "--format", "{{.Id}} {{.State.StartedAt}}", f"appaiforge-sys-{slug}").stdout.strip()


def _gateway_exists(slug: str) -> bool:
    name = f"appaiforge-sys-{slug}-apigw"
    return name in _docker("ps", "-a", "--filter", f"name={name}", "--format", "{{.Names}}").stdout.split()


def _wait_app_call_ok(slug: str, alias_env: str, timeout_s: int = 90) -> dict:
    deadline = time.time() + timeout_s
    last = None
    while time.time() < deadline:
        env = _docker("exec", f"appaiforge-sys-{slug}", "env", check=False).stdout
        if alias_env in env:
            last = _app_call(slug, alias_env)
            if last["status"] == 200:
                return last
        time.sleep(2)
    raise AssertionError(f"a app não alcançou a API pelo gateway a tempo: {last}")


def test_segredo_do_cadastro_a_chamada_da_app_e_revogacao(page, api_echo):
    slug = f"segredo-{uuid.uuid4().hex[:6]}"
    secret_name = f"Eco {slug}"
    _login(page)
    page.goto("/systems/new")
    page.locator('[data-testid=system-name]').wait_for(timeout=30_000)
    ready(page)
    page.locator('[data-testid=system-name]').fill(f"Segredo {slug}")
    page.locator('[data-testid=system-slug]').fill(slug)
    page.locator('[data-testid=create-system]').click()
    page.wait_for_url(re.compile(r"/systems/[0-9a-f]{32}"), timeout=30_000)
    system_url = page.url.split("?")[0]
    try:
        # admin cadastra e autoriza
        page.goto("/admin?tab=secrets")
        page.locator('[data-testid=secret-new]').click()
        page.locator('[data-testid=secret-name]').fill(secret_name)
        page.locator('[data-testid=secret-base-url]').fill(f"https://{api_echo}:8443/v1")
        page.locator('[data-testid=secret-value]').fill(VALOR)
        page.locator('[data-testid=secret-save]').click()
        card = page.locator(f'[data-testid="secret-card:{secret_name}"]')
        card.wait_for(timeout=15_000)
        assert VALOR not in page.content()
        card.locator('[data-testid=secret-grant]').click()
        page.locator('[data-testid=secret-grant-system]').click()
        page.locator(".q-menu .q-item", has_text=f"({slug})").click()
        alias = page.locator('[data-testid=secret-grant-alias]')
        page.wait_for_function("e => e.value !== ''", arg=alias.element_handle(), timeout=10_000)
        alias.fill("eco")
        page.get_by_text("Na app: EXTERNAL_API_ECO").wait_for(timeout=10_000)
        page.locator('[data-testid=secret-grant-confirm]').click()
        card.locator(f'[data-testid="secret-grant:{slug}"]').wait_for(timeout=15_000)

        # dono (aqui o admin) liga pelo painel da app
        page.goto(system_url)
        page.locator(f'[data-testid="external-api-card:{secret_name}"]').wait_for(timeout=30_000)
        flip(page, f"external-api-card:{secret_name}", True)

        # a app chama pelo gateway e o destino recebe a credencial
        result = _wait_app_call_ok(slug, "EXTERNAL_API_ECO")
        assert result["body"]["auth_sha"] == hashlib.sha256(f"Bearer {VALOR}".encode()).hexdigest()
        assert result["body"]["path"] == "/v1/modelos"
        assert VALOR not in _docker("exec", f"appaiforge-sys-{slug}", "env").stdout

        # a chamada aparece no log da Auditoria
        page.goto(f"{system_url}?tab=audit")
        page.locator('[data-testid="external-call:ok"]').first.wait_for(timeout=20_000)

        # admin revoga a última API ativa: em segundos a chamada é recusada e o container do gateway sai,
        # sem recriar o da app, e o dono vê o aviso
        app_antes = _app_container(slug)
        assert _gateway_exists(slug)
        page.goto("/admin?tab=secrets")
        page.locator(f'[data-testid="secret-card:{secret_name}"]').locator('[data-testid=secret-revoke]').click()
        page.locator('[data-testid=confirm-action]').click()
        deadline = time.time() + 15
        while time.time() < deadline:
            if _app_call(slug, "EXTERNAL_API_ECO")["status"] != 200:
                break
            time.sleep(2)
        else:
            raise AssertionError("a chamada continuou sendo atendida depois da revogação")
        deadline = time.time() + 30
        while _gateway_exists(slug):
            assert time.time() < deadline, "o gateway continuou no ar sem nenhuma API ativa"
            time.sleep(1)
        assert _app_container(slug) == app_antes
        page.goto(system_url)
        page.locator('[data-testid=external-api-notice]').wait_for(timeout=15_000)
    finally:
        page.goto("/admin?tab=secrets")
        target = page.locator(f'[data-testid="secret-card:{secret_name}"]')
        if target.count():
            target.locator('[data-testid=secret-delete]').click()
            page.locator('[data-testid=confirm-action]').click()
        archive_app(page, system_url.split("/systems/")[1])
