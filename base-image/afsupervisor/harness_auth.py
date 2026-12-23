"""Autenticação da API do agente dentro do container (change authenticate-agent-harness-api).

O portal gera um token de serviço por sistema e fica com ele. O container recebe só o resumo
SHA-256 do token, em `AIDB_HARNESS_TOKEN_SHA256` (change keep-harness-token-out-of-container):
basta para conferir quem apresenta o token e não serve para apresentá-lo, então a env do container,
que todo processo criado por `exec` herda, não carrega credencial nenhuma da API do agente.
Este módulo tem as peças que o supervisor usa para exigir o token:

- `normalize_digest` e `bearer_matches`: leitura do resumo e conferência em tempo constante;
- `set_non_dumpable`: tira do `/proc` o ambiente e a memória do processo que guarda a senha
  interna do agente;
- `start_proxy`: proxy HTTP autenticador, servido em threads do próprio supervisor na porta do
  harness, para agentes que não conferem o token eles mesmos (perfil com
  `harness_auth: "supervisor-proxy"`). Confere `Authorization: Bearer <token>` contra o resumo
  e repassa ao agente, que escuta só em loopback, trocando a credencial pela senha interna do boot.

Só biblioteca padrão: roda no PID 1 da imagem base.
"""

import base64
import ctypes
import hashlib
import hmac
import http.client
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Precisa bater com `harness_auth.TOKEN_DIGEST_ENV` do portal e com o shim do claude-code.
TOKEN_DIGEST_ENV = "AIDB_HARNESS_TOKEN_SHA256"
_DIGEST_HEX_CHARS = 64

_PR_SET_DUMPABLE = 4

# Cabeçalhos que valem só para um salto (RFC 9110 §7.6.1) — nunca repassados. `authorization`
# entra na lista do lado do pedido: o token do portal não segue para o agente.
_HOP_BY_HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "proxy-connection",
    "te", "trailer", "transfer-encoding", "upgrade",
}
_BACKEND_CONNECT_TIMEOUT = 10.0
_CHUNK = 65536


def set_non_dumpable() -> bool:
    """`prctl(PR_SET_DUMPABLE, 0)` no processo atual: `/proc/<pid>/environ` (e `mem`, `fd`) deixa
    de ser legível por outros processos do mesmo uid sem privilégio. É o que impede a app gerada e
    o agente de lerem o token no ambiente inicial de quem o guarda. Devolve False se o kernel
    recusar (o chamador registra; não é motivo para não subir)."""
    try:
        return ctypes.CDLL(None, use_errno=True).prctl(_PR_SET_DUMPABLE, 0, 0, 0, 0) == 0
    except (OSError, AttributeError):
        return False


def normalize_digest(value: str | None) -> str:
    """Resumo SHA-256 do token como o portal o entrega (64 dígitos hexadecimais), em minúsculas;
    string vazia se faltar ou estiver malformado. Malformado conta como ausente: quem chama falha
    fechado em vez de subir uma API que nenhum token abriria (ou que um valor truncado abriria)."""
    digest = (value or "").strip().lower()
    if len(digest) != _DIGEST_HEX_CHARS or any(c not in "0123456789abcdef" for c in digest):
        return ""
    return digest


def bearer_matches(header: str | None, token_digest: str) -> bool:
    """`header` é `Bearer <token>` e o SHA-256 do token é `token_digest`? Comparação em tempo
    constante; resumo vazio nunca casa (um supervisor sem resumo não pode aceitar ninguém).

    SHA-256 simples, sem sal nem derivação lenta: o token tem 256 bits aleatórios, não há
    dicionário a tentar contra o resumo."""
    supplied = ""
    if header and header[:7].lower() == "bearer ":
        supplied = header[7:].strip()
    supplied_digest = hashlib.sha256(supplied.encode()).hexdigest()
    return bool(token_digest) and hmac.compare_digest(supplied_digest.encode(), token_digest.encode())


def basic_header(username: str, password: str) -> str:
    return "Basic " + base64.b64encode(f"{username}:{password}".encode()).decode()


class _ProxyHandler(BaseHTTPRequestHandler):
    # HTTP/1.0 na resposta: sem `Content-Length` o corpo termina no fechamento da conexão, que é
    # como o fluxo de eventos (SSE) e as respostas em pedaços do agente são repassados sem este
    # proxy precisar recodificar `chunked`.
    protocol_version = "HTTP/1.0"
    # Prazo das operações no socket do CLIENTE (ler o pedido, escrever a resposta): quem conecta
    # e não manda nada não segura uma thread do supervisor para sempre. Não limita a duração de
    # um stream: a espera longa é na leitura do agente, que é outro socket.
    timeout = 30
    token_digest: str
    backend_port: int
    backend_authorization: str

    def log_message(self, fmt, *args):  # nada no log por pedido (nunca cabeçalhos)
        pass

    def _reply(self, status: int, message: str, extra: dict | None = None) -> None:
        body = json.dumps({"error": message}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _handle(self) -> None:
        self.close_connection = True
        if not bearer_matches(self.headers.get("Authorization"), self.token_digest):
            self._reply(401, "token do harness ausente ou inválido", {"WWW-Authenticate": "Bearer"})
            return
        if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
            self._reply(411, "corpo em chunked não suportado; envie Content-Length")
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._reply(400, "Content-Length inválido")
            return
        body = self.rfile.read(length) if length > 0 else None

        headers = {
            k: v for k, v in self.headers.items()
            if k.lower() not in _HOP_BY_HOP and k.lower() not in ("authorization", "host", "content-length")
        }
        headers["Authorization"] = self.backend_authorization
        headers["Host"] = f"127.0.0.1:{self.backend_port}"
        headers["Connection"] = "close"
        if body is not None:
            headers["Content-Length"] = str(len(body))

        conn = http.client.HTTPConnection("127.0.0.1", self.backend_port, timeout=_BACKEND_CONNECT_TIMEOUT)
        try:
            try:
                conn.connect()
                # sem prazo depois de conectado: o fluxo de eventos e o endpoint de comando do
                # agente ficam abertos pelo tempo da execução
                conn.sock.settimeout(None)
                conn.request(self.command, self.path, body=body, headers=headers)
                resp = conn.getresponse()
            except (OSError, http.client.HTTPException) as exc:
                self._reply(502, f"agente indisponível: {type(exc).__name__}")
                return
            self.send_response(resp.status, resp.reason)
            for key, value in resp.getheaders():
                # www-authenticate: um 401 do agente (senha interna divergente) não deve pedir
                # Basic ao cliente, que só conhece o Bearer
                if key.lower() in _HOP_BY_HOP or key.lower() == "www-authenticate":
                    continue
                self.send_header(key, value)
            self.end_headers()
            if self.command == "HEAD":
                return
            while True:
                chunk = resp.read1(_CHUNK)
                if not chunk:
                    break
                self.wfile.write(chunk)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, http.client.HTTPException):
            pass  # cliente foi embora (ex.: portal encerrou o stream) ou o agente caiu no meio
        finally:
            conn.close()

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = _handle


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def start_proxy(token_digest: str, listen_port: int, backend_port: int, backend_password: str,
                backend_username: str = "opencode", listen_host: str = "0.0.0.0") -> ThreadingHTTPServer:
    """Sobe o proxy em threads daemon e devolve o servidor (`server_address`, `shutdown()`).

    `token_digest` é o SHA-256 do token do sistema (`normalize_digest`). Vazio é recusado aqui:
    um proxy sem resumo não aceitaria ninguém, mas quem chama deve ter falhado antes, sem subir
    o agente."""
    if not token_digest:
        raise ValueError("proxy do harness sem o resumo do token")
    handler = type("BoundProxyHandler", (_ProxyHandler,), {
        "token_digest": token_digest,
        "backend_port": backend_port,
        "backend_authorization": basic_header(backend_username, backend_password),
    })
    server = _Server((listen_host, listen_port), handler)
    threading.Thread(target=server.serve_forever, name="harness-auth-proxy", daemon=True).start()
    print(f"[afsupervisor] proxy autenticador do harness em {listen_host}:{server.server_address[1]} "
          f"-> 127.0.0.1:{backend_port}", file=sys.stderr)
    return server
