"""TLS entre o proxy e o banco (pentest A-16).

O modo vem no DSN que o portal entrega, nos parâmetros `sslmode` e `sslrootcert_b64`:

- sem `sslmode`, ou `disable`: sem TLS, como sempre foi;
- `require`: TLS obrigatório, sem conferir o certificado (protege de quem só escuta a rede);
- `verify-full`: TLS obrigatório, com o certificado conferido pela CA informada (ou pelas CAs do
  sistema, sem CA própria) e pelo nome do host.

Nunca há recuo para texto puro: se o modo pede TLS e o banco não oferece, a conexão falha.
"""

import base64
import ssl
from urllib.parse import parse_qs

MODES = ("disable", "require", "verify-full")


def from_query(query: str) -> tuple[str, str]:
    """(modo, CA em PEM) lidos da query do DSN. Modo desconhecido é erro, não vira `disable`."""
    params = parse_qs(query or "")
    mode = (params.get("sslmode") or ["disable"])[0]
    if mode not in MODES:
        raise ValueError(f"sslmode não suportado no DSN: {mode!r}")
    raw = (params.get("sslrootcert_b64") or [""])[0]
    ca = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode() if raw else ""
    return mode, ca


def context(mode: str, ca_pem: str = "") -> ssl.SSLContext | None:
    """Contexto TLS do modo, ou None quando a conexão é sem TLS."""
    if mode == "disable":
        return None
    if mode == "require":
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    elif mode == "verify-full":
        ctx = ssl.create_default_context(cadata=ca_pem or None)
        # Cadeia e nome continuam conferidos. Só sai a checagem estrita de extensões que o Python
        # 3.13 passou a ligar: CAs internas feitas à mão costumam não ter "key usage", e o libpq
        # e os clientes MySQL as aceitam.
        ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    else:
        raise ValueError(f"sslmode não suportado: {mode!r}")
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


async def upgrade(reader, writer, ctx: ssl.SSLContext, host: str) -> None:
    """Sobe TLS numa conexão já aberta. Bytes que chegaram antes do handshake são recusados:
    viriam de quem está no meio do caminho, e seriam lidos como se fossem do banco."""
    if getattr(reader, "_buffer", b""):
        raise ConnectionError("dados recebidos antes do handshake TLS")
    await writer.start_tls(ctx, server_hostname=host)
