"""TLS entre o proxy e o banco (pentest A-16): leitura do DSN, contexto por modo e o handshake dos
dois proxies contra servidores falsos com certificado de verdade."""

import asyncio
import base64
import datetime
import socket
import ssl
import struct
import threading

import pytest

import mysql_proxy
import pg_proxy
import upstream_tls

x509 = pytest.importorskip("cryptography.x509")
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from cryptography.x509.oid import NameOID  # noqa: E402


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _cert(cn: str, issuer=None, san: str | None = None):
    """(certificado, chave). Sem `issuer` é uma CA autoassinada."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.datetime.now(datetime.timezone.utc)
    builder = (
        x509.CertificateBuilder().subject_name(name).issuer_name(issuer[0].subject if issuer else name)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5)).not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=issuer is None, path_length=None), critical=True)
    )
    if san:
        builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(san)]), critical=False)
    return builder.sign(issuer[1] if issuer else key, hashes.SHA256()), key


def _pem(cert) -> str:
    return cert.public_bytes(serialization.Encoding.PEM).decode()


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    d = tmp_path_factory.mktemp("pki")
    ca = _cert("ca-de-teste")
    server = _cert("localhost", issuer=ca, san="localhost")
    (d / "server.pem").write_text(_pem(server[0]))
    (d / "server.key").write_bytes(server[1].private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(d / "server.pem", d / "server.key")
    return {"ca": _pem(ca[0]), "outra_ca": _pem(_cert("outra-ca")[0]), "server_ctx": ctx}


# ---------- DSN e contexto ----------

def test_dsn_sem_parametros_e_sem_tls():
    assert upstream_tls.from_query("") == ("disable", "")
    assert upstream_tls.context("disable") is None
    for proxy in (pg_proxy, mysql_proxy):
        cfg = proxy.UpstreamConfig.from_dsn("postgresql://u:p@db.interno:5432/app")
        assert (cfg.tls_mode, cfg.tls_ca) == ("disable", "")


def test_dsn_com_modo_e_ca(pki):
    b64 = base64.urlsafe_b64encode(pki["ca"].encode()).decode().rstrip("=")
    for proxy in (pg_proxy, mysql_proxy):
        cfg = proxy.UpstreamConfig.from_dsn(f"postgresql://u:p%40x@db.interno:5432/app?sslmode=verify-full&sslrootcert_b64={b64}")
        assert cfg.tls_mode == "verify-full" and cfg.tls_ca == pki["ca"]
        assert (cfg.host, cfg.password, cfg.database) == ("db.interno", "p@x", "app")


def test_modo_desconhecido_no_dsn_e_erro_e_nao_vira_sem_tls():
    with pytest.raises(ValueError):
        upstream_tls.from_query("sslmode=prefer")
    with pytest.raises(ValueError):
        pg_proxy.UpstreamConfig.from_dsn("postgresql://u:p@h/db?sslmode=allow")


def test_contexto_por_modo(pki):
    require = upstream_tls.context("require")
    assert require.verify_mode == ssl.CERT_NONE and not require.check_hostname
    verify = upstream_tls.context("verify-full", pki["ca"])
    assert verify.verify_mode == ssl.CERT_REQUIRED and verify.check_hostname
    assert require.minimum_version == verify.minimum_version == ssl.TLSVersion.TLSv1_2


# ---------- Postgres ----------

async def _pg_server(pki, *, answer: bytes = b"S", extra: bytes = b""):
    seen = {}

    async def handle(reader, writer):
        try:
            seen["request"] = struct.unpack("!ii", await reader.readexactly(8))
            writer.write(answer + extra)
            await writer.drain()
            if answer != b"S" or extra:
                return
            await writer.start_tls(pki["server_ctx"])
            size = struct.unpack("!i", await reader.readexactly(4))[0]
            seen["startup"] = await reader.readexactly(size - 4)
            writer.write(b"R" + struct.pack("!ii", 8, 0) + b"Z" + struct.pack("!i", 5) + b"I")
            await writer.drain()
        except (ssl.SSLError, ConnectionError, asyncio.IncompleteReadError):
            seen["tls_falhou"] = True
        finally:
            writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1], seen


def _pg_connect(pki, mode, ca="", **server_kwargs):
    async def go():
        server, port, seen = await _pg_server(pki, **server_kwargs)
        cfg = pg_proxy.UpstreamConfig("localhost", port, "u", "p", "app", tls_mode=mode, tls_ca=ca)
        try:
            _reader, writer, _post = await asyncio.wait_for(pg_proxy.connect_upstream(cfg), 5)
            cifrada = writer.get_extra_info("ssl_object") is not None
            writer.close()
            return cifrada, seen
        finally:
            server.close()
    return _run(go())


def test_pg_require_sobe_tls_antes_do_startup(pki):
    cifrada, seen = _pg_connect(pki, "require")
    assert cifrada and seen["request"] == (8, pg_proxy.SSL_REQUEST)
    assert b"user\x00u\x00" in seen["startup"]  # o startup, com o usuário, só foi depois do TLS


def test_pg_verify_full_com_a_ca_certa(pki):
    cifrada, _ = _pg_connect(pki, "verify-full", pki["ca"])
    assert cifrada


def test_pg_verify_full_recusa_ca_que_nao_assinou(pki):
    with pytest.raises(ssl.SSLCertVerificationError):
        _pg_connect(pki, "verify-full", pki["outra_ca"])


def test_pg_banco_sem_tls_nao_recua_para_texto_puro(pki):
    with pytest.raises(pg_proxy.ProtocolError, match="exige TLS"):
        _pg_connect(pki, "require", answer=b"N")


def test_pg_bytes_antes_do_handshake_sao_recusados(pki):
    with pytest.raises((ConnectionError, ssl.SSLError, asyncio.IncompleteReadError)):
        _pg_connect(pki, "require", extra=b"E" + struct.pack("!i", 4))


# ---------- MySQL ----------

def _mysql_handshake(caps: int) -> bytes:
    seed = b"0123456789abcdefghij"
    return (
        b"\x0a" + b"8.4-fake\x00" + struct.pack("<I", 7) + seed[:8] + b"\x00"
        + struct.pack("<H", caps & 0xFFFF) + bytes([45]) + struct.pack("<H", 0x0002)
        + struct.pack("<H", caps >> 16) + bytes([21]) + b"\x00" * 10
        + seed[8:] + b"\x00" + b"mysql_native_password\x00"
    )


def _recv_packet(conn) -> tuple[int, bytes]:
    """Lê um pacote MySQL byte a byte contado: nada do que vem depois sai do socket."""
    def exactly(n: int) -> bytes:
        data = b""
        while len(data) < n:
            chunk = conn.recv(n - len(data))
            if not chunk:
                raise ConnectionError("cliente fechou")
            data += chunk
        return data
    head = exactly(4)
    return head[3], exactly(head[0] | head[1] << 8 | head[2] << 16)


def _send_packet(conn, seq: int, payload: bytes) -> None:
    n = len(payload)
    conn.sendall(bytes([n & 0xFF, (n >> 8) & 0xFF, (n >> 16) & 0xFF, seq & 0xFF]) + payload)


def _mysql_connect(pki, mode, ca="", *, caps=mysql_proxy.SERVER_CAPS | mysql_proxy.CLIENT_SSL):
    """Servidor falso em socket bloqueante, numa thread: ele lê exatamente o pedido de TLS e deixa
    o ClientHello no socket. Com streams do asyncio, o ClientHello podia cair no buffer de leitura
    antes de o servidor subir TLS, e o handshake travava (visto no Python 3.12)."""
    seen = {}
    listener = socket.create_server(("127.0.0.1", 0))
    listener.settimeout(5)

    def serve():
        try:
            conn, _ = listener.accept()
        except OSError:
            return
        conn.settimeout(5)
        try:
            _send_packet(conn, 0, _mysql_handshake(caps))
            seq, first = _recv_packet(conn)
            seen["first"] = (seq, first)
            if len(first) == 32:  # pedido de TLS: só capacidades, sem usuário nem senha
                conn = pki["server_ctx"].wrap_socket(conn, server_side=True)
                seq, first = _recv_packet(conn)
                seen["login"] = (seq, first)
            _send_packet(conn, seq + 1, b"\x00\x00\x00\x00\x00")
        except (ssl.SSLError, OSError):
            seen["tls_falhou"] = True
        finally:
            conn.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()

    async def go():
        cfg = mysql_proxy.UpstreamConfig("localhost", listener.getsockname()[1], "ana", "p", "app",
                                         tls_mode=mode, tls_ca=ca)
        _reader, writer = await asyncio.wait_for(mysql_proxy.connect_upstream(cfg), 5)
        cifrada = writer.get_extra_info("ssl_object") is not None
        writer.close()
        return cifrada

    try:
        cifrada = _run(go())
    finally:
        thread.join(6)
        listener.close()
    return cifrada, seen


def test_mysql_require_pede_tls_antes_de_mandar_o_usuario(pki):
    cifrada, seen = _mysql_connect(pki, "require")
    seq, pedido = seen["first"]
    assert cifrada and seq == 1 and len(pedido) == 32 and b"ana" not in pedido
    assert struct.unpack("<I", pedido[:4])[0] & mysql_proxy.CLIENT_SSL
    seq, login = seen["login"]
    assert seq == 2 and b"ana\x00" in login


def test_mysql_verify_full_com_a_ca_certa_e_com_a_errada(pki):
    assert _mysql_connect(pki, "verify-full", pki["ca"])[0]
    with pytest.raises(ssl.SSLCertVerificationError):
        _mysql_connect(pki, "verify-full", pki["outra_ca"])


def test_mysql_banco_sem_tls_nao_recua_para_texto_puro(pki):
    with pytest.raises(mysql_proxy.ProtocolError, match="exige TLS"):
        _mysql_connect(pki, "require", caps=mysql_proxy.SERVER_CAPS)


def test_mysql_sem_tls_segue_como_antes(pki):
    cifrada, seen = _mysql_connect(pki, "disable")
    assert not cifrada and "login" not in seen and b"ana\x00" in seen["first"][1]
