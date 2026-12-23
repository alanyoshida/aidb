"""Filtro entre o portal e o `docker.sock`.

Quem escreve no socket do Docker é root no host. Este processo é o único container dos composes que
monta o socket; o portal fala com ele por TCP, numa rede interna em que os sistemas não entram, e só
passa o que o driver Docker usa: a rede dos sistemas, as imagens do AIDB e os containers com a
etiqueta `appaiforge.managed`. O pedido de criação é conferido campo a campo (privilégio,
capacidades, dispositivos, montagens, namespaces) e remontado: só segue o que foi conferido.

Só stdlib e sem importar o pacote: roda com `python -I <este arquivo>`.
"""

import asyncio
import json
import os
import re
import sys
from urllib.parse import parse_qs, unquote, urlencode, urlsplit

SOCKET = os.environ.get("DOCKER_FILTER_SOCKET", "/var/run/docker.sock")
MAX_HEAD = 64 * 1024
MAX_JSON = 4 * 1024 * 1024
EXEC_HEAD_GAP = 0.1

_REF = r"[A-Za-z0-9][A-Za-z0-9_.-]*"
_VERSION = re.compile(r"^/v\d+\.\d+(?=/)")
_IMAGE = re.compile(r"^[a-z0-9][a-z0-9._/:@-]*$")
_CONTAINER_NAME = re.compile(r"^appaiforge-[A-Za-z0-9_.-]+$")
LABEL = "appaiforge.managed"

# O daemon decodifica JSON sem diferenciar maiúsculas e ignora o que não conhece; por isso a lista é
# do que se aceita, com o nome exato, e qualquer outro campo preenchido recusa o pedido.
_CREATE_KEYS = {"Hostname", "User", "Env", "Cmd", "Image", "Volumes", "Labels", "HostConfig", "NetworkingConfig"}
_HOST_KEYS = {"NetworkMode", "RestartPolicy", "Binds", "CapDrop", "SecurityOpt", "NanoCpus", "Memory",
              "PidsLimit", "StorageOpt"}


class Denied(Exception):
    pass


class Policy:
    def __init__(self, network: str, bind_roots: list[str], image_prefixes: list[str]):
        self.network = network
        self.bind_roots = [os.path.normpath(r) for r in bind_roots if r]
        self.image_prefixes = image_prefixes

    @classmethod
    def from_env(cls) -> "Policy":
        def split(name, default=""):
            return [v.strip() for v in os.environ.get(name, default).split(",") if v.strip()]

        return cls(os.environ["DOCKER_FILTER_NETWORK"], split("DOCKER_FILTER_BIND_ROOTS"),
                   split("DOCKER_FILTER_IMAGE_PREFIXES", "appaiforge/,ghcr.io/alanyoshida/appaiforge/"))

    def image(self, image) -> None:
        if not isinstance(image, str) or not _IMAGE.match(image) or ".." in image \
                or not image.startswith(tuple(self.image_prefixes)):
            raise Denied("imagem fora da lista")

    def bind(self, bind) -> None:
        parts = bind.split(":") if isinstance(bind, str) else []
        if len(parts) != 3 or parts[2] not in ("rw", "ro"):
            raise Denied("montagem em formato não aceito")
        source = parts[0]
        # um nível abaixo da raiz, a pasta do sistema; e pasta de verdade: o daemon seguiria um link
        if os.path.normpath(source) != source or os.path.dirname(source) not in self.bind_roots:
            raise Denied("montagem fora das pastas dos sistemas")
        if os.path.islink(source):
            raise Denied("montagem por link simbólico")

    def create(self, body: dict) -> tuple[dict, str | None]:
        """Corpo remontado de `POST /containers/create` e, quando o container entra na rede de outro,
        a referência desse outro (que precisa ser gerido)."""
        body = _only(body, _CREATE_KEYS)
        self.image(body.get("Image"))
        labels = body.get("Labels")
        if not isinstance(labels, dict) or labels.get(LABEL) != "true":
            raise Denied("container sem a etiqueta de gerido")
        host = body["HostConfig"] = _only(body.get("HostConfig") or {}, _HOST_KEYS)
        for bind in _list(host.get("Binds")):
            self.bind(bind)
        if any(opt != "no-new-privileges" for opt in _list(host.get("SecurityOpt"))):
            raise Denied("opção de segurança não aceita")
        if set(_only(host.get("StorageOpt") or {}, {"size"})) - {"size"}:
            raise Denied("opção de armazenamento não aceita")
        if any(value for value in _dict(body.get("Volumes")).values()):
            raise Denied("volume não aceito")
        networks = _only(body.get("NetworkingConfig") or {}, {"EndpointsConfig"})
        endpoints = _dict(networks.get("EndpointsConfig"))
        if set(endpoints) - {self.network} or any(endpoints.values()):
            raise Denied("rede fora da lista")
        mode = host.get("NetworkMode")
        if mode == self.network:
            return body, None
        joined = re.fullmatch(rf"container:({_REF})", mode) if isinstance(mode, str) else None
        if joined is None or endpoints:
            raise Denied("modo de rede não aceito")
        return body, joined.group(1)


def _only(value, keys: set[str]) -> dict:
    extra = [k for k, v in _dict(value).items() if k not in keys and v]
    if extra:
        raise Denied(f"campo não aceito: {', '.join(sorted(extra))[:200]}")
    return {k: v for k, v in value.items() if k in keys and v is not None}


def _dict(value) -> dict:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise Denied("formato inesperado")
    return value


def _list(value) -> list:
    if value is None:
        return []
    if not isinstance(value, list):
        raise Denied("formato inesperado")
    return value


# (método, caminho) -> tipo da regra. O grupo 1, quando existe, é o container ou a rede.
_ROUTES = [
    ("GET", re.compile(r"/_ping|/version"), "free"),
    ("HEAD", re.compile(r"/_ping"), "free"),
    ("GET", re.compile(r"/containers/json"), "list"),
    ("GET", re.compile(rf"/networks/({_REF})"), "network"),
    ("POST", re.compile(r"/networks/create"), "network-create"),
    ("GET", re.compile(r"/images/(.+)/json"), "image"),
    ("POST", re.compile(r"/images/create"), "image-pull"),
    ("POST", re.compile(r"/containers/create"), "create"),
    ("GET", re.compile(rf"/containers/({_REF})/json"), "managed"),
    ("POST", re.compile(rf"/containers/({_REF})/(?:start|stop|restart)"), "managed"),
    ("DELETE", re.compile(rf"/containers/({_REF})"), "managed"),
    ("PUT", re.compile(rf"/containers/({_REF})/archive"), "managed"),
    ("POST", re.compile(rf"/containers/({_REF})/exec"), "exec"),
    # o id do exec é aleatório e só sai da rota acima, já conferida
    ("POST", re.compile(r"/exec/[0-9a-f]{64}/start"), "free"),
    ("GET", re.compile(r"/exec/[0-9a-f]{64}/json"), "free"),
]


async def _is_managed(ref: str) -> bool:
    """O container tem a etiqueta? Um que não existe passa: o daemon responde o 404 que o portal
    espera."""
    reader, writer = await asyncio.open_unix_connection(SOCKET)
    try:
        writer.write(f"GET /containers/{ref}/json HTTP/1.0\r\nHost: docker\r\n\r\n".encode())
        await writer.drain()
        head, _, payload = (await reader.read()).partition(b"\r\n\r\n")
    finally:
        writer.close()
    status = head.split(b" ", 2)[1:2]
    if status == [b"404"]:
        return True
    if status != [b"200"]:
        return False
    labels = json.loads(payload).get("Config", {}).get("Labels") or {}
    return labels.get(LABEL) == "true"


async def check(policy: Policy, method: str, target: str, body: bytes | None) -> tuple[str, bytes | None]:
    """Alvo e corpo a repassar, ou `Denied`. `body` é None quando o corpo não é JSON (arquivo tar)."""
    url = urlsplit(target)
    version = _VERSION.match(url.path)
    prefix = version.group(0) if version else ""
    path = unquote(url.path[len(prefix):])
    if "%" in path or "//" in path or "/../" in path or "/./" in path:
        raise Denied("caminho não aceito")
    query = {k: v[-1] for k, v in parse_qs(url.query, keep_blank_values=True).items()}
    for allowed, pattern, kind in _ROUTES:
        match = pattern.fullmatch(path) if method == allowed else None
        if match:
            break
    else:
        raise Denied("operação não aceita")

    if kind == "list":
        wanted = _dict(json.loads(query.get("filters") or "{}")).get("label")
        if f"{LABEL}=true" not in (wanted or []):
            raise Denied("listagem sem o filtro de geridos")
    elif kind == "network":
        if match.group(1) != policy.network:
            raise Denied("rede fora da lista")
    elif kind == "network-create":
        data = _only(json.loads(body or b"{}"), {"Name", "Driver", "CheckDuplicate"})
        if data.get("Name") != policy.network or data.get("Driver", "bridge") != "bridge":
            raise Denied("rede fora da lista")
        body = json.dumps(data).encode()
    elif kind == "image":
        # a imagem de um container gerido também é lida pelo id
        if not re.fullmatch(r"(sha256:)?[0-9a-f]{12,64}", match.group(1)):
            policy.image(match.group(1))
    elif kind == "image-pull":
        policy.image(query.get("fromImage"))
        if set(query) - {"fromImage", "tag", "platform"} and any(
                query[k] for k in set(query) - {"fromImage", "tag", "platform"}):
            raise Denied("importação de imagem não aceita")
    elif kind == "create":
        if not _CONTAINER_NAME.match(query.get("name", "")):
            raise Denied("nome de container não aceito")
        data, joined = policy.create(json.loads(body or b"{}"))
        if joined and not await _is_managed(joined):
            raise Denied("rede de container não gerido")
        body = json.dumps(data).encode()
    elif kind in ("managed", "exec"):
        if not await _is_managed(match.group(1)):
            raise Denied("container não gerido")
        if kind == "exec":
            data = _only(json.loads(body or b"{}"), {
                "AttachStdin", "AttachStdout", "AttachStderr", "Tty", "Cmd", "User", "Env", "WorkingDir", "Container"})
            body = json.dumps(data).encode()
    return prefix + path + (f"?{urlencode(query)}" if query else ""), body


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, length: int | None = None) -> None:
    while length is None or length > 0:
        chunk = await reader.read(65536 if length is None else min(65536, length))
        if not chunk:
            break
        writer.write(chunk)
        await writer.drain()
        if length is not None:
            length -= len(chunk)


def _reply(writer: asyncio.StreamWriter, status: str, message: str) -> None:
    body = json.dumps({"message": message}, ensure_ascii=False).encode()
    writer.write(f"HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n"
                 "Connection: close\r\n\r\n".encode() + body)


async def handle(policy: Policy, client_r: asyncio.StreamReader, client_w: asyncio.StreamWriter) -> None:
    upstream_w = None
    try:
        head = await client_r.readuntil(b"\r\n\r\n")
        lines = head.decode("latin-1").split("\r\n")
        method, target, _ = lines[0].split(" ")
        headers: dict[str, str] = {}
        for line in filter(None, lines[1:]):
            name, _, value = line.partition(":")
            if name.lower() in headers:
                raise Denied("cabeçalho repetido")
            headers[name.lower()] = value.strip()
        if "transfer-encoding" in headers or not headers.get("content-length", "0").isdigit():
            raise Denied("corpo sem tamanho declarado")
        length = int(headers.get("content-length", "0"))
        stream = method == "PUT"  # arquivo tar, repassado sem carregar na memória
        if not stream and length > MAX_JSON:
            raise Denied("corpo grande demais")
        body = None if stream else await client_r.readexactly(length)
        target, body = await check(policy, method, target, body)
        if not stream:
            length = len(body or b"")

        # uma requisição por conexão: nada do que vier depois é interpretado como outro pedido
        upgrade = headers.get("upgrade", "").lower() == "tcp" and re.search(r"/exec/[0-9a-f]{64}/start$", target)
        out = [f"{method} {target} HTTP/1.1", "Host: docker", f"Content-Length: {length}",
               f"Content-Type: {'application/x-tar' if stream else 'application/json'}"]
        out += ["Connection: Upgrade", "Upgrade: tcp"] if upgrade else ["Connection: close"]
        upstream_r, upstream_w = await asyncio.open_unix_connection(SOCKET)
        upstream_w.write(("\r\n".join(out) + "\r\n\r\n").encode("latin-1") + (body or b""))
        await upstream_w.drain()
        if stream:
            await _pipe(client_r, upstream_w, length)
        if upgrade:
            # O docker-py lê a saída do exec direto do socket e perde o que já tiver vindo junto do
            # cabeçalho. O daemon manda os dois separados; aqui a separação precisa ser refeita.
            client_w.write(await upstream_r.readuntil(b"\r\n\r\n"))
            await client_w.drain()
            await asyncio.sleep(EXEC_HEAD_GAP)
        await _pipe(upstream_r, client_w)
    except Denied as exc:
        print(f"recusado: {method} {target.split('?')[0]}: {exc}", file=sys.stderr, flush=True)
        _reply(client_w, "403 Forbidden", f"filtro do Docker: {exc}")
    except (ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
        _reply(client_w, "400 Bad Request", "filtro do Docker: pedido malformado")
    except OSError as exc:
        print(f"falha ao falar com o Docker: {exc}", file=sys.stderr, flush=True)
        _reply(client_w, "502 Bad Gateway", "filtro do Docker: daemon inacessível")
    finally:
        for writer in (upstream_w, client_w):
            if writer is not None:
                try:
                    writer.close()
                    await writer.wait_closed()
                except OSError:
                    pass


async def main() -> None:
    policy = Policy.from_env()
    port = int(os.environ.get("DOCKER_FILTER_PORT", "2375"))
    server = await asyncio.start_server(lambda r, w: handle(policy, r, w), "0.0.0.0", port, limit=MAX_HEAD)
    print(f"filtro do Docker na porta {port}; rede {policy.network}; pastas {policy.bind_roots}", flush=True)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
