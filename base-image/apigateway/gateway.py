"""Gateway de saída para segredos externos (change gateway-de-segredos-externos, D3-D9).

Um processo por sistema, no sidecar `<slug>-apigw` (`network_mode: container:<id>` do sistema).
Escuta só em loopback; a app chama `http://127.0.0.1:<porta>/<alias>/<caminho>` e o gateway:

1. confere a configuração no estado buscado no portal (`state.py`) e acha a rota do alias;
2. monta a URL presa ao destino cadastrado (host, porta e prefixo; sem `..`, sem trocar de host);
3. obtém a credencial, descarta cabeçalhos hop-by-hop e o de autenticação vindo da app, acrescenta
   o do segredo e chama o destino por HTTPS com o certificado verificado, sem seguir redirecionamentos.
   `http` e rede privada só nas rotas que o portal marca como internas (change gateway-no-kubernetes);
4. devolve a resposta em fluxo, sem acumular o corpo, e cancela a chamada se a app desconectar;
5. registra a chamada (método, caminho sem query, status, tamanhos, duração), nunca corpo,
   cabeçalhos nem o valor.

O valor do segredo nunca aparece em log, erro ou registro; se o destino o ecoar num cabeçalho, o
cabeçalho é descartado, e se o ecoar no corpo, a resposta é interrompida.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import socket
import ssl
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit

import httpx

from portal import PortalClient, PortalDenied, PortalUnavailable
from state import CredentialUnavailable, PortalState, RouteConfig

HOP_BY_HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "proxy-connection", "te",
    "trailer", "transfer-encoding", "upgrade",
}
MAX_HEAD_BYTES = 64 * 1024
MAX_BODY_BYTES = 20 * 1024 * 1024
DEFAULT_PORTS = {"http": 80, "https": 443}
CONNECT_TIMEOUT = 10.0
IDLE_TIMEOUT = 300.0
_REASONS = {200: "OK", 400: "Bad Request", 404: "Not Found", 405: "Method Not Allowed", 413: "Payload Too Large",
            429: "Too Many Requests", 431: "Request Header Fields Too Large", 502: "Bad Gateway",
            503: "Service Unavailable", 504: "Gateway Timeout"}


class GatewayError(Exception):
    """Recusa com status, mensagem para a app e desfecho para o registro."""

    def __init__(self, status: int, message: str, outcome: str, headers: dict[str, str] | None = None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.outcome = outcome
        self.headers = headers or {}


@dataclass(frozen=True)
class Route:
    alias: str
    secret_name: str
    base_url: str
    header_name: str
    header_prefix: str
    max_rpm: int
    internal: bool = False  # destino interno declarado por quem instala; quem decide é o portal
    scheme: str = field(init=False)
    host: str = field(init=False)
    port: int = field(init=False)
    prefix: str = field(init=False)

    def __post_init__(self) -> None:
        parts = urlsplit(self.base_url)
        # o host vai no cabeçalho `Host`, que só leva ASCII
        if (parts.scheme not in DEFAULT_PORTS or not parts.hostname or not parts.hostname.isascii()
                or parts.port == 0):
            raise ValueError(f"destino inválido para o alias {self.alias}")
        object.__setattr__(self, "scheme", parts.scheme)
        object.__setattr__(self, "host", parts.hostname)
        object.__setattr__(self, "port", parts.port or DEFAULT_PORTS[parts.scheme])
        object.__setattr__(self, "prefix", parts.path.rstrip("/"))
        try:
            httpx.URL(f"{self.origin}{self.prefix}")
        except httpx.InvalidURL:
            raise ValueError(f"destino inválido para o alias {self.alias}") from None

    @classmethod
    def from_config(cls, config: RouteConfig) -> "Route":
        return cls(config.alias, config.secret_name, config.base_url, config.header_name, config.header_prefix,
                   config.max_rpm, config.internal)

    @property
    def netloc(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return host if self.port == DEFAULT_PORTS[self.scheme] else f"{host}:{self.port}"

    @property
    def origin(self) -> str:
        return f"{self.scheme}://{self.netloc}"


def secret_markers(value: str, prefix: str) -> list[bytes]:
    """Trechos que identificam a credencial na resposta: o valor, o cabeçalho inteiro e o fim do
    cabeçalho depois do último espaço (o esquema pode ter sido cadastrado junto do valor)."""
    header = prefix + value
    return [c.encode() for c in {value, header, header.split(" ")[-1]} if len(c) >= 8]


def build_target(route: Route, rest: str, query: str) -> str:
    """URL final presa ao destino: `rest` é o caminho depois do alias ('' ou '/...')."""
    if any(ch in rest for ch in ("\\", "\r", "\n", "\t", " ", "#")):
        raise GatewayError(400, "caminho inválido", "bad_request")
    for segment in rest.split("/"):
        decoded = unquote(segment)
        if decoded in (".", "..") or "/" in decoded or "\\" in decoded:
            raise GatewayError(400, "caminho inválido", "bad_request")
    path = (route.prefix + rest) or "/"
    url = f"{route.origin}{path}" + (f"?{query}" if query else "")
    parts = urlsplit(url)
    if (parts.scheme != route.scheme or parts.hostname != route.host
            or (parts.port or DEFAULT_PORTS[route.scheme]) != route.port or not parts.path.startswith(route.prefix)):
        raise GatewayError(400, "caminho inválido", "bad_request")
    return url


class TokenBucket:
    """Limite por minuto (D7): capacidade e reposição de `rpm` fichas por minuto."""

    def __init__(self, rpm: int, clock: Callable[[], float] = time.monotonic):
        self.rpm = rpm
        self.capacity = float(max(1, rpm))
        self.tokens = self.capacity
        self.rate = self.capacity / 60.0
        self.clock = clock
        self.last = clock()

    def _refill(self) -> None:
        now = self.clock()
        self.tokens = min(self.capacity, self.tokens + (now - self.last) * self.rate)
        self.last = now

    def resize(self, rpm: int) -> None:
        """Limite novo sem devolver fichas; o tempo já passado conta pela reposição anterior, e o que
        passar da capacidade nova cai no próximo `take`."""
        self._refill()
        self.rpm = rpm
        self.capacity = float(max(1, rpm))
        self.rate = self.capacity / 60.0

    def take(self) -> float | None:
        """None quando há ficha; senão, segundos até a próxima."""
        self._refill()
        if self.tokens >= 1:
            self.tokens -= 1
            return None
        return (1 - self.tokens) / self.rate


# Metadados de nuvem em faixas privadas comuns: AWS por IPv6 e Alibaba Cloud. As três listas abaixo e
# `_ip_readings` têm cópia no portal (`internal_destinations`).
_METADATA_IPS = {ipaddress.ip_address("fd00:ec2::254"), ipaddress.ip_address("100.100.100.200")}
# Faixas IPv6 que trazem um IPv4 dentro, com os bits à direita dele: mapeado, NAT64, 6to4 e o antigo `::a.b.c.d`
_IPV4_CARRIERS = tuple((ipaddress.ip_network(network), shift) for network, shift in (
    ("::ffff:0:0/96", 0), ("64:ff9b::/96", 0), ("2002::/16", 80), ("::/96", 0)))
# NAT64 local (RFC 8215): a posição do IPv4 embutido varia com a rede, e não há como conferi-lo
_LOCAL_NAT64 = ipaddress.ip_network("64:ff9b:1::/48")


def _ip_readings(ip: ipaddress._BaseAddress) -> list[ipaddress._BaseAddress]:
    """O endereço sem a zona (`%eth0`) e, se houver, o IPv4 embutido nele: a conexão pode acabar em
    qualquer um dos dois."""
    if ip.version == 4:
        return [ip]
    ip = ipaddress.IPv6Address(int(ip))
    return [ip, *(ipaddress.IPv4Address(int(ip) >> shift & 0xFFFFFFFF)
                  for network, shift in _IPV4_CARRIERS if ip in network)]


def _ip_blocked(ip: ipaddress._BaseAddress, allow_private: bool) -> bool:
    return any(
        reading.is_loopback or reading.is_unspecified or reading.is_multicast or reading.is_link_local
        or reading in _METADATA_IPS or reading in _LOCAL_NAT64 or not (allow_private or reading.is_global)
        for reading in _ip_readings(ip))


async def check_destination(host: str, port: int, allow_private: bool) -> str | None:
    """Confere o IP resolvido a cada chamada (D4): um DNS que passe a apontar para dentro não vira
    ponte para a rede interna.

    Devolve o IP conferido, e é nele que o gateway conecta. Se o cliente HTTP resolvesse o nome de
    novo, um DNS que respondesse outra coisa na segunda consulta escapava da checagem (pentest
    A-15)."""
    try:
        ips = [ipaddress.ip_address(host)]
    except ValueError:
        loop = asyncio.get_running_loop()
        try:
            infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except (OSError, UnicodeError):  # UnicodeError: nome que não cabe no DNS, como `a..b`
            raise GatewayError(502, "o destino não pôde ser resolvido", "upstream_failure") from None
        ips = [ipaddress.ip_address(info[4][0]) for info in infos]
    if not ips or any(_ip_blocked(ip, allow_private) for ip in ips):
        raise GatewayError(502, "o destino resolve para um endereço não permitido", "blocked_destination")
    return str(ips[0])


def make_ssl_context(extra_ca_pem: str = "") -> ssl.SSLContext:
    import certifi

    context = ssl.create_default_context(cafile=certifi.where())
    if extra_ca_pem.strip():
        context.load_verify_locations(cadata=extra_ca_pem)
    return context


Recorder = Callable[[dict], None]
DestinationCheck = Callable[[str, int, bool], Awaitable["str | None"]]


def pin_target(url: str, host: str, ip: str | None) -> tuple[str, dict]:
    """URL apontando para o IP já conferido e as extensões que mantêm o TLS preso ao nome: o
    certificado continua sendo validado contra `host`, não contra o IP. Em `http` não há TLS a prender."""
    if not ip or ip == host:
        return url, {}
    parts = urlsplit(url)
    literal = f"[{ip}]" if ":" in ip else ip
    netloc = literal if parts.port is None else f"{literal}:{parts.port}"
    return parts._replace(netloc=netloc).geturl(), {"sni_hostname": host} if parts.scheme == "https" else {}


class Gateway:
    def __init__(
        self,
        state: PortalState,
        *,
        allow_private: bool = False,
        ssl_context: ssl.SSLContext | None = None,
        recorder: Recorder | None = None,
        destination_check: DestinationCheck = check_destination,
        clock: Callable[[], float] = time.monotonic,
        connect_timeout: float = CONNECT_TIMEOUT,
        idle_timeout: float = IDLE_TIMEOUT,
        max_body: int = MAX_BODY_BYTES,
        log: Callable[..., None] = lambda *a: None,
    ):
        self.state = state
        self.buckets: dict[str, TokenBucket] = {}
        self._clock = clock
        self.allow_private = allow_private
        self.recorder = recorder or (lambda entry: None)
        self.destination_check = destination_check
        self.max_body = max_body
        self.log = log
        self._ssl_context = ssl_context or make_ssl_context()
        self._timeout = httpx.Timeout(connect=connect_timeout, read=idle_timeout, write=idle_timeout,
                                      pool=connect_timeout)
        self._clients: dict[str, httpx.AsyncClient] = {}

    def _client_for(self, route: Route) -> httpx.AsyncClient:
        """Um cliente por destino (esquema, nome e porta). A conexão é aberta no IP conferido, e o
        cliente guarda conexões por endereço: com um cliente só, dois nomes no mesmo IP dividiriam a
        conexão TLS validada para o primeiro, e o segredo de um iria ao servidor do outro."""
        client = self._clients.get(route.origin)
        if client is None:
            client = self._clients[route.origin] = httpx.AsyncClient(
                verify=self._ssl_context, follow_redirects=False, trust_env=False, timeout=self._timeout)
        return client

    async def aclose(self) -> None:
        for client in self._clients.values():
            await client.aclose()

    # -- protocolo -----------------------------------------------------------------------------

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        started = time.monotonic()
        entry = {"alias": "", "secret_name": "", "method": "", "path": "", "status": None, "outcome": "bad_request",
                 "request_bytes": 0, "response_bytes": 0}
        try:
            await self._serve(reader, writer, entry)
        except GatewayError as exc:
            entry["status"], entry["outcome"] = exc.status, exc.outcome
            await self._send_error(writer, exc)
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        except Exception as exc:  # noqa: BLE001 - nunca derrubar o gateway; nunca logar o valor
            self.log("erro inesperado:", type(exc).__name__)
            entry["outcome"] = entry["outcome"] if entry["outcome"] != "ok" else "upstream_failure"
        finally:
            entry["duration_ms"] = int((time.monotonic() - started) * 1000)
            if entry["method"]:
                self.recorder(entry)
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:  # noqa: BLE001
                pass

    async def _serve(self, reader, writer, entry: dict) -> None:
        method, target, headers = await self._read_head(reader)
        entry["method"] = method
        if not target.startswith("/"):
            raise GatewayError(400, "use o endereço local do gateway com caminho relativo", "bad_request")
        raw_path, _, query = target.partition("?")
        alias, slash, rest = raw_path.lstrip("/").partition("/")
        alias = alias.lower()
        entry["alias"] = alias
        entry["path"] = raw_path or "/"
        try:
            route, url, pinned_ip, value = await self._admit(alias, (slash + rest) if slash else "", query, entry)
        except CredentialUnavailable:
            raise self._no_credential() from None

        # Daqui até `build_request` não pode haver `await`: a rota foi conferida no fim de `_admit`, e
        # é isso que garante que a credencial só vai ao destino que a configuração cita (D5).
        upstream_headers, body = self._prepare_request(route, value, headers, reader, entry)
        target, extensions = pin_target(url, route.host, pinned_ip)
        upstream_headers.append(("host", route.netloc))  # o nome cadastrado, mesmo conectando no IP
        client = self._client_for(route)
        request = client.build_request(method, target, headers=upstream_headers, content=body,
                                       extensions=extensions)
        try:
            response = await client.send(request, stream=True)
        except httpx.TimeoutException:
            raise GatewayError(504, "o destino não respondeu a tempo", "upstream_failure") from None
        except httpx.HTTPError:
            raise GatewayError(502, "não foi possível falar com o destino", "upstream_failure") from None
        if response.status_code == 401:
            self.state.rejected(alias)
        try:
            await self._relay(route, secret_markers(value, route.header_prefix), method, response, reader, writer,
                              entry)
        finally:
            await response.aclose()

    @staticmethod
    def _no_credential() -> GatewayError:
        return GatewayError(503, "a credencial desta API não está disponível agora", "credential_unavailable")

    async def _admit(self, alias: str, rest: str, query: str, entry: dict) -> tuple[Route, str, str | None, str]:
        """Rota, URL, IP conferido e valor da credencial, todos da mesma configuração.

        A configuração pode mudar enquanto se confere o destino ou se busca a credencial. Nesse caso
        recomeça da rota, uma vez só e sem gastar outra ficha."""
        await self.state.refresh()
        for gone in self.buckets.keys() - self.state.routes.keys():
            del self.buckets[gone]
        for attempt in range(2):
            config = self.state.routes.get(alias)
            if config is None:
                raise GatewayError(404, "API externa não disponível neste sistema", "unavailable")
            entry["secret_name"] = config.secret_name
            try:
                route = Route.from_config(config)
            except ValueError:
                self.log("destino inválido na configuração do alias", alias)
                raise self._no_credential() from None
            url = build_target(route, rest, query)
            entry["path"] = urlsplit(url).path
            if not self.state.internet_enabled:
                raise GatewayError(503, "o acesso à internet deste sistema está desligado", "internet_off")
            if attempt == 0:
                self._take_token(route)
            if route.scheme != "https" and not route.internal:
                raise GatewayError(502, "destino sem HTTPS não permitido", "blocked_destination")
            pinned_ip = await self.destination_check(route.host, route.port, self.allow_private or route.internal)
            credential = await self.state.credential(alias)
            if self.state.routes.get(alias) == config and self.state.internet_enabled:
                return route, url, pinned_ip, credential.value
        raise self._no_credential()

    def _take_token(self, route: Route) -> None:
        bucket = self.buckets.get(route.alias)
        if bucket is None:
            bucket = self.buckets[route.alias] = TokenBucket(route.max_rpm, self._clock)
        elif bucket.rpm != route.max_rpm:
            bucket.resize(route.max_rpm)
        wait = bucket.take()
        if wait is not None:
            raise GatewayError(429, "limite de chamadas por minuto atingido", "rate_limited",
                               {"retry-after": str(max(1, int(wait + 0.999)))})

    async def _read_head(self, reader: asyncio.StreamReader) -> tuple[str, str, list[tuple[str, str]]]:
        try:
            head = await reader.readuntil(b"\r\n\r\n")
        except asyncio.LimitOverrunError:
            raise GatewayError(431, "cabeçalhos grandes demais", "bad_request") from None
        if len(head) > MAX_HEAD_BYTES:
            raise GatewayError(431, "cabeçalhos grandes demais", "bad_request")
        lines = head.decode("latin-1").split("\r\n")
        try:
            method, target, version = lines[0].split(" ")
        except ValueError:
            raise GatewayError(400, "requisição malformada", "bad_request") from None
        if not version.startswith("HTTP/1.") or not method.isalpha():
            raise GatewayError(400, "requisição malformada", "bad_request")
        headers = []
        for line in lines[1:]:
            if not line:
                continue
            name, sep, value = line.partition(":")
            if not sep or not name or name != name.strip():
                raise GatewayError(400, "cabeçalho malformado", "bad_request")
            headers.append((name, value.strip()))
        return method.upper(), target, headers

    def _prepare_request(self, route: Route, value: str, headers: list[tuple[str, str]], reader, entry: dict):
        lower = [(n.lower(), v) for n, v in headers]
        te = ",".join(v for n, v in lower if n == "transfer-encoding").lower()
        lengths = [v for n, v in lower if n == "content-length"]
        if te and lengths:
            raise GatewayError(400, "requisição ambígua (Content-Length e Transfer-Encoding)", "bad_request")
        connection_tokens = {t.strip().lower() for n, v in lower if n == "connection" for t in v.split(",")}
        drop = HOP_BY_HOP | connection_tokens | {"host", "content-length", "accept-encoding", route.header_name.lower()}
        out = [(n, v) for n, v in headers if n.lower() not in drop]
        # identidade: o corpo volta sem compressão, para o gateway conferir que o valor não vaza
        out.append(("accept-encoding", "identity"))
        out.append((route.header_name, route.header_prefix + value))

        body = None
        if "chunked" in te:
            body = self._chunked_body(reader, entry)
        elif te:
            raise GatewayError(400, "Transfer-Encoding não suportado", "bad_request")
        elif lengths:
            try:
                length = int(lengths[0])
            except ValueError:
                raise GatewayError(400, "Content-Length inválido", "bad_request") from None
            if len(set(lengths)) > 1 or length < 0:
                raise GatewayError(400, "Content-Length inválido", "bad_request")
            if length > self.max_body:
                raise GatewayError(413, "corpo da requisição grande demais", "bad_request")
            if length:
                out.append(("content-length", str(length)))
                body = self._fixed_body(reader, length, entry)
        return out, body

    async def _fixed_body(self, reader, length: int, entry: dict) -> AsyncIterator[bytes]:
        remaining = length
        while remaining:
            chunk = await reader.read(min(65536, remaining))
            if not chunk:
                raise ConnectionError("corpo incompleto")
            remaining -= len(chunk)
            entry["request_bytes"] += len(chunk)
            yield chunk

    async def _chunked_body(self, reader, entry: dict) -> AsyncIterator[bytes]:
        total = 0
        while True:
            size_line = await reader.readuntil(b"\r\n")
            try:
                size = int(size_line.split(b";", 1)[0].strip(), 16)
            except ValueError:
                raise ConnectionError("chunk malformado") from None
            if size == 0:
                while (await reader.readuntil(b"\r\n")) != b"\r\n":
                    pass  # trailers descartados
                return
            total += size
            if total > self.max_body:
                raise ConnectionError("corpo grande demais")
            data = await reader.readexactly(size)
            await reader.readexactly(2)
            entry["request_bytes"] += size
            yield data

    async def _relay(self, route: Route, markers: list[bytes], method: str, response: httpx.Response, reader,
                     writer, entry: dict) -> None:
        status = response.status_code
        entry["status"] = status
        entry["outcome"] = "ok" if status < 400 else "upstream_error"
        no_body = method == "HEAD" or status in (204, 304) or 100 <= status < 200
        length = response.headers.get("content-length")
        chunked = not no_body and (length is None or "transfer-encoding" in response.headers)
        lines = [f"HTTP/1.1 {status} {response.reason_phrase or _REASONS.get(status, '')}"]
        for name, value in response.headers.multi_items():
            lname = name.lower()
            if lname in HOP_BY_HOP or (lname == "content-length" and chunked):
                continue
            if any(m in value.encode("latin-1", "ignore") for m in markers):
                continue  # o destino ecoou a credencial num cabeçalho: não chega à app
            lines.append(f"{name}: {value}")
        if chunked:
            lines.append("transfer-encoding: chunked")
        lines.append("connection: close")
        writer.write(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1", "replace"))
        await writer.drain()
        if no_body:
            return

        disconnected = asyncio.ensure_future(reader.read(1))
        iterator = response.aiter_raw().__aiter__()
        window = b""
        keep = max((len(m) for m in markers), default=1) - 1
        try:
            while True:
                next_chunk = asyncio.ensure_future(iterator.__anext__())
                done, _ = await asyncio.wait({next_chunk, disconnected}, return_when=asyncio.FIRST_COMPLETED)
                if next_chunk not in done:
                    next_chunk.cancel()
                    entry["outcome"] = "ok" if status < 400 else "upstream_error"
                    return  # a app desconectou: encerra a chamada ao destino (response.aclose no chamador)
                try:
                    chunk = next_chunk.result()
                except StopAsyncIteration:
                    break
                except httpx.TimeoutException:
                    entry["outcome"] = "upstream_failure"
                    return
                if not chunk:
                    continue
                scan = window + chunk
                if any(m in scan for m in markers):
                    entry["outcome"] = "leak_blocked"
                    self.log("resposta interrompida: o destino ecoou a credencial (alias", route.alias + ")")
                    return  # fecha sem terminar a resposta: a app vê erro, nunca o valor
                window = scan[-keep:] if keep > 0 else b""
                entry["response_bytes"] += len(chunk)
                writer.write(b"%x\r\n%s\r\n" % (len(chunk), chunk) if chunked else chunk)
                await writer.drain()
            if chunked:
                writer.write(b"0\r\n\r\n")
                await writer.drain()
        finally:
            if not disconnected.done():
                disconnected.cancel()

    async def _send_error(self, writer, exc: GatewayError) -> None:
        body = json.dumps({"erro": exc.message}, ensure_ascii=False).encode()
        lines = [f"HTTP/1.1 {exc.status} {_REASONS.get(exc.status, '')}",
                 "content-type: application/json; charset=utf-8", f"content-length: {len(body)}",
                 "connection: close", *[f"{k}: {v}" for k, v in exc.headers.items()]]
        try:
            writer.write(("\r\n".join(lines) + "\r\n\r\n").encode() + body)
            await writer.drain()
        except Exception:  # noqa: BLE001 - a app já pode ter ido embora
            pass


async def serve(host: str, port: int, gateway: Gateway) -> asyncio.base_events.Server:
    return await asyncio.start_server(gateway.handle, host, port, limit=MAX_HEAD_BYTES)


# Tamanhos que o portal guarda (`record_calls`): o resto seria descartado lá, depois de ocupar o lote.
_TEXT_LIMITS = {"alias": 120, "secret_name": 120, "method": 10, "path": 300}
# Com os textos cortados, o pior lote selado deste tamanho cabe em 1 MiB, o máximo que o portal aceita.
_SEND_BATCH = 200


class PortalRecorder:
    """Envia o registro das chamadas ao portal em lote (D9), desacoplado das chamadas: se o portal
    estiver fora, perde-se só o registro."""

    def __init__(self, portal: PortalClient, *, interval: float = 2.0, batch: int = 50,
                 log: Callable[..., None] = lambda *a: None):
        self.portal = portal
        self.interval = interval
        self.batch = batch
        self.log = log
        self.pending: list[dict] = []
        self.wakeup = asyncio.Event()
        self.stopping = False

    def stop(self) -> None:
        """Faz `run` terminar depois de enviar o que estiver pendente, sem esperar o intervalo."""
        self.stopping = True
        self.wakeup.set()

    def record(self, entry: dict) -> None:
        self.pending.append({k: v[:_TEXT_LIMITS[k]] if k in _TEXT_LIMITS else v for k, v in entry.items()})
        if len(self.pending) > 1000:
            del self.pending[: len(self.pending) - 1000]
        if len(self.pending) >= self.batch:
            self.wakeup.set()

    async def flush(self) -> None:
        if not self.pending:
            return
        calls, self.pending = self.pending[:_SEND_BATCH], self.pending[_SEND_BATCH:]
        try:
            await self.portal.call("calls", {"calls": calls})
        except (PortalUnavailable, PortalDenied) as exc:
            self.log("registro de chamadas não enviado ao portal:", exc)

    async def run(self) -> None:
        while not self.stopping:
            try:
                await asyncio.wait_for(self.wakeup.wait(), timeout=self.interval)
            except asyncio.TimeoutError:
                pass
            self.wakeup.clear()
            await self.flush()
        while self.pending:  # lote que falha é descartado: isto sempre termina
            await self.flush()
