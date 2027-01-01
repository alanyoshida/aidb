"""Entrypoint do sidecar do gateway de saída (changes gateway-de-segredos-externos, D2/D6, e
gateway-credencial-sob-demanda).

Um processo por sistema (container próprio, `network_mode: container:<id>` do sistema). Rotas,
limites, estado da internet e credenciais são buscados no portal quando a app chama, e ficam só na
memória. O ambiente traz a chave deste gateway, que sela a conversa com o portal e nunca é impressa.

Ambiente:
  SYSTEM_ID, APPAIFORGE_API_GATEWAY_KEY, APPAIFORGE_PORTAL_INTERNAL_URL, LISTEN_PORT (15600),
  GATEWAY_ALLOW_PRIVATE_DESTINATIONS, GATEWAY_EXTRA_CA_PEM
"""

from __future__ import annotations

import asyncio
import os
import signal
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gateway import Gateway, PortalRecorder, make_ssl_context, serve  # noqa: E402
from portal import PortalClient  # noqa: E402
from state import PortalState  # noqa: E402

LAST_SEND_TIMEOUT = 3.0  # segundos para enviar, ao encerrar, o registro ainda pendente


def log(*args) -> None:
    print("[apigateway-sidecar]", *args, flush=True)


def _flag(name: str, default: bool) -> bool:
    return os.environ.get(name, "true" if default else "false").strip().lower() in ("1", "true", "yes", "sim")


def portal_from_env() -> PortalClient:
    try:
        return PortalClient(
            os.environ.get("APPAIFORGE_PORTAL_INTERNAL_URL", "http://portal:8080"),
            os.environ.get("SYSTEM_ID", ""),
            os.environ.get("APPAIFORGE_API_GATEWAY_KEY", ""),
        )
    except ValueError:  # o Fernet recusa chave vazia ou malformada
        sys.exit("[apigateway-sidecar] APPAIFORGE_API_GATEWAY_KEY ausente ou inválida")


async def main_async() -> None:
    portal = portal_from_env()
    state = PortalState(portal, log=log)
    recorder = PortalRecorder(portal, log=log)
    gateway = Gateway(
        state,
        allow_private=_flag("GATEWAY_ALLOW_PRIVATE_DESTINATIONS", False),
        ssl_context=make_ssl_context(os.environ.get("GATEWAY_EXTRA_CA_PEM", "")),
        recorder=recorder.record,
        log=log,
    )
    stop = asyncio.Event()
    for signum in (signal.SIGTERM, signal.SIGINT):  # como PID 1, sem isto o SIGTERM seria ignorado
        asyncio.get_running_loop().add_signal_handler(signum, stop.set)
    port = int(os.environ.get("LISTEN_PORT", "15600"))
    server = await serve("127.0.0.1", port, gateway)
    log(f"ouvindo em 127.0.0.1:{port}")
    recorder_task = asyncio.create_task(recorder.run())
    await stop.wait()
    server.close()
    await state.aclose()
    await gateway.aclose()
    recorder.stop()
    done, _ = await asyncio.wait({recorder_task}, timeout=LAST_SEND_TIMEOUT)
    if not done:
        log(f"o último envio do registro de chamadas não terminou em {LAST_SEND_TIMEOUT} s; o que faltava se perdeu")
    recorder_task.cancel()
    [result] = await asyncio.gather(recorder_task, return_exceptions=True)
    if isinstance(result, Exception):  # só o tipo: a mensagem poderia trazer conteúdo
        log("o último envio do registro de chamadas falhou:", type(result).__name__)
    await portal.aclose()


def main() -> None:
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
