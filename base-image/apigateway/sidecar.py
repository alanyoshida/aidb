"""Entrypoint do sidecar do gateway de saída (change gateway-de-segredos-externos, D2/D6).

Um processo por sistema (container próprio, `network_mode: container:<id>` do sistema), com as
rotas calculadas pelo portal entregues por ambiente — este processo não decide nada, só aplica.
O valor dos segredos chega já montado no cabeçalho de cada rota e nunca é impresso.

Ambiente:
  SYSTEM_ID, LISTEN_PORT (15600), GATEWAY_ROUTES (JSON: alias, secret_name, base_url, header_name,
  header_value, max_rpm), INTERNET_ENABLED, GATEWAY_ALLOW_PRIVATE_DESTINATIONS, GATEWAY_EXTRA_CA_PEM,
  APPAIFORGE_PORTAL_INTERNAL_URL, APPAIFORGE_API_GATEWAY_SERVICE_TOKEN
"""

from __future__ import annotations

import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gateway import Gateway, PortalRecorder, Route, make_ssl_context, serve  # noqa: E402


def log(*args) -> None:
    print("[apigateway-sidecar]", *args, flush=True)


def _flag(name: str, default: bool) -> bool:
    return os.environ.get(name, "true" if default else "false").strip().lower() in ("1", "true", "yes", "sim")


def routes_from_env() -> list[Route]:
    return [Route.from_dict(item) for item in json.loads(os.environ.get("GATEWAY_ROUTES", "[]"))]


async def main_async() -> None:
    routes = routes_from_env()
    recorder = PortalRecorder(
        os.environ.get("APPAIFORGE_PORTAL_INTERNAL_URL", "http://portal:8080"),
        os.environ.get("APPAIFORGE_API_GATEWAY_SERVICE_TOKEN", ""),
        os.environ.get("SYSTEM_ID", ""),
        log=log,
    )
    gateway = Gateway(
        routes,
        internet_enabled=_flag("INTERNET_ENABLED", True),
        allow_private=_flag("GATEWAY_ALLOW_PRIVATE_DESTINATIONS", False),
        ssl_context=make_ssl_context(os.environ.get("GATEWAY_EXTRA_CA_PEM", "")),
        recorder=recorder.record,
        log=log,
    )
    port = int(os.environ.get("LISTEN_PORT", "15600"))
    server = await serve("127.0.0.1", port, gateway)
    log(f"ouvindo em 127.0.0.1:{port}; aliases: {', '.join(sorted(r.alias for r in routes)) or 'nenhum'}")
    recorder_task = asyncio.create_task(recorder.run())
    async with server:
        await server.serve_forever()
    recorder_task.cancel()


def main() -> None:
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
