"""Destinos que o portal se recusa a alcançar em nome de um usuário (pentest A-12 e A-33).

O teste de conexão de banco e as chamadas à API do GitLab conectam a um endereço que um usuário
digitou. Sem filtro, isso serve para alcançar o próprio portal (loopback) e o serviço de metadados
da nuvem (link-local). Endereço privado continua aceito: bancos e GitLab internos são o caso comum.

Limite conhecido: o nome é resolvido aqui e de novo por quem conecta. Um DNS que troque a resposta
entre as duas consultas passa pelo filtro.
"""

from __future__ import annotations

import ipaddress
import socket


class DestinationBlocked(Exception):
    """O destino resolve para um endereço que o portal não alcança em nome do usuário."""


def _blocked(ip: ipaddress.IPv4Address | ipaddress.IPv6Address, allow_loopback: bool) -> bool:
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    if ip.is_loopback:
        return not allow_loopback
    return ip.is_link_local or ip.is_unspecified or ip.is_multicast


def check_destination(host: str, port: int | None = None) -> None:
    """Levanta `DestinationBlocked` se `host` é, ou resolve para, loopback, link-local (inclui
    169.254.169.254), endereço não especificado ou multicast. Nome que não resolve passa: quem
    conecta devolve o erro de sempre."""
    from .config import get_settings

    allow_loopback = get_settings().destination_allow_loopback
    host = (host or "").strip().strip("[]")
    if not host:
        return
    try:
        ips = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, port or 0, type=socket.SOCK_STREAM)
        except OSError:
            return
        ips = [ipaddress.ip_address(info[4][0].split("%")[0]) for info in infos]
    if any(_blocked(ip, allow_loopback) for ip in ips):
        raise DestinationBlocked("o endereço informado não é um destino permitido")
