"""Gateway HTTP do BigQuery para a app gerada (change bigquery-credential-out-of-app, D1-D3, D7).

O sidecar sobe um gateway por conexão BigQuery, em `127.0.0.1:<app_port>`. A app fala com ele
como se fosse `https://bigquery.googleapis.com`, sem credencial nenhuma: o gateway repassa
método, caminho, query e corpo, troca o cabeçalho `Authorization` pelo token gerado a partir da
Service Account da conexão e devolve a resposta em streaming. A chave da Service Account só
existe no env deste sidecar.

- Só passam caminhos da API REST v2 do BigQuery (incluindo upload) do projeto da conexão; o resto
  recebe 403 no formato de erro da API, sem chamar ninguém (D3).
- O escopo do token segue o modo da conexão: `bigquery.readonly` em `read_only`, `bigquery` em
  `read_write` (D2). Quem recusa a escrita da app em `read_only` é o próprio Google.
- O gate vale aqui também: o SQL de `jobs.query` e `jobs.insert` é classificado no dialeto do
  BigQuery, e o que a API REST faz sem SQL (jobs de carga, cópia e exportação, criar, alterar ou
  excluir dataset, tabela, rotina ou modelo) conta como bloqueado. Em `enforce` o pedido recebe
  403 sem chegar ao Google; em sombra passa e fica auditado.
- Com `BIGQUERY_EMULATOR_HOST` no env (só em teste), o upstream vira o emulador e nenhum token é
  enviado (D7).
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import datetime
import gzip
import json
import os
import re
from urllib.parse import parse_qs, unquote, urlparse

import gate_policy
import portal_gate

DEFAULT_UPSTREAM = "https://bigquery.googleapis.com"
READONLY_SCOPES = ["https://www.googleapis.com/auth/bigquery.readonly"]
FULL_SCOPES = ["https://www.googleapis.com/auth/bigquery"]
REFRESH_MARGIN = datetime.timedelta(minutes=5)

_ALLOWED_PREFIXES = ("/bigquery/v2/projects/", "/upload/bigquery/v2/projects/")
# cabeçalhos que não atravessam o gateway; o Authorization da app é sempre descartado
_HOP_BY_HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer",
    "transfer-encoding", "upgrade",
}
_DROP_REQUEST = _HOP_BY_HOP | {"host", "authorization", "content-length"}


def log(*args) -> None:
    print("[bq-gateway]", *args, flush=True)


def scopes_for(mode: str | None) -> list[str]:
    """Escopo completo só em `read_write`; qualquer outro modo fica somente-leitura."""
    return FULL_SCOPES if mode == "read_write" else READONLY_SCOPES


def parse_dsn(dsn: str) -> tuple[str, dict]:
    """(project, service account info) de `bigquery://<project>/<dataset>?credentials_base64=...`."""
    p = urlparse(dsn)
    project = unquote(p.netloc)
    b64 = parse_qs(p.query).get("credentials_base64", [""])[0]
    info = json.loads(base64.urlsafe_b64decode(b64 + "==").decode()) if b64 else {}
    return project, info


def check_path(path: str, project: str) -> str | None:
    """None se o caminho pode ser repassado; senão, o motivo da recusa.

    A comparação é feita sobre o caminho decodificado, e qualquer `.`/`..`, barra dupla ou
    contrabarra recusa — `%2F..%2F` não escapa do projeto."""
    decoded = unquote(path.split("?", 1)[0])
    if "\\" in decoded or "//" in decoded or any(s in (".", "..") for s in decoded.split("/")):
        return "caminho inválido"
    for prefix in _ALLOWED_PREFIXES:
        if decoded.startswith(prefix):
            if decoded[len(prefix):].split("/", 1)[0] == project:
                return None
            return f"o gateway só alcança o projeto {project}"
    return "o gateway só repassa a API REST do BigQuery"


_READ_METHODS = {"GET", "HEAD", "OPTIONS"}
# POSTs que não mudam dados nem estrutura: cancelar ou apagar o registro de um job, ler política
_HARMLESS_POST_RE = re.compile(r"^/jobs/[^/]+/(cancel|delete)$|:(getIamPolicy|testIamPermissions)$")
_INSERT_ALL_RE = re.compile(r"^/datasets/[^/]+/tables/[^/]+/insertAll$")
_JOB_KINDS = {"load": "carga", "copy": "cópia", "extract": "exportação"}


def inspect_request(method: str, path: str, project: str, body: bytes, encoding: str = "") -> tuple[str, str, str]:
    """O que o gate tem a dizer de um pedido já aceito por `check_path`.

    Devolve `(tipo, texto, motivo)`: `("pass", "", "")` para leitura e para escrita de linhas
    sem SQL (`insertAll`); `("sql", <consulta>, "")` quando há SQL a classificar; e
    `("blocked", <descrição>, <motivo>)` para o que a API faz sem SQL e o gate trata como DDL
    ou movimentação em massa, e para corpo que não dá para ler."""
    method = method.upper()
    if method in _READ_METHODS:
        return "pass", "", ""
    decoded = unquote(path.split("?", 1)[0])
    label = f"API REST do BigQuery: {method} {decoded}"
    if decoded.startswith("/upload/"):
        return "blocked", label, "carga de arquivo pela API é bloqueada pelo gate"
    rest = decoded[len(_ALLOWED_PREFIXES[0]) + len(project):].rstrip("/")
    if method == "POST" and (_HARMLESS_POST_RE.search(rest) or _INSERT_ALL_RE.match(rest)):
        return "pass", "", ""
    if method == "DELETE" and re.match(r"^/jobs/[^/]+$", rest):
        return "pass", "", ""
    if method == "POST" and rest in ("/queries", "/jobs"):
        try:
            raw = gzip.decompress(body) if encoding.lower() == "gzip" else body
            doc = json.loads(raw.decode("utf-8"))
            if not isinstance(doc, dict):
                raise ValueError("corpo não é um objeto")
        except (ValueError, OSError, EOFError):
            return "blocked", label, "corpo do pedido não interpretado pelo gate"
        if rest == "/queries":
            query = doc.get("query")
            return ("sql", query, "") if isinstance(query, str) and query.strip() else (
                "blocked", label, "consulta ausente no pedido")
        config = doc.get("configuration") if isinstance(doc.get("configuration"), dict) else {}
        for key, name in _JOB_KINDS.items():
            if key in config:
                return "blocked", f"{label} (job de {name})", f"job de {name} é bloqueado pelo gate"
        job_query = config.get("query") if isinstance(config.get("query"), dict) else {}
        query = job_query.get("query")
        if not isinstance(query, str) or not query.strip():
            return "blocked", label, "job sem consulta reconhecida pelo gate"
        if job_query.get("destinationTable") and str(job_query.get("writeDisposition", "")).upper() == "WRITE_TRUNCATE":
            return "blocked", f"{label} (WRITE_TRUNCATE)", "consulta que sobrescreve a tabela de destino é bloqueada pelo gate"
        return "sql", query, ""
    return "blocked", label, "criar, alterar ou excluir recursos pela API é bloqueado pelo gate (DDL)"


def _utcnow_like(expiry: datetime.datetime) -> datetime.datetime:
    # o google-auth guarda `expiry` como UTC ingênuo; aceita também com fuso
    now = datetime.datetime.now(datetime.timezone.utc)
    return now.replace(tzinfo=None) if expiry.tzinfo is None else now


class TokenSource:
    """Token OAuth da Service Account, renovado sob lock quando faltam menos de 5 min (D2).

    O refresh do google-auth é síncrono: roda numa thread pra não travar os outros listeners."""

    def __init__(self, credentials, request_factory=None):
        self._creds = credentials
        self._lock = asyncio.Lock()
        self._request_factory = request_factory or _default_request

    def _fresh(self) -> bool:
        c = self._creds
        if not c.token or c.expiry is None:
            return False
        return c.expiry - _utcnow_like(c.expiry) > REFRESH_MARGIN

    async def token(self) -> str:
        if not self._fresh():
            async with self._lock:
                if not self._fresh():
                    await asyncio.to_thread(self._creds.refresh, self._request_factory())
        return self._creds.token


def _default_request():
    import google.auth.transport.requests

    return google.auth.transport.requests.Request()


class Gateway:
    """App ASGI que repassa a API REST do BigQuery para o upstream."""

    def __init__(self, project: str, token_source: TokenSource | None, upstream: str = DEFAULT_UPSTREAM,
                 client=None, name: str = "", gate_ctx: portal_gate.GateContext | None = None,
                 gate_mode: str = "shadow"):
        import httpx

        self.project = project
        self.name = name or project
        self._token_source = token_source
        self._upstream = upstream.rstrip("/")
        self._gate_ctx = gate_ctx
        self._gate_mode = gate_mode
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=15.0))

    async def _gate(self, method: str, path: str, body: bytes, encoding: str) -> str | None:
        return await _gate_request(self._gate_ctx, self._gate_mode, method, path, self.project, body,
                                   encoding, self.name)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            while True:
                msg = await receive()
                if msg["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif msg["type"] == "lifespan.shutdown":
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        if scope["type"] != "http":
            return
        import httpx

        path = (scope.get("raw_path") or scope["path"].encode()).decode("latin-1")
        method = scope["method"]
        reason = check_path(path, self.project)
        if reason is not None:
            log(f"conexão {self.name}: recusado {method} {path.split('?', 1)[0]} ({reason})")
            await _send_error(send, 403, "PERMISSION_DENIED", f"AIDB: {reason}")
            return

        body = bytearray()
        more = True
        while more:
            msg = await receive()
            if msg["type"] == "http.disconnect":
                return
            body += msg.get("body", b"")
            more = msg.get("more_body", False)

        if self._gate_ctx is not None:
            encoding = next((v.decode("latin-1") for k, v in scope["headers"] if k.lower() == b"content-encoding"), "")
            refusal = await self._gate(method, path, bytes(body), encoding)
            if refusal is not None:
                await _send_error(send, 403, "PERMISSION_DENIED", f"AIDB: {refusal}")
                return

        headers = [(k, v) for k, v in scope["headers"] if k.decode("latin-1").lower() not in _DROP_REQUEST]
        if self._token_source is not None:
            try:
                token = await self._token_source.token()
            except Exception as exc:  # noqa: BLE001 — chave inválida/revogada, sem rede até o OAuth
                log(f"conexão {self.name}: falha ao obter token: {exc.__class__.__name__}")
                await _send_error(send, 502, "UNAVAILABLE", "AIDB: não foi possível autorizar a conexão")
                return
            headers.append((b"authorization", f"Bearer {token}".encode()))
        query = scope.get("query_string", b"").decode("latin-1")
        url = self._upstream + path + (f"?{query}" if query else "")

        try:
            request = self._client.build_request(method, url, headers=headers, content=bytes(body))
            response = await self._client.send(request, stream=True)
        except httpx.HTTPError as exc:
            log(f"conexão {self.name}: upstream indisponível: {exc.__class__.__name__}")
            await _send_error(send, 502, "UNAVAILABLE", "AIDB: BigQuery indisponível")
            return
        try:
            out_headers = [(k, v) for k, v in response.headers.raw if k.decode("latin-1").lower() not in _HOP_BY_HOP]
            await send({"type": "http.response.start", "status": response.status_code, "headers": out_headers})
            async for chunk in response.aiter_raw():
                await send({"type": "http.response.body", "body": chunk, "more_body": True})
            await send({"type": "http.response.body", "body": b"", "more_body": False})
        finally:
            await response.aclose()


async def _gate_request(ctx, gate_mode: str, method: str, path: str, project: str, body: bytes,
                        encoding: str, name: str) -> str | None:
    """Aplica o gate a um pedido; devolve o motivo da recusa, ou None se ele segue."""
    kind, text, reason = inspect_request(method, path, project, body, encoding)
    if kind == "pass":
        return None
    if kind == "sql":
        decision = gate_policy.decide(ctx, text, gate_mode)
    elif gate_mode == "enforce":
        decision = gate_policy.Decision("refuse", "bloqueada", reason)
    else:
        decision = gate_policy.Decision("shadow", "bloqueada", reason)
    if decision.action == "pass":
        return None
    if decision.action == "refuse":
        log(f"conexão {name}: {decision.label.upper()}: {text} - {decision.reason}")
        await portal_gate.audit_shadow(ctx, text, log=log, enforced=True)
        return decision.reason
    released = decision.action == "release"
    log(f"conexão {name}: {'LIBERADA' if released else 'SOMBRA'} ({decision.label}): {text} - {decision.reason}")
    await portal_gate.audit_shadow(ctx, text, log=log, released=released)
    return None


async def _send_error(send, code: int, status: str, message: str) -> None:
    payload = json.dumps({"error": {"code": code, "message": message, "status": status,
                                    "errors": [{"message": message, "reason": "accessDenied"}]}}).encode()
    await send({"type": "http.response.start", "status": code,
                "headers": [(b"content-type", b"application/json; charset=utf-8"),
                            (b"content-length", str(len(payload)).encode())]})
    await send({"type": "http.response.body", "body": payload})


def from_connection(conn: dict, env=None, gate_ctx: portal_gate.GateContext | None = None,
                    gate_mode: str = "shadow") -> Gateway:
    """Gateway de uma entrada do manifesto do sidecar."""
    env = os.environ if env is None else env
    project, info = parse_dsn(conn["dsn"])
    emulator = env.get("BIGQUERY_EMULATOR_HOST")
    if emulator:
        return Gateway(project, None, upstream=emulator, name=conn["name"], gate_ctx=gate_ctx, gate_mode=gate_mode)
    from google.oauth2 import service_account

    creds = service_account.Credentials.from_service_account_info(info, scopes=scopes_for(conn.get("mode")))
    return Gateway(project, TokenSource(creds), name=conn["name"], gate_ctx=gate_ctx, gate_mode=gate_mode)


async def serve(host: str, port: int, gateway: Gateway) -> None:
    import uvicorn

    class _Server(uvicorn.Server):
        # vários servidores no mesmo loop: nenhum toma conta dos sinais do processo
        def capture_signals(self):
            return contextlib.nullcontext()

    config = uvicorn.Config(gateway, host=host, port=port, lifespan="off", log_level="warning",
                            access_log=False, proxy_headers=False, server_header=False)
    log(f"conexão {gateway.name}: gateway do BigQuery em {host}:{port}")
    await _Server(config).serve()
