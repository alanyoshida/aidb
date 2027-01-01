"""Destinos internos do gateway de saída (change gateway-no-kubernetes, D5 a D8).

Quem instala declara, em `APPAIFORGE_API_GATEWAY_INTERNAL_DESTINATIONS`, os endereços da rede interna
que uma API externa pode usar como destino. Só eles podem ser `http` ou ficar em rede privada sem
`api_gateway_allow_private_destinations`. Loopback e metadados de nuvem são recusados sempre.
"""

from __future__ import annotations

import ipaddress
import json
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from .config import get_settings

ENV = "APPAIFORGE_API_GATEWAY_INTERNAL_DESTINATIONS"
DEFAULT_PORTS = {"http": 80, "https": 443}

_KEYS = {"host", "port", "scheme", "namespace", "podLabels", "podPort", "cidrs"}
_HOSTNAME_RE = re.compile(r"[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?)*\.?")
# `127.1`, `2130706433` e `0x7f.1` são endereços para o resolvedor, não nomes
_NUMERIC_HOST_RE = re.compile(r"(.*\.)?([0-9]+|0x[0-9a-f]*)\.?")
_BLOCKED_HOSTNAMES = {"localhost", "metadata", "metadata.google.internal", "instance-data"}
# Metadados de nuvem em faixas privadas comuns: AWS por IPv6 e Alibaba Cloud
_METADATA_IPS = {ipaddress.ip_address("fd00:ec2::254"), ipaddress.ip_address("100.100.100.200")}
# Faixas IPv6 que trazem um IPv4 dentro, com os bits à direita dele: mapeado, NAT64, 6to4 e o antigo
# `::a.b.c.d`. Esta lista, a anterior, a seguinte e `_ip_readings` têm cópia em base-image/apigateway/gateway.py.
_IPV4_CARRIERS = tuple((ipaddress.ip_network(network), shift) for network, shift in (
    ("::ffff:0:0/96", 0), ("64:ff9b::/96", 0), ("2002::/16", 80), ("::/96", 0)))
# NAT64 local (RFC 8215): a posição do IPv4 embutido varia com a rede, e não há como conferi-lo
_LOCAL_NAT64 = ipaddress.ip_network("64:ff9b:1::/48")
# Faixas que `cidrs` não pode tocar: a política de rede vale para o Pod inteiro, agente incluído
_FORBIDDEN_IPV4 = tuple(ipaddress.ip_network(n) for n in ("127.0.0.0/8", "169.254.0.0/16", "100.100.100.200/32"))
_FORBIDDEN_RANGES = (
    *_FORBIDDEN_IPV4, *(ipaddress.ip_network(n) for n in ("::1/128", "fe80::/10", "fd00:ec2::254/128")), _LOCAL_NAT64,
    *(ipaddress.ip_network((int(carrier.network_address) | int(n.network_address) << shift, 96 - shift + n.prefixlen))
      for carrier, shift in _IPV4_CARRIERS for n in _FORBIDDEN_IPV4),
)

# Formatos que o cluster exige: fora deles, ele recusa a política de rede, e o sistema fica sem Pod
_NAMESPACE_RE = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")
_LABEL_NAME_RE = re.compile(r"[A-Za-z0-9]([A-Za-z0-9._-]{0,61}[A-Za-z0-9])?")
_LABEL_PREFIX_RE = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*")


class InvalidInternalDestinations(ValueError):
    """A lista de destinos internos da instalação está errada; o portal não sobe com ela."""


@dataclass(frozen=True)
class InternalDestination:
    scheme: str
    host: str
    port: int
    namespace: str
    pod_labels: dict[str, str]
    pod_port: int
    cidrs: tuple[str, ...]


IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


def _ip_readings(ip: str | IPAddress) -> list[IPAddress]:
    """O endereço sem a zona (`%eth0`) e, se houver, o IPv4 embutido nele: a conexão pode acabar em
    qualquer um dos dois."""
    addr = ipaddress.ip_address(str(ip).split("%")[0])
    return [addr, *(ipaddress.IPv4Address(int(addr) >> shift & 0xFFFFFFFF)
                    for network, shift in _IPV4_CARRIERS if addr in network)]


def is_metadata_or_local(ip: str | IPAddress) -> bool:
    """Endereço que nenhum destino pode ter, nem declarado: loopback, link-local, multicast, não
    especificado, metadados de nuvem e NAT64 local, também em IPv4 embutido em IPv6."""
    return any(a.is_loopback or a.is_link_local or a.is_multicast or a.is_unspecified
               or a in _METADATA_IPS or a in _LOCAL_NAT64 for a in _ip_readings(ip))


def is_private(ip: str | IPAddress) -> bool:
    """Endereço fora da internet pública, também em IPv4 embutido em IPv6."""
    return not all(a.is_global for a in _ip_readings(ip))


def is_metadata_or_local_name(host: str) -> bool:
    name = host.lower().rstrip(".")
    return name in _BLOCKED_HOSTNAMES or name.endswith(".localhost")


def is_plain_host(host: str) -> bool:
    """Endereço IP completo ou nome em ASCII, em minúsculas. Um número que o resolvedor leria como
    endereço (`127.1`, `8.8.8.8.`) não é nem um nem outro."""
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return _HOSTNAME_RE.fullmatch(host) is not None and not _NUMERIC_HOST_RE.fullmatch(host)
    return "%" not in host


def _canonical_host(host: str) -> str:
    """Minúsculas e, em endereço IP, a escrita canônica (`FD00:0::1` e `fd00::1` são o mesmo)."""
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return host.lower()


def _host(value: object, where: str) -> str:
    if not isinstance(value, str) or not value:
        raise InvalidInternalDestinations(f"{where}: informe o host")
    host = _canonical_host(value[1:-1] if value.startswith("[") and value.endswith("]") else value)
    try:
        blocked = is_metadata_or_local(host)
    except ValueError:
        blocked = is_metadata_or_local_name(host)
    if blocked:
        raise InvalidInternalDestinations(f"{where}: loopback e metadados de nuvem nunca são aceitos")
    if not is_plain_host(host):
        # sem repetir o valor: um endereço colado aqui pode trazer usuário e senha
        raise InvalidInternalDestinations(
            f"{where}: use só um nome ou IP, sem esquema, usuário, porta, caminho ou curinga")
    return host


def _port(value: object, where: str) -> int:
    if type(value) is not int or not 1 <= value <= 65535:  # `True` é int em Python
        raise InvalidInternalDestinations(f"{where}: informe um número de 1 a 65535")
    return value


def _cidrs(value: object, where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(c, str) for c in value):
        raise InvalidInternalDestinations(f"{where}: precisa ser uma lista de faixas, como 10.0.0.0/16")
    try:
        networks = [ipaddress.ip_network(c) for c in value]
    except ValueError:
        raise InvalidInternalDestinations(f"{where}: faixa de IP inválida (exemplo: 10.0.0.0/16)") from None
    for network in networks:
        if any(network.version == f.version and network.overlaps(f) for f in _FORBIDDEN_RANGES):
            raise InvalidInternalDestinations(
                f"{where}: a faixa {network} inclui loopback, link-local, metadados de nuvem ou NAT64 local")
    return tuple(str(n) for n in networks)


def _is_label_key(key: str) -> bool:
    prefix, slash, name = key.rpartition("/")
    if slash and not (len(prefix) <= 253 and _LABEL_PREFIX_RE.fullmatch(prefix)):
        return False
    return _LABEL_NAME_RE.fullmatch(name) is not None


def _pod_labels(value: object, where: str) -> dict[str, str]:
    if not isinstance(value, dict) or not all(isinstance(v, str) for v in value.values()):
        raise InvalidInternalDestinations(f"{where}: precisa ser um mapa de textos")
    for key, label in value.items():
        if not _is_label_key(key):
            raise InvalidInternalDestinations(
                f"{where}: chave de rótulo inválida: {key[:80]!r} (exemplo: app.kubernetes.io/name)")
        if label and not _LABEL_NAME_RE.fullmatch(label):
            raise InvalidInternalDestinations(
                f"{where}: valor inválido no rótulo {key!r}: até 63 letras sem acento, números, '-', '_' e '.', "
                "começando e terminando em letra ou número")
    return value


def _destination(item: object, where: str) -> InternalDestination:
    if not isinstance(item, dict):
        raise InvalidInternalDestinations(f"{where}: cada destino precisa ser um objeto")
    for key in item:
        if key not in _KEYS:
            raise InvalidInternalDestinations(
                f"{where}.{key}: campo desconhecido; os aceitos são {', '.join(sorted(_KEYS))}")
    host = _host(item.get("host"), f"{where}.host")
    port = _port(item.get("port"), f"{where}.port")
    scheme = item.get("scheme", "https")
    if not isinstance(scheme, str) or scheme not in DEFAULT_PORTS:
        raise InvalidInternalDestinations(f"{where}.scheme: use http ou https")
    namespace = item.get("namespace", "")
    if not isinstance(namespace, str):
        raise InvalidInternalDestinations(f"{where}.namespace: precisa ser um texto")
    if namespace and not _NAMESPACE_RE.fullmatch(namespace):
        raise InvalidInternalDestinations(
            f"{where}.namespace: use até 63 letras minúsculas sem acento, números e '-', "
            "começando e terminando em letra ou número")
    labels = _pod_labels(item.get("podLabels", {}), f"{where}.podLabels")
    if namespace and not labels:
        raise InvalidInternalDestinations(
            f"{where}.podLabels: obrigatório com namespace, para não liberar todos os Pods dele")
    if labels and not namespace:
        raise InvalidInternalDestinations(
            f"{where}.namespace: obrigatório com podLabels, para dizer de que namespace são os Pods")
    return InternalDestination(
        scheme=scheme, host=host, port=port, namespace=namespace, pod_labels=labels,
        pod_port=_port(item.get("podPort", port), f"{where}.podPort"),
        cidrs=_cidrs(item.get("cidrs", []), f"{where}.cidrs"),
    )


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """O `json` ficaria com o último valor de uma chave repetida, sem avisar."""
    found = dict(pairs)
    if len(found) != len(pairs):
        repeated = next(key for i, (key, _) in enumerate(pairs) if key in dict(pairs[:i]))
        raise InvalidInternalDestinations(f"{ENV}: chave repetida no mesmo objeto: {repeated[:80]!r}")
    return found


def load(raw: str | None = None) -> tuple[InternalDestination, ...]:
    """Lê e valida a lista (a da configuração, sem `raw`). Levanta `InvalidInternalDestinations` com o
    índice e o campo errado."""
    if raw is None:
        raw = get_settings().api_gateway_internal_destinations
    if not raw.strip():
        return ()
    try:
        items = json.loads(raw, object_pairs_hook=_unique_keys)
    except InvalidInternalDestinations:
        raise
    except json.JSONDecodeError as exc:
        raise InvalidInternalDestinations(
            f"{ENV}: JSON inválido na linha {exc.lineno}, coluna {exc.colno}") from None
    except (ValueError, RecursionError):  # número grande demais ou aninhamento sem fim
        raise InvalidInternalDestinations(f"{ENV}: JSON inválido") from None
    if not isinstance(items, list):
        raise InvalidInternalDestinations(f"{ENV}: precisa ser uma lista JSON de objetos")
    found: dict[tuple[str, str, int], InternalDestination] = {}
    for index, item in enumerate(items):
        dest = _destination(item, f"{ENV}[{index}]")
        key = (dest.scheme, dest.host, dest.port)
        if key in found:
            raise InvalidInternalDestinations(
                f"{ENV}[{index}]: entrada repetida (mesmo esquema, host e porta de outra)")
        found[key] = dest
    return tuple(found.values())


def match(url: str) -> InternalDestination | None:
    """O destino declarado com o mesmo esquema, host e porta de `url`, se houver."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if port is None:
        port = DEFAULT_PORTS.get(parts.scheme)
    wanted = (parts.scheme, _canonical_host(parts.hostname or ""), port)
    return next((d for d in load() if (d.scheme, d.host, d.port) == wanted), None)
