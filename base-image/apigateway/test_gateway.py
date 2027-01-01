"""Unitários do gateway de saída (change gateway-de-segredos-externos, tasks 4.1-4.6) — sem Docker.

Um servidor HTTPS de teste em loopback, com uma CA gerada aqui mesmo, faz o papel da API externa.
Ele nunca devolve o valor da credencial (só o SHA-256 dela), exceto nas rotas que testam vazamento.
"""

import asyncio
import contextlib
import datetime
import hashlib
import ipaddress
import json
import os
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import time

import httpx
import pytest
from cryptography import x509
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

import sidecar
from gateway import (Gateway, GatewayError, PortalRecorder, Route, TokenBucket, build_target, check_destination,
                     pin_target, secret_markers, serve)
from portal import PortalClient, PortalDenied, PortalUnavailable
from state import Credential, CredentialUnavailable, PortalState, RouteConfig
from test_state import Clock, FakePortal, PortalServer, reply_with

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
        elif path == "/v1/eco-segredo-partido":
            writer.write(b"HTTP/1.1 200 OK\r\ntransfer-encoding: chunked\r\n\r\n")
            half = len(auth) // 2
            for piece in (auth[:half].encode(), auth[half:].encode()):
                writer.write(b"%x\r\n%s\r\n" % (len(piece), piece))
                await writer.drain()
                await asyncio.sleep(0.1)  # chegam ao gateway em leituras separadas
            writer.write(b"0\r\n\r\n")
        elif path == "/v1/nao-autorizado":
            send("401 Unauthorized", b'{"erro":"chave recusada"}')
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


def route_config(base_url: str, **changes) -> RouteConfig:
    return RouteConfig(**{"alias": "openai", "secret_name": "OpenAI", "base_url": base_url,
                          "header_name": "Authorization", "header_prefix": "Bearer ", "max_rpm": 600,
                          "credential_revision": "r1", **changes})


class FakeState:
    """O que o gateway usa de `PortalState`, com uma rota e o valor `SECRET`. `on_credential` roda
    dentro de `credential()`, como uma releitura da configuração."""

    def __init__(self, route: RouteConfig, internet_enabled: bool = True):
        self.routes = {route.alias: route}
        self.internet_enabled = internet_enabled
        self.value: str | None = SECRET
        self.on_credential = lambda: None
        self.refreshes = 0
        self.rejections: list[str] = []

    async def refresh(self) -> None:
        self.refreshes += 1

    async def credential(self, alias: str) -> Credential:
        await asyncio.sleep(0)
        self.on_credential()
        if self.value is None or alias not in self.routes:
            raise CredentialUnavailable("sem credencial")
        return Credential(self.value, self.routes[alias].credential_revision)

    def rejected(self, alias: str) -> None:
        self.rejections.append(alias)


class Harness:
    """API de teste (HTTPS) + gateway (HTTP em loopback) + cliente da app. `state` recebe o endereço
    da API de teste e devolve o estado; sem ele, um `FakeState`."""

    def __init__(self, **gateway_kwargs):
        self.gateway_kwargs = gateway_kwargs
        self.entries: list[dict] = []
        self.logs: list[str] = []

    async def __aenter__(self):
        self.upstream = Upstream()
        self.up_server = await asyncio.start_server(self.upstream.handle, "127.0.0.1", 0, ssl=_server_ssl())
        up_port = self.up_server.sockets[0].getsockname()[1]
        route_kwargs = self.gateway_kwargs.pop("route", {})
        self.up_url = f"https://127.0.0.1:{up_port}/v1"
        make_state = self.gateway_kwargs.pop("state", None)
        internet_enabled = self.gateway_kwargs.pop("internet_enabled", True)
        if make_state:
            self.state = make_state(self.up_url)
        else:
            self.state = FakeState(route_config(**{"base_url": self.up_url, **route_kwargs}), internet_enabled)
        kwargs = {"ssl_context": _client_ssl(), "destination_check": _allow_all,
                  "recorder": self.entries.append, "log": lambda *a: self.logs.append(" ".join(map(str, a)))}
        kwargs.update(self.gateway_kwargs)
        self.gateway = Gateway(self.state, **kwargs)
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
                  header_prefix="", max_rpm=1)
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


def test_segredo_partido_entre_dois_pedacos_tem_a_resposta_interrompida():
    async def scenario():
        async with Harness() as h:
            received = b""
            with pytest.raises(httpx.RemoteProtocolError):  # encerrada sem o fim da resposta
                async with h.client.stream("GET", "/openai/eco-segredo-partido") as r:
                    async for chunk in r.aiter_raw():
                        received += chunk
            # o primeiro pedaço passou sozinho: o corte foi no segundo, que completaria o valor
            assert received == HEADER_VALUE[:len(HEADER_VALUE) // 2].encode()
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


@pytest.mark.parametrize("failure", [PortalUnavailable("fora do ar"), PortalDenied("recusado")])
def test_registro_em_lote_nao_derruba_a_chamada_com_o_portal_fora(failure):
    async def scenario():
        portal = FakePortal()
        portal.failing = {"calls": failure}
        recorder = PortalRecorder(portal, interval=0.01)
        running = asyncio.create_task(recorder.run())
        for lote in (1, 2):  # a primeira falha não encerra o envio
            for i in range(3):
                recorder.record({"alias": "a", "method": "GET", "path": f"/{i}", "outcome": "ok"})
            for _ in range(200):
                if portal.count["calls"] == lote:
                    break
                await asyncio.sleep(0.01)
            assert portal.count["calls"] == lote and recorder.pending == []
        assert not running.done()
        running.cancel()

    run(scenario())


def test_registro_envia_o_lote_selado_com_a_chave_do_sistema():
    async def scenario():
        call = {"alias": "a", "method": "GET", "path": "/x", "outcome": "ok"}
        async with PortalServer(reply_with({"recorded": 1})) as server:
            recorder = PortalRecorder(server.client)
            await recorder.flush()  # nada a enviar
            recorder.record(call)
            await recorder.flush()
            [(line, headers, request)] = server.requests
            assert "POST /internal/api-gateway/v1/calls" in line and headers["x-aidb-apigw-system"] == "sistema-1"
            assert request["calls"] == [call]
            assert b'"path"' not in server.traffic

    run(scenario())


PORTAL_MAX_BODY = 1024 * 1024  # maior corpo que o portal aceita em `calls`


@pytest.mark.parametrize("char", ["\x01", "é", "\U0001f600"])  # \x01 vira \\u0001, o que mais ocupa no JSON
def test_o_pior_lote_selado_cabe_no_limite_do_portal(char):
    async def scenario():
        sizes = []

        def answer(request, body):
            sizes.append((len(request["calls"]), len(body)))
            return reply_with({"recorded": 1})(request, body)

        async with PortalServer(answer) as server:
            recorder = PortalRecorder(server.client)
            for _ in range(450):
                recorder.record({"alias": char * 5_000, "secret_name": char * 5_000, "method": char * 5_000,
                                 "path": char * 5_000, "status": 2**31, "outcome": "credential_unavailable",
                                 "request_bytes": 2**63, "response_bytes": 2**63, "duration_ms": 2**63})
            while recorder.pending:
                await recorder.flush()
            assert [n for n, _ in sizes] == [200, 200, 50]
            assert max(size for _, size in sizes) <= PORTAL_MAX_BODY
            call = server.requests[0][2]["calls"][0]
            assert {k: len(v) for k, v in call.items() if isinstance(v, str) and k != "outcome"} == {
                "alias": 120, "secret_name": 120, "method": 10, "path": 300}

    run(scenario())


def test_chamada_normal_junto_de_metodos_gigantes_e_registrada():
    async def scenario():
        def answer(request, body):
            return (413, b"") if len(body) > PORTAL_MAX_BODY else reply_with({"recorded": 1})(request, body)

        logs = []
        async with PortalServer(answer) as server:
            recorder = PortalRecorder(server.client, log=lambda *a: logs.append(a))
            async with Harness(recorder=recorder.record) as h:
                for _ in range(20):
                    out = await h.raw(b"A" * 65_000 + b" /inexistente/x HTTP/1.1\r\nHost: x\r\n\r\n")
                    assert out.startswith(b"HTTP/1.1 404")
                assert (await h.client.get("/openai/eco")).status_code == 200
                for _ in range(200):
                    if len(recorder.pending) == 21:
                        break
                    await asyncio.sleep(0.01)
                await recorder.flush()
            assert logs == []
            [(_, _, request)] = server.requests
            assert [c["method"] for c in request["calls"]] == ["A" * 10] * 20 + ["GET"]
            assert request["calls"][-1]["outcome"] == "ok"

    run(scenario())


# ---------- rota e marcadores ----------

def test_rota_montada_da_configuracao():
    route = Route.from_config(route_config("https://api.openai.com/v1", max_rpm=5))
    assert (route.alias, route.host, route.port, route.prefix, route.max_rpm) == ("openai", "api.openai.com", 443, "/v1", 5)
    assert route.header_prefix == "Bearer "


@pytest.mark.parametrize("value, prefix, expected", [
    ("valor-longo", "Bearer ", {b"valor-longo", b"Bearer valor-longo"}),
    ("curto", "Bearer ", {b"Bearer curto"}),
    ("curto", "", set()),
    # prefixo sem espaço: o valor sozinho também é reconhecido
    ("valor-longo", "token=", {b"valor-longo", b"token=valor-longo"}),
    # esquema cadastrado junto do valor: só a parte secreta também é reconhecida
    ("Basic dXN1YXJpbw==", "", {b"Basic dXN1YXJpbw==", b"dXN1YXJpbw=="}),
])
def test_marcadores_do_valor(value, prefix, expected):
    assert set(secret_markers(value, prefix)) == expected


# ---------- estado buscado no portal (change gateway-credencial-sob-demanda) ----------

class RoutedPortal(FakePortal):
    """Portal falso em que cada revisão da credencial tem o seu destino."""

    def __init__(self, urls: dict[str, str], max_rpm: int = 600, **secrets):
        super().__init__(**secrets)
        self.urls, self.max_rpm = urls, max_rpm

    def config(self) -> dict:
        config = super().config()
        for route in config["routes"]:
            route["base_url"], route["max_rpm"] = self.urls[route["credential_revision"]], self.max_rpm
        config.pop("revision")
        return {"revision": json.dumps(config), **config}


def test_revogado_responde_404_sem_contatar_o_destino():
    async def scenario():
        clock, portals = Clock(), []

        def state(url):
            portals.append(RoutedPortal({"r1": url}, openai=("r1", SECRET, None)))
            return PortalState(portals[0], clock=clock)

        async with Harness(state=state) as h:
            assert (await h.client.get("/openai/eco")).status_code == 200
            portals[0].secrets.clear()
            clock.now = 6
            r = await h.client.get("/openai/eco")
            assert r.status_code == 404 and len(h.upstream.requests) == 1
            await h.wait_entries(2)
            assert h.entries[1]["outcome"] == "unavailable"
            assert h.gateway.buckets == {}
    run(scenario())


def test_sem_credencial_responde_503_e_registra_credential_unavailable():
    async def scenario():
        async with Harness() as h:
            h.state.value = None
            r = await h.client.get("/openai/eco")
            assert r.status_code == 503
            assert r.json() == {"erro": "a credencial desta API não está disponível agora"}
            await h.wait_entries()
            assert h.upstream.requests == []
            assert (h.entries[0]["outcome"], h.entries[0]["status"]) == ("credential_unavailable", 503)
            assert h.entries[0]["secret_name"] == "OpenAI"
    run(scenario())


@pytest.mark.parametrize("base_url", ["ftp://api.exemplo.test/v1", "https://", "https://[::1/v1",
                                      "https://api.exemplo.test:porta/v1", "https://api.exemplo.test:0/v1",
                                      "https://api.exemplo.test:70000/v1",
                                      "https://ação.exemplo.test/v1", "https://api.exemplo.test/\x00"])
def test_destino_malformado_na_configuracao_responde_503(base_url):
    async def scenario():
        checked = []

        async def check(*args):
            checked.append(args)

        async with Harness(route={"base_url": base_url}, destination_check=check) as h:
            r = await h.client.get("/openai/eco")
            assert r.status_code == 503
            assert r.json() == {"erro": "a credencial desta API não está disponível agora"}
            assert checked == [] and h.upstream.requests == []
            await h.wait_entries()
            assert (h.entries[0]["outcome"], h.entries[0]["secret_name"]) == ("credential_unavailable", "OpenAI")
    run(scenario())


def test_portal_fora_desde_o_inicio_responde_503():
    async def scenario():
        portal = FakePortal()
        portal.down()
        async with Harness(state=lambda url: PortalState(portal, clock=Clock())) as h:
            r = await h.client.get("/openai/eco")
            assert r.status_code == 503 and h.upstream.requests == []
            await h.wait_entries()
            assert h.entries[0]["outcome"] == "credential_unavailable" and h.entries[0]["alias"] == "openai"
    run(scenario())


def test_reler_a_configuracao_nao_devolve_fichas():
    async def scenario():
        clock, portals = Clock(), []

        def state(url):
            portals.append(RoutedPortal({"r1": url, "r2": url}, max_rpm=2, openai=("r1", SECRET, None)))
            return PortalState(portals[0], clock=clock)

        async with Harness(state=state) as h:
            for _ in range(2):
                assert (await h.client.get("/openai/eco")).status_code == 200
            portals[0].secrets["openai"] = ("r2", "outro-valor", None)  # a configuração muda de fato
            clock.now = 6
            assert (await h.client.get("/openai/eco")).status_code == 429
            assert portals[0].count["config"] == 2 and h.state.routes["openai"].credential_revision == "r2"
            assert len(h.upstream.requests) == 2
    run(scenario())


def test_reduzir_o_limite_vale_na_proxima_chamada():
    async def scenario():
        now = [0.0]
        async with Harness(clock=lambda: now[0]) as h:
            assert (await h.client.get("/openai/eco")).status_code == 200
            h.state.routes["openai"] = route_config(h.up_url, max_rpm=1)
            assert (await h.client.get("/openai/eco")).status_code == 200
            r = await h.client.get("/openai/eco")
            assert r.status_code == 429 and r.headers["retry-after"] == "60"  # a reposição também é a nova
            # aumentar não dá fichas na hora: só a reposição fica mais rápida
            h.state.routes["openai"] = route_config(h.up_url, max_rpm=60)
            assert (await h.client.get("/openai/eco")).status_code == 429
            now[0] = 1.0
            assert (await h.client.get("/openai/eco")).status_code == 200
    run(scenario())


def test_mudar_o_limite_credita_o_tempo_passado_pela_reposicao_antiga():
    now = [0.0]
    bucket = TokenBucket(2, clock=lambda: now[0])
    assert bucket.take() is None and bucket.take() is None
    now[0] = 30.0
    bucket.resize(600)
    assert bucket.take() is None and bucket.take() == pytest.approx(0.1)


def test_401_do_destino_chega_a_app_e_marca_a_credencial():
    async def scenario():
        async with Harness() as h:
            assert (await h.client.get("/openai/erro")).status_code == 500
            assert h.state.rejections == []
            r = await h.client.get("/openai/nao-autorizado")
            assert r.status_code == 401 and r.json() == {"erro": "chave recusada"}
            assert h.state.rejections == ["openai"]
    run(scenario())


def test_chamada_em_fluxo_termina_mesmo_com_revogacao():
    async def scenario():
        async with Harness() as h:
            received = b""
            async with h.client.stream("GET", "/openai/stream") as r:
                async for chunk in r.aiter_raw():
                    if not received:
                        h.state.routes.clear()
                        assert (await h.client.get("/openai/eco")).status_code == 404
                    received += chunk
            assert received == b"data: 0\n\ndata: 1\n\ndata: 2\n\n"
    run(scenario())


def test_destino_trocado_durante_a_busca_nao_recebe_a_chave_nova():
    async def scenario():
        new = Upstream()
        new_server = await asyncio.start_server(new.handle, "127.0.0.1", 0, ssl=_server_ssl())
        new_url = f"https://127.0.0.1:{new_server.sockets[0].getsockname()[1]}/v1"
        portals, checked = [], []

        def state(url):
            portals.append(RoutedPortal({"r1": url, "r2": new_url}, max_rpm=1, openai=("r1", SECRET, None)))
            return PortalState(portals[0], clock=Clock())

        async def check(host, port, allow_private):
            checked.append(port)

        async with Harness(state=state, destination_check=check) as h:
            await h.state.refresh()
            # o alias passa a outro segredo e destino, e a configuração em memória ainda é recente
            portals[0].secrets["openai"] = ("r2", "chave-nova", None)
            # com uma ficha só: recomeçar não gasta outra
            assert (await h.client.get("/openai/eco")).status_code == 200
            assert h.upstream.requests == []
            [request] = new.requests
            assert request["auth_sha"] == hashlib.sha256(b"Bearer chave-nova").hexdigest()
            assert request["host"] == new_url.removeprefix("https://").removesuffix("/v1")
            assert checked == [h.up_server.sockets[0].getsockname()[1], new_server.sockets[0].getsockname()[1]]
        new_server.close()
    run(scenario())


def test_rota_que_muda_de_novo_recusa_sem_contatar_o_destino():
    async def scenario():
        async with Harness() as h:
            revisions = iter(range(2, 10))

            def change():
                h.state.routes["openai"] = route_config(h.up_url, credential_revision=f"r{next(revisions)}")

            h.state.on_credential = change
            r = await h.client.get("/openai/eco")
            assert r.status_code == 503 and h.upstream.requests == []
            assert next(revisions) == 4  # uma tentativa e um só recomeço
            await h.wait_entries()
            assert h.entries[0]["outcome"] == "credential_unavailable"
    run(scenario())


@pytest.mark.parametrize("change, status", [("route", 404), ("internet", 503)])
def test_revogar_ou_desligar_durante_a_busca_vale_para_a_chamada(change, status):
    async def scenario():
        async with Harness() as h:
            credential = h.state.credential

            async def slow(alias):
                value = await credential(alias)
                if change == "route":
                    h.state.routes.clear()
                else:
                    h.state.internet_enabled = False
                return value

            h.state.credential = slow
            r = await h.client.get("/openai/eco")
            assert r.status_code == status and h.upstream.requests == []
    run(scenario())


def test_toda_requisicao_confere_o_estado():
    async def scenario():
        async with Harness() as h:
            await h.client.get("/openai/eco")
            await h.client.get("/outra/eco")
            assert h.state.refreshes == 2
    run(scenario())


# ---------- 4.6: entrada do sidecar ----------

@pytest.mark.parametrize("key", [None, "", "chave-invalida-que-nao-pode-aparecer"])
def test_sidecar_sem_chave_sai_com_erro_sem_imprimir_ambiente(key):
    env = {**os.environ, "SYSTEM_ID": "sistema-do-teste", "GATEWAY_EXTRA_CA_PEM": "", "OUTRA": SECRET}
    env.pop("APPAIFORGE_API_GATEWAY_KEY", None)
    if key is not None:
        env["APPAIFORGE_API_GATEWAY_KEY"] = key
    done = subprocess.run([sys.executable, sidecar.__file__], env=env, capture_output=True, text=True, timeout=30)
    output = done.stdout + done.stderr
    assert done.returncode == 1 and "APPAIFORGE_API_GATEWAY_KEY" in output
    assert "Traceback" not in output and SECRET not in output and "sistema-do-teste" not in output
    assert not key or key not in output


async def _run_sidecar_until_sigterm(monkeypatch) -> tuple[list, PortalServer, float]:
    """Sobe o sidecar com um portal em loopback, faz uma chamada (404) e envia SIGTERM. Devolve os
    encerramentos, com o servidor ainda atendendo ou não, o portal e quanto o encerramento levou."""
    events, servers = [], []

    async def serve_and_keep(*args):
        servers.append(await serve(*args))
        return servers[0]

    def traced(cls):
        original = cls.aclose

        async def aclose(self):
            events.append((cls.__name__, servers[0].is_serving()))
            await original(self)
        monkeypatch.setattr(cls, "aclose", aclose)

    monkeypatch.setattr(sidecar, "serve", serve_and_keep)
    traced(PortalState)
    traced(PortalClient)
    key = Fernet.generate_key().decode()
    replies = {"config": {"revision": "c1", "internet_enabled": True, "routes": []}, "calls": {"recorded": 1}}
    async with PortalServer(lambda request, body: reply_with(replies[request["op"]], key)(request, body), key) as portal:
        for name, value in {"SYSTEM_ID": "sistema-1", "APPAIFORGE_API_GATEWAY_KEY": key, "LISTEN_PORT": "0",
                            "APPAIFORGE_PORTAL_INTERNAL_URL": portal.url}.items():
            monkeypatch.setenv(name, value)
        running = asyncio.create_task(sidecar.main_async())
        while not servers:
            await asyncio.sleep(0.01)
        port = servers[0].sockets[0].getsockname()[1]
        async with httpx.AsyncClient(trust_env=False) as client:
            assert (await client.get(f"http://127.0.0.1:{port}/crm/x")).status_code == 404
        os.kill(os.getpid(), signal.SIGTERM)
        started = time.monotonic()
        await asyncio.wait_for(running, timeout=5)
        return events[:2], portal, time.monotonic() - started


def test_sidecar_atende_com_o_estado_do_portal_e_encerra_em_ordem(monkeypatch, capsys):
    events, portal, elapsed = run(_run_sidecar_until_sigterm(monkeypatch))
    assert events == [("PortalState", False), ("PortalClient", False)]
    # o registro ainda pendente sai antes de o cliente do portal fechar
    assert [request["op"] for _, _, request in portal.requests] == ["config", "calls"]
    [call] = portal.requests[1][2]["calls"]
    assert (call["alias"], call["outcome"]) == ("crm", "unavailable")
    assert elapsed < 1
    assert portal.key not in capsys.readouterr().out


@pytest.mark.parametrize("failure, message", [
    ("lento", "não terminou em 0.2 s"), ("fora", "não enviado ao portal: fora do ar"),
    ("inesperada", "falhou: RuntimeError")])
def test_ultimo_registro_que_falha_ou_demora_nao_impede_o_encerramento(monkeypatch, capsys, failure, message):
    original, attempts = PortalClient.call, []

    async def call(self, op, payload):
        if op != "calls":
            return await original(self, op, payload)
        attempts.append(payload)
        if failure == "lento":
            await asyncio.sleep(60)
        if failure == "inesperada":
            raise RuntimeError("conteúdo que não pode ir para o log")
        raise PortalUnavailable("fora do ar")

    monkeypatch.setattr(PortalClient, "call", call)
    monkeypatch.setattr(sidecar, "LAST_SEND_TIMEOUT", 0.2)
    events, _, elapsed = run(_run_sidecar_until_sigterm(monkeypatch))
    assert events == [("PortalState", False), ("PortalClient", False)]
    assert len(attempts) == 1 and elapsed < 1
    output = capsys.readouterr().out
    assert output.count("registro") == 1 and message in output and "não pode ir para o log" not in output


def test_encerrar_o_registro_espera_o_lote_em_curso_e_envia_o_restante():
    async def scenario():
        portal = FakePortal()
        sent, gate = [], asyncio.Event()

        async def call(op, payload):
            await gate.wait()
            sent.append(len(payload["calls"]))
            return {"recorded": 1}

        portal.call = call
        recorder = PortalRecorder(portal, interval=60, batch=1)
        running = asyncio.create_task(recorder.run())
        recorder.record({"alias": "a"})
        await asyncio.sleep(0.01)  # o primeiro lote já saiu e espera o portal
        for _ in range(600):
            recorder.record({"alias": "a"})
        recorder.stop()
        gate.set()
        await asyncio.wait_for(running, timeout=2)
        assert sent == [1, 200, 200, 200]
    run(scenario())


# ---------- conexão no IP conferido (pentest A-15) ----------

async def _pin_loopback(host, port, allow_private):
    return "127.0.0.1"


def test_conecta_no_ip_conferido_e_valida_o_certificado_pelo_nome():
    async def scenario():
        async with Harness(destination_check=_pin_loopback) as h:
            up_port = h.up_server.sockets[0].getsockname()[1]
            h.state.routes["openai"] = route_config(f"https://localhost:{up_port}/v1")
            r = await h.client.get("/openai/eco")
            assert r.status_code == 200
            assert h.upstream.requests[0]["host"] == f"localhost:{up_port}"  # o nome segue no Host
    run(scenario())


def test_certificado_de_outro_nome_e_recusado_mesmo_no_ip_conferido():
    async def scenario():
        async with Harness(destination_check=_pin_loopback) as h:
            up_port = h.up_server.sockets[0].getsockname()[1]
            h.state.routes["openai"] = route_config(f"https://api.exemplo.test:{up_port}/v1")
            r = await h.client.get("/openai/eco")
            assert r.status_code == 502 and h.upstream.requests == []
    run(scenario())


def test_pin_target():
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
            h.state.routes["openai"] = route_config(f"https://localhost:{up_port}/v1")
            h.state.routes["outra"] = route_config(f"https://api.exemplo.test:{up_port}/v1", alias="outra")
            assert (await h.client.get("/openai/eco")).status_code == 200   # abre e mantém a conexão
            r = await h.client.get("/outra/eco")
            assert r.status_code == 502 and len(h.upstream.requests) == 1    # certificado não vale para o nome
    run(scenario())


# ---------- destinos internos (change gateway-no-kubernetes, D6 e D7) ----------

@contextlib.asynccontextmanager
async def _http_upstream():
    """API de teste sem TLS. Devolve ela e a porta."""
    upstream = Upstream()
    server = await asyncio.start_server(upstream.handle, "127.0.0.1", 0)
    try:
        yield upstream, server.sockets[0].getsockname()[1]
    finally:
        server.close()


def _resolve_to(monkeypatch, *ips: str) -> None:
    """Faz todo nome resolver para `ips`, na checagem real do gateway."""
    async def getaddrinfo(self, host, port, **kwargs):
        return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))
                for ip in ips]
    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", getaddrinfo)


def _count_credentials(h: Harness) -> list[str]:
    asked, credential = [], h.state.credential

    async def counted(alias):
        asked.append(alias)
        return await credential(alias)

    h.state.credential = counted
    return asked


def test_rota_interna_http_recebe_a_credencial():
    async def scenario():
        async with _http_upstream() as (up, port), Harness(destination_check=_pin_loopback) as h:
            h.state.routes["openai"] = route_config(f"http://litellm.ia.svc:{port}/v1", internal=True)
            r = await h.client.post("/openai/eco?a=1", content=b"oi", headers={"Authorization": "Bearer da-app"})
            assert r.status_code == 200 and r.json() == {"ok": True, "body": "oi"}
            [request] = up.requests
            assert request["auth_sha"] == hashlib.sha256(HEADER_VALUE.encode()).hexdigest()
            assert (request["host"], request["path"], request["query"]) == (f"litellm.ia.svc:{port}", "/v1/eco", "a=1")
            await h.wait_entries()
            assert h.entries[0]["outcome"] == "ok"
            _no_secret_anywhere(h, r.text)
    run(scenario())


@pytest.mark.parametrize("allow_private", [False, True])
def test_http_sem_marca_e_recusado_sem_conectar(allow_private):
    async def scenario():
        checked = []

        async def check(*args):
            checked.append(args)
            return "127.0.0.1"

        async with _http_upstream() as (up, port), \
                Harness(destination_check=check, allow_private=allow_private) as h:
            h.state.routes["openai"] = route_config(f"http://litellm.ia.svc:{port}/v1")
            asked = _count_credentials(h)
            r = await h.client.get("/openai/eco")
            assert r.status_code == 502 and "não permitido" in r.json()["erro"]
            assert (asked, checked, up.requests) == ([], [], [])
            await h.wait_entries()
            assert h.entries[0]["outcome"] == "blocked_destination"
    run(scenario())


@pytest.mark.parametrize("bad_url, status", [("http://litellm.ia.svc:4000", 502), ("https://[::1", 503)])
def test_rota_recusada_nao_derruba_as_outras(bad_url, status):
    async def scenario():
        def state(url):
            portal = RoutedPortal({"r1": bad_url, "r2": url}, ruim=("r1", "x", None), openai=("r2", SECRET, None))
            return PortalState(portal, clock=Clock())

        async with Harness(state=state) as h:
            assert (await h.client.get("/ruim/eco")).status_code == status
            assert (await h.client.get("/openai/eco")).status_code == 200
            assert len(h.upstream.requests) == 1
    run(scenario())


@pytest.mark.parametrize("ip", [
    "127.0.0.1", "169.254.169.254", "fd00:ec2::254", "100.100.100.200", "::1", "fe80::1", "0.0.0.0", "::",
    "224.0.0.1", "ff02::1", "fd00:ec2::254%eth0",
    "::ffff:169.254.169.254", "::ffff:127.0.0.1", "::ffff:100.100.100.200", "::ffff:127.0.0.1%eth0",
    "64:ff9b::169.254.169.254", "64:ff9b::100.100.100.200", "2002:a9fe:a9fe::1", "2002:7f00:1::",
    "::169.254.169.254", "::127.0.0.1", "64:ff9b:1::1", "64:ff9b:1:808:8:800::",
])
@pytest.mark.parametrize("allow_private", [False, True])
def test_local_e_metadados_recusados_ate_na_rota_interna(ip, allow_private, monkeypatch):
    _resolve_to(monkeypatch, ip)
    for host in (ip, "litellm.ia.svc"):
        with pytest.raises(GatewayError) as exc:
            run(check_destination(host, 4000, allow_private))
        assert (exc.value.status, exc.value.outcome) == (502, "blocked_destination")


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_destino_interno_que_passa_a_resolver_para_metadados_nao_busca_a_credencial(scheme, monkeypatch):
    async def scenario():
        async with Harness(destination_check=check_destination) as h:
            h.state.routes["openai"] = route_config(f"{scheme}://litellm.ia.svc:4000", internal=True)
            asked = _count_credentials(h)
            _resolve_to(monkeypatch, "10.0.0.5", "169.254.169.254")  # basta um dos endereços ser proibido
            r = await h.client.get("/openai/eco")
            assert r.status_code == 502 and asked == []
            await h.wait_entries()
            assert h.entries[0]["outcome"] == "blocked_destination"
    run(scenario())


@pytest.mark.parametrize("ip", ["10.0.0.5", "fd12::5", "::ffff:10.0.0.5", "64:ff9b::10.0.0.5", "2002:a00:5::1",
                                "::10.0.0.5", "100.64.0.9"])
def test_rede_privada_so_na_rota_interna(ip, monkeypatch):
    """A rota comum é recusada na conferência; a interna passa dela e chega a buscar a credencial."""
    async def scenario(internal):
        async with Harness(destination_check=check_destination) as h:
            h.state.routes["openai"] = route_config("https://litellm.ia.svc:4000", internal=internal)
            h.state.value = None  # para antes de conectar
            asked = _count_credentials(h)
            _resolve_to(monkeypatch, ip)
            r = await h.client.get("/openai/eco")
            return r.status_code, asked

    assert run(scenario(False)) == (502, [])
    monkeypatch.undo()
    assert run(scenario(True)) == (503, ["openai"])


def test_nat64_de_ipv4_publico_continua_aceito_na_rota_comum():
    assert run(check_destination("64:ff9b::8.8.8.8", 443, False)) == "64:ff9b::808:808"


def test_nome_que_o_resolvedor_nao_aceita_tem_erro_proprio():
    with pytest.raises(GatewayError) as exc:
        run(check_destination("a..b", 443, False))
    assert exc.value.outcome == "upstream_failure"


@pytest.mark.parametrize("base_url, port, netloc", [
    ("http://litellm.ia.svc:4000/v1", 4000, "litellm.ia.svc:4000"),
    ("http://litellm.ia.svc", 80, "litellm.ia.svc"),
    ("http://litellm.ia.svc:80", 80, "litellm.ia.svc"),
    ("http://litellm.ia.svc:443", 443, "litellm.ia.svc:443"),
    ("https://litellm.ia.svc", 443, "litellm.ia.svc"),
    ("https://litellm.ia.svc:80", 80, "litellm.ia.svc:80"),
    ("http://[fd00:0::5]:4000", 4000, "[fd00:0::5]:4000"),
    ("http://[fd00::5]", 80, "[fd00::5]"),
])
def test_host_enviado_e_o_do_cadastro(base_url, port, netloc):
    async def scenario():
        sent = []

        async def answer(request):
            sent.append(request)
            return httpx.Response(200, stream=httpx.ByteStream(b"{}"))

        async with Harness(destination_check=_pin_loopback) as h:
            h.state.routes["openai"] = route_config(base_url, internal=True)
            route = Route.from_config(h.state.routes["openai"])
            assert (route.scheme, route.port) == (base_url.partition(":")[0], port)
            client = h.gateway._client_for(route)
            client._transport = httpx.MockTransport(answer)
            assert (await h.client.get("/openai/eco")).status_code == 200
        [request] = sent
        assert request.headers.get_list("host") == [netloc]
        default = {"http": 80, "https": 443}[route.scheme]
        assert (request.url.scheme, request.url.host, request.url.port or default) == (route.scheme, "127.0.0.1", port)
        assert ("sni_hostname" in request.extensions) == (route.scheme == "https")
    run(scenario())


def test_marca_retirada_vale_na_conferencia_seguinte():
    async def scenario():
        async with _http_upstream() as (up, port):
            clock, portals = Clock(), []

            class MarkedPortal(RoutedPortal):
                marks = {"interna": True, "openai": False}

                def config(self):
                    config = super().config()
                    for route in config["routes"]:
                        route["internal"] = self.marks[route["alias"]]
                    config.pop("revision")
                    return {"revision": json.dumps(config), **config}

            def state(url):
                portals.append(MarkedPortal({"r1": f"http://litellm.ia.svc:{port}/v1", "r2": url},
                                            interna=("r1", SECRET, None), openai=("r2", SECRET, None)))
                return PortalState(portals[0], clock=clock)

            async with Harness(state=state, destination_check=_pin_loopback) as h:
                assert (await h.client.get("/interna/eco")).status_code == 200
                portals[0].marks = {"interna": False, "openai": False}
                clock.now = 6
                r = await h.client.get("/interna/eco")
                assert r.status_code == 502 and len(up.requests) == 1
                assert portals[0].count["credential"] == 1
                # as outras APIs do sistema seguem atendidas
                assert (await h.client.get("/openai/eco")).status_code == 200
    run(scenario())


def test_marca_retirada_durante_a_busca_recusa_a_chamada():
    async def scenario():
        async with _http_upstream() as (up, port), Harness(destination_check=_pin_loopback) as h:
            url = f"http://litellm.ia.svc:{port}/v1"
            h.state.routes["openai"] = route_config(url, internal=True)
            h.state.on_credential = lambda: h.state.routes.update(openai=route_config(url))
            assert (await h.client.get("/openai/eco")).status_code == 502
            assert up.requests == []
    run(scenario())


def test_http_e_https_do_mesmo_host_nao_dividem_cliente():
    async def scenario():
        async with Harness() as h:
            clients = {id(h.gateway._client_for(Route.from_config(route_config(url, internal=True))))
                       for url in ("http://a.test", "https://a.test", "https://a.test/v1", "https://a.test:8443")}
            assert len(clients) == 3
    run(scenario())


@pytest.mark.parametrize("rest", ["/@evil.test", "//evil.test/x", "/:443/x", "/https://evil.test", ""])
def test_caminho_nao_troca_esquema_host_nem_porta(rest):
    for base in ("http://litellm.ia.svc:443", "http://litellm.ia.svc", "https://litellm.ia.svc:80/v1"):
        url = build_target(Route.from_config(route_config(base, internal=True)), rest, "")
        assert httpx.URL(url).copy_with(path="/") == httpx.URL(base).copy_with(path="/")


def test_pin_target_http_nao_usa_sni():
    assert pin_target("http://a.test:4000/v1", "a.test", "10.0.0.5") == ("http://10.0.0.5:4000/v1", {})
