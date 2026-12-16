"""Servidor HTTP real + cliente MCP real (change agent-db-access-via-mcp-only, task 3.1).

Precisa do pacote `mcp` (presente na imagem base); fora dela, o teste é pulado. Não toca o
banco: listar ferramentas não abre conexão.
"""

import asyncio
import os
import socket
import subprocess
import sys
import time

import pytest

pytest.importorskip("mcp")

from mcp import ClientSession  # noqa: E402
from mcp.client.streamable_http import streamablehttp_client  # noqa: E402


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_port(port: int, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.1)
    raise TimeoutError(f"porta {port} não abriu")


def test_servidor_http_lista_as_quatro_ferramentas():
    port = _free_port()
    server = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mcp_server.py")
    proc = subprocess.Popen(
        [sys.executable, server, "postgresql://127.0.0.1:1/x", "postgres", "read_write", "--http-port", str(port)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        _wait_port(port)

        async def go():
            async with streamablehttp_client(f"http://127.0.0.1:{port}/mcp") as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    return {t.name for t in tools.tools}

        names = asyncio.run(go())
        assert names == {"list_tables", "describe_table", "read_query", "execute_sql"}
    finally:
        proc.terminate()
        proc.wait(timeout=10)
