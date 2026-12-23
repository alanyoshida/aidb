"""Unitários do gateway de saída (change gateway-de-segredos-externos, tasks 4.1-4.6) — sem Docker.

Um servidor HTTPS de teste em loopback, com uma CA gerada aqui mesmo, faz o papel da API externa.
Ele nunca devolve o valor da credencial (só o SHA-256 dela), exceto nas rotas que testam vazamento.
"""

import asyncio
import datetime
import hashlib
import ipaddress
import json
import ssl
import tempfile
import time

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from gateway import Gateway, GatewayError, PortalRecorder, Route, TokenBucket, build_target, check_destination, serve
from sidecar import routes_from_env

SECRET = "sk-valor-de-teste-que-nunca-pode-vazar"
HEADER_VALUE = "Bearer " + SECRET


# ---------- certificados de teste ----------

def _make_certs():
    now = datetime.datetime.now(datetime.timezone.utc)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "CA de teste do gateway")])
    ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name).public_key(ca_key.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(minutes=1))
          .not_valid_after(now + datetime.timedelta(days=1))
          .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
          .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True,
                                       content_commitment=False, key_encipherment=False, data_encipherment=False,
                                       key_agreement=False, encipher_only=False, decipher_only=False), critical=True)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
          .sign(ca_key, hashes.SHA256()))
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")]))
            .issuer_name(ca_name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=1)).not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost"),
                                                        x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
                           critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(ca_key, hashes.SHA256()))
    pem = lambda c: c.public_bytes(serialization.Encoding.PEM).decode()
    key_pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
    return pem(ca), pem(cert), key_pem


CA_PEM, CERT_PEM, KEY_PEM = _make_certs()


def _server_ssl() -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    with tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False) as cert, \
            tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False) as key:
        cert.write(CERT_PEM)
        key.write(KEY_PEM)
    ctx.load_cert_chain(cert.name, key.name)
    return ctx


def _client_ssl(trust_test_ca: bool = True) -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if trust_test_ca:
        ctx.load_verify_locations(cadata=CA_PEM)
    return ctx


# ---------- API externa de teste ----------

class Upstream:
    def __init__(self):
        self.requests: list[dict] = []
        self.stream_aborted = asyncio.Event()

    async def handle(self, reader, writer):
        try:
            head = await reader.readuntil(b"\r\n\r\n")
        except Exception:  # noqa: BLE001
            writer.close()
            return
        lines = head.decode("latin-1").split("\r\n")
        method, target, _ = lines[0].split(" ")
        headers = {}
        for line in lines[1:]:
            if line:
                n, _, v = line.partition(":")
                headers[n.strip().lower()] = v.strip()
        body = b""
        if "content-length" in headers:
            body = await reader.readexactly(int(headers["content-length"]))
        elif "chunked" in headers.get("transfer-encoding", ""):
            while True:
                size = int((await reader.readuntil(b"\r\n")).strip(), 16)
                if size == 0:
                    await reader.readuntil(b"\r\n")
                    break
                body += await reader.readexactly(size)
                await reader.readexactly(2)
        path, _, query = target.partition("?")
        auth = headers.get("authorization", "")
        self.requests.append({"method": method, "path": path, "query": query, "host": headers.get("host"),
                              "auth_sha": hashlib.sha256(auth.encode()).hexdigest(), "body": body,
                              "accept_encoding": headers.get("accept-encoding"),
                              "x_extra": headers.get("x-extra")})
        try:
            await self.respond(path, body, auth, writer)
        except (ConnectionError, OSError):
            self.stream_aborted.set()
        finally:
            writer.close()

    async def respond(self, path, body, auth, writer):
        def send(status, payload: bytes, extra=""):
            writer.write(f"HTTP/1.1 {status}\r\ncontent-type: application/json\r\ncontent-length: {len(payload)}\r\n"
                         f"{extra}connection: close\r\n\r\n".encode() + payload)

        if path == "/v1/eco":
            send("200 OK", json.dumps({"ok": True, "body": body.decode()}).encode())
        elif path == "/v1/redirect":
            send("302 Found", b"{}", "location: https://outro-host.exemplo.com/roubo\r\n")
        elif path == "/v1/eco-segredo-no-corpo":
            send("200 OK", json.dumps({"recebi": auth}).encode())
        elif path == "/v1/eco-segredo-no-cabecalho":
            send("200 OK", b"{}", f"x-echo: {auth}\r\n")
        elif path == "/v1/erro":
            send("500 Internal Server Error", b'{"erro":"do destino"}')
        elif path == "/v1/lento":
            await asyncio.sleep(5)
        elif path == "/v1/stream":
            writer.write(b"HTTP/1.1 200 OK\r\ncontent-type: text/event-stream\r\ntransfer-encoding: chunked\r\n\r\n")
            for i in range(3):
                piece = f"data: {i}\n\n".encode()
                writer.write(b"%x\r\n%s\r\n" % (len(piece), piece))
                await writer.drain()
                await asyncio.sleep(0.4)
            writer.write(b"0\r\n\r\n")
        elif path == "/v1/stream-longo":
            writer.write(b"HTTP/1.1 200 OK\r\ncontent-type: text/event-stream\r\ntransfer-encoding: chunked\r\n\r\n")
            for i in range(100):
                piece = f"data: {i}\n\n".encode()
                writer.write(b"%x\r\n%s\r\n" % (len(piece), piece))
                await writer.drain()
                await asyncio.sleep(0.05)
            writer.write(b"0\r\n\r\n")
        else:
            send("404 Not Found", b"{}")
        await writer.drain()


async def _allow_all(host, port, allow_private):
    return None


class Harness:
    """API de teste (HTTPS) + gateway (HTTP em loopback) + cliente da app."""

    def __init__(self, **gateway_kwargs):
        self.gateway_kwargs = gateway_kwargs
        self.entries: list[dict] = []
        self.logs: list[str] = []

    async def __aenter__(self):
        self.upstream = Upstream()
        self.up_server = await asyncio.start_server(self.upstream.handle, "127.0.0.1", 0, ssl=_server_ssl())
        up_port = self.up_server.sockets[0].getsockname()[1]
        route_kwargs = self.gateway_kwargs.pop("route", {})
        route = Route(alias="openai", secret_name="OpenAI", base_url=f"https://127.0.0.1:{up_port}/v1",
                      header_name="Authorization", header_value=HEADER_VALUE,
                      max_rpm=route_kwargs.get("max_rpm", 600))
        if route_kwargs.get("base_url"):
            route = Route(alias="openai", secret_name="OpenAI", base_url=route_kwargs["base_url"],
                          header_name="Authorization", header_value=HEADER_VALUE, max_rpm=600)
        kwargs = {"ssl_context": _client_ssl(), "destination_check": _allow_all,
                  "recorder": self.entries.append, "log": lambda *a: self.logs.append(" ".join(map(str, a)))}
        kwargs.update(self.gateway_kwargs)
        self.gateway = Gateway([route], **kwargs)
        self.gw_server = await serve("127.0.0.1", 0, self.gateway)
        self.base = f"http://127.0.0.1:{self.gw_server.sockets[0].getsockname()[1]}"
        self.client = httpx.AsyncClient(base_url=self.base, timeout=10, trust_env=False)
        return self

    async def __aexit__(self, *exc):
        await self.client.aclose()
        await self.gateway.aclose()
        self.gw_server.close()
        self.up_server.close()

    async def wait_entries(self, n: int = 1) -> None:
        """O registro sai no fim da conexão, depois que a app já recebeu a resposta."""
        for _ in range(200):
            if len(self.entries) >= n:
                return
            await asyncio.sleep(0.01)

    async def raw(self, data: bytes) -> bytes:
        host, port = self.base.removeprefix("http://").split(":")
        reader, writer = await asyncio.open_connection(host, int(port))
        writer.write(data)
        await writer.drain()
        out = await reader.read()
        writer.close()
        return out


def run(coro):
    return asyncio.run(coro)


def _no_secret_anywhere(h: Harness, *extra: str) -> None:
    blob = json.dumps(h.entries) + "\n".join(h.logs) + "".join(extra)
    assert SECRET not in blob


# ---------- 4.1: injeção, destino preso, redirecionamento, TLS ----------

def test_chamada_autenticada_com_credencial_da_app_descartada():
    async def scenario():
        async with Harness() as h:
            r = await h.client.post("/openai/eco?modelo=x", json={"oi": 1},
                                    headers={"Authorization": "Bearer chave-da-app", "X-Extra": "1",
                                             "Accept-Encoding": "gzip"})
            assert r.status_code == 200 and r.json()["ok"] is True
            req = h.upstream.requests[0]
            assert (req["method"], req["path"], req["query"]) == ("POST", "/v1/eco", "modelo=x")
            assert req["auth_sha"] == hashlib.sha256(HEADER_VALUE.encode()).hexdigest()
            assert req["host"].startswith("127.0.0.1:")
            assert req["x_extra"] == "1" and req["accept_encoding"] == "identity"
            assert json.loads(req["body"]) == {"oi": 1}
            await h.wait_entries()
            entry = h.entries[0]
            assert entry["outcome"] == "ok" and entry["status"] == 200 and entry["method"] == "POST"
            assert entry["path"] == "/v1/eco" and entry["alias"] == "openai"
            assert entry["request_bytes"] > 0 and entry["response_bytes"] > 0
            _no_secret_anywhere(h, r.text)
    run(scenario())


def test_alias_desconhecido_nao_contata_destino():
    async def scenario():
        async with Harness() as h:
            r = await h.client.get("/outra/coisa")
            assert r.status_code == 404 and "não disponível" in r.json()["erro"]
            await h.wait_entries()
            assert h.upstream.requests == [] and h.entries[0]["outcome"] == "unavailable"
    run(scenario())


@pytest.mark.parametrize("path", ["/openai/../x", "/openai/%2e%2e/x", "/openai/a/%2F..%2Fx", "/openai/a\\b"])
def test_caminho_que_tenta_sair_do_destino_e_recusado(path):
    async def scenario():
        async with Harness() as h:
            out = await h.raw(f"GET {path} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
            assert out.startswith(b"HTTP/1.1 400") and h.upstream.requests == []
    run(scenario())


def test_forma_absoluta_e_host_forjado_nao_mudam_o_destino():
    async def scenario():
        async with Harness() as h:
            out = await h.raw(b"GET http://evil.exemplo.com/openai/eco HTTP/1.1\r\nHost: evil\r\n\r\n")
            assert out.startswith(b"HTTP/1.1 400") and h.upstream.requests == []
            r = await h.client.get("/openai/eco", headers={"Host": "evil.exemplo.com"})
            assert r.status_code == 200 and h.upstream.requests[0]["host"].startswith("127.0.0.1:")
    run(scenario())


def test_build_target_confere_host_porta_e_prefixo():
    route = Route(alias="a", secret_name="", base_url="https://api.exemplo.com/v1", header_name="Authorization",
                  header_value="x", max_rpm=1)
    assert build_target(route, "/chat", "q=1") == "https://api.exemplo.com/v1/chat?q=1"
    assert build_target(route, "", "") == "https://api.exemplo.com/v1"
    for bad in ("/@evil.com", "/../x", "/a#b"):
        with pytest.raises(GatewayError):
            if bad == "/@evil.com":
                # @ dentro do caminho não muda o host: continua api.exemplo.com
                assert build_target(route, bad, "").startswith("https://api.exemplo.com/v1/@evil.com")
                raise GatewayError(400, "", "bad_request")
            build_target(route, bad, "")


def test_redirecionamento_e_devolvido_sem_ser_seguido():
    async def scenario():
        async with Harness() as h:
            r = await h.client.get("/openai/redirect")
            assert r.status_code == 302 and r.headers["location"] == "https://outro-host.exemplo.com/roubo"
            assert len(h.upstream.requests) == 1
    run(scenario())


def test_certificado_nao_confiado_recusa_sem_enviar_o_segredo():
    async def scenario():
        async with Harness(ssl_context=_client_ssl(trust_test_ca=False)) as h:
            r = await h.client.get("/openai/eco")
            assert r.status_code == 502 and h.upstream.requests == []
            await h.wait_entries()
            assert h.entries[0]["outcome"] == "upstream_failure"
            _no_secret_anywhere(h, r.text)
    run(scenario())


def test_erro_do_destino_e_repassado_e_registrado():
    async def scenario():
        async with Harness() as h:
            r = await h.client.get("/openai/erro")
            assert r.status_code == 500 and r.json() == {"erro": "do destino"}
            await h.wait_entries()
            assert h.entries[0]["outcome"] == "upstream_error"
    run(scenario())


# ---------- 4.2: IP resolvido ----------

@pytest.mark.parametrize("host,allow_private", [
    ("127.0.0.1", False), ("127.0.0.1", True), ("169.254.169.254", True), ("10.0.0.5", False), ("::1", True),
])
def test_ip_proibido_e_recusado(host, allow_private):
    with pytest.raises(GatewayError) as exc:
        run(check_destination(host, 443, allow_private))
    assert exc.value.outcome == "blocked_destination"


def test_ip_privado_liberado_so_com_allow_private():
    run(check_destination("10.0.0.5", 443, True))


def test_nome_que_resolve_para_dentro_e_recusado_pelo_gateway():
    async def scenario():
        # usa a checagem real: 127.0.0.1 é loopback, que nunca é permitido
        async with Harness(destination_check=check_destination) as h:
            r = await h.client.get("/openai/eco")
            assert r.status_code == 502 and h.upstream.requests == []
            await h.wait_entries()
            assert h.entries[0]["outcome"] == "blocked_destination"
    run(scenario())


# ---------- 4.3: limite ----------

def test_balde_de_fichas_com_relogio_controlado():
    now = [0.0]
    bucket = TokenBucket(2, clock=lambda: now[0])
    assert bucket.take() is None and bucket.take() is None
    wait = bucket.take()
    assert wait == pytest.approx(30.0)
    now[0] = 30.0
    assert bucket.take() is None


def test_limite_atingido_responde_429_sem_contatar_o_destino():
    async def scenario():
        async with Harness(route={"max_rpm": 1}) as h:
            assert (await h.client.get("/openai/eco")).status_code == 200
            r = await h.client.get("/openai/eco")
            assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
            await h.wait_entries(2)
            assert len(h.upstream.requests) == 1 and h.entries[1]["outcome"] == "rate_limited"
    run(scenario())


# ---------- 4.4: streaming, cancelamento, tempos e tamanho ----------

def test_resposta_em_fluxo_chega_aos_poucos():
    async def scenario():
        async with Harness() as h:
            started = time.monotonic()
            arrivals = []
            async with h.client.stream("GET", "/openai/stream") as r:
                async for chunk in r.aiter_raw():
                    if chunk:
                        arrivals.append(time.monotonic() - started)
            assert arrivals[0] < 0.3  # o primeiro trecho chega antes do fim (que leva ~1,2 s)
            assert arrivals[-1] > 0.7
    run(scenario())


def test_app_que_desconecta_encerra_a_chamada_ao_destino():
    async def scenario():
        async with Harness() as h:
            async with h.client.stream("GET", "/openai/stream-longo") as r:
                async for _ in r.aiter_raw():
                    break
            await asyncio.wait_for(h.upstream.stream_aborted.wait(), timeout=5)
    run(scenario())


def test_destino_que_nao_responde_estoura_o_tempo():
    async def scenario():
        async with Harness(idle_timeout=0.5) as h:
            r = await h.client.get("/openai/lento")
            assert r.status_code == 504
            await h.wait_entries()
            assert h.entries[0]["outcome"] == "upstream_failure"
    run(scenario())


def test_destino_fora_do_ar():
    async def scenario():
        async with Harness(route={"base_url": "https://127.0.0.1:1/v1"}) as h:
            r = await h.client.get("/openai/eco")
            assert r.status_code == 502 and "erro" in r.json()
            _no_secret_anywhere(h, r.text)
    run(scenario())


def test_corpo_acima_do_limite_e_recusado():
    async def scenario():
        async with Harness(max_body=10) as h:
            r = await h.client.post("/openai/eco", content=b"x" * 100)
            assert r.status_code == 413 and h.upstream.requests == []
    run(scenario())


def test_corpo_em_chunks_chega_inteiro():
    async def scenario():
        async def gen():
            for part in (b"ab", b"cd", b"ef"):
                yield part

        async with Harness() as h:
            r = await h.client.post("/openai/eco", content=gen())
            assert r.status_code == 200 and h.upstream.requests[0]["body"] == b"abcdef"
    run(scenario())


def test_requisicao_ambigua_e_recusada():
    async def scenario():
        async with Harness() as h:
            out = await h.raw(b"POST /openai/eco HTTP/1.1\r\nHost: x\r\nContent-Length: 3\r\n"
                              b"Transfer-Encoding: chunked\r\n\r\n0\r\n\r\n")
            assert out.startswith(b"HTTP/1.1 400") and h.upstream.requests == []
    run(scenario())


def test_internet_desligada_recusa_tudo():
    async def scenario():
        async with Harness(internet_enabled=False) as h:
            r = await h.client.get("/openai/eco")
            assert r.status_code == 503 and h.upstream.requests == []
            await h.wait_entries()
            assert h.entries[0]["outcome"] == "internet_off"
    run(scenario())


# ---------- 4.5: o valor nunca vaza ----------

def test_destino_que_ecoa_o_segredo_no_corpo_tem_a_resposta_interrompida():
    async def scenario():
        async with Harness() as h:
            try:
                r = await h.client.get("/openai/eco-segredo-no-corpo")
                text = r.text
            except httpx.HTTPError:
                text = ""
            assert SECRET not in text
            await h.wait_entries()
            assert h.entries[0]["outcome"] == "leak_blocked"
            _no_secret_anywhere(h)
    run(scenario())


def test_destino_que_ecoa_o_segredo_num_cabecalho_tem_o_cabecalho_descartado():
    async def scenario():
        async with Harness() as h:
            r = await h.client.get("/openai/eco-segredo-no-cabecalho")
            assert r.status_code == 200 and "x-echo" not in r.headers
            assert SECRET not in str(r.headers)
    run(scenario())


def test_registro_em_lote_nao_derruba_a_chamada_com_o_portal_fora():
    async def scenario():
        recorder = PortalRecorder("http://127.0.0.1:1", "token", "sys-1", interval=0.05)
        for i in range(3):
            recorder.record({"alias": "a", "method": "GET", "path": f"/{i}", "outcome": "ok"})
        async with httpx.AsyncClient(trust_env=False, timeout=1) as client:
            await recorder.flush(client)  # portal fora: não levanta
        assert recorder.pending == []

    run(scenario())


def test_registro_envia_o_lote_com_o_token():
    async def scenario():
        received = []

        async def portal(reader, writer):
            head = await reader.readuntil(b"\r\n\r\n")
            length = int(next(l for l in head.decode().split("\r\n") if l.lower().startswith("content-length"))
                         .split(":")[1])
            received.append((head.decode(), json.loads(await reader.readexactly(length))))
            writer.write(b"HTTP/1.1 200 OK\r\ncontent-length: 2\r\nconnection: close\r\n\r\n{}")
            await writer.drain()
            writer.close()

        server = await asyncio.start_server(portal, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        recorder = PortalRecorder(f"http://127.0.0.1:{port}", "token-xyz", "sys-1")
        recorder.record({"alias": "a", "method": "GET", "path": "/x", "outcome": "ok"})
        async with httpx.AsyncClient(trust_env=False, timeout=2) as client:
            await recorder.flush(client)
        server.close()
        head, body = received[0]
        assert "POST /internal/api-gateway/calls" in head and "x-aidb-apigw-token: token-xyz" in head.lower()
        assert body == {"system_id": "sys-1", "calls": [{"alias": "a", "method": "GET", "path": "/x", "outcome": "ok"}]}

    run(scenario())


# ---------- 4.6: entrada do sidecar ----------

def test_rotas_lidas_do_ambiente(monkeypatch):
    monkeypatch.setenv("GATEWAY_ROUTES", json.dumps([{
        "alias": "OpenAI", "secret_name": "OpenAI", "base_url": "https://api.openai.com/v1",
        "header_name": "Authorization", "header_value": HEADER_VALUE, "max_rpm": 5,
    }]))
    [route] = routes_from_env()
    assert (route.alias, route.host, route.port, route.prefix, route.max_rpm) == ("openai", "api.openai.com", 443, "/v1", 5)
    assert SECRET not in repr(route.netloc)


# ---------- conexão no IP conferido (pentest A-15) ----------

async def _pin_loopback(host, port, allow_private):
    return "127.0.0.1"


def test_conecta_no_ip_conferido_e_valida_o_certificado_pelo_nome():
    async def scenario():
        async with Harness(destination_check=_pin_loopback) as h:
            up_port = h.up_server.sockets[0].getsockname()[1]
            h.gateway.routes["openai"] = Route(
                alias="openai", secret_name="OpenAI", base_url=f"https://localhost:{up_port}/v1",
                header_name="Authorization", header_value=HEADER_VALUE, max_rpm=600)
            r = await h.client.get("/openai/eco")
            assert r.status_code == 200
            assert h.upstream.requests[0]["host"] == f"localhost:{up_port}"  # o nome segue no Host
    run(scenario())


def test_certificado_de_outro_nome_e_recusado_mesmo_no_ip_conferido():
    async def scenario():
        async with Harness(destination_check=_pin_loopback) as h:
            up_port = h.up_server.sockets[0].getsockname()[1]
            h.gateway.routes["openai"] = Route(
                alias="openai", secret_name="OpenAI", base_url=f"https://api.exemplo.test:{up_port}/v1",
                header_name="Authorization", header_value=HEADER_VALUE, max_rpm=600)
            r = await h.client.get("/openai/eco")
            assert r.status_code == 502 and h.upstream.requests == []
    run(scenario())


def test_pin_target():
    from gateway import pin_target

    assert pin_target("https://api.x.test/v1/a?b=1", "api.x.test", "203.0.113.7") == (
        "https://203.0.113.7/v1/a?b=1", {"sni_hostname": "api.x.test"})
    assert pin_target("https://api.x.test:8443/v1", "api.x.test", "2001:db8::1") == (
        "https://[2001:db8::1]:8443/v1", {"sni_hostname": "api.x.test"})
    assert pin_target("https://203.0.113.7/v1", "203.0.113.7", "203.0.113.7") == ("https://203.0.113.7/v1", {})
    assert pin_target("https://api.x.test/v1", "api.x.test", None) == ("https://api.x.test/v1", {})


def test_check_destination_devolve_o_ip_conferido():
    assert run(check_destination("93.184.216.34", 443, False)) == "93.184.216.34"


def test_nomes_diferentes_no_mesmo_ip_nao_dividem_conexao():
    """Com a conexão presa ao IP, o segundo nome não pode aproveitar o TLS validado para o primeiro."""
    async def scenario():
        async with Harness(destination_check=_pin_loopback) as h:
            up_port = h.up_server.sockets[0].getsockname()[1]
            common = {"secret_name": "OpenAI", "header_name": "Authorization", "header_value": HEADER_VALUE,
                      "max_rpm": 600}
            h.gateway.routes["openai"] = Route(alias="openai", base_url=f"https://localhost:{up_port}/v1", **common)
            h.gateway.routes["outra"] = Route(alias="outra", base_url=f"https://api.exemplo.test:{up_port}/v1", **common)
            h.gateway.buckets["outra"] = h.gateway.buckets["openai"]
            assert (await h.client.get("/openai/eco")).status_code == 200   # abre e mantém a conexão
            r = await h.client.get("/outra/eco")
            assert r.status_code == 502 and len(h.upstream.requests) == 1    # certificado não vale para o nome
    run(scenario())
