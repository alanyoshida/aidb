"""Entrypoint do sidecar do proxy HTTP(S) de saída (change
`agent-https-forward-proxy`). Um processo por sistema (container próprio,
`network_mode: container:<id>` do sistema — mesmo padrão do `dbproxy` da
etapa 4), subindo sempre, com a allow-list calculada pelo portal entregue
por env — este processo não decide a allow-list, só aplica.

No Kubernetes a lista vem de um arquivo (`ALLOWED_HOSTS_FILE`, de um ConfigMap montado só neste
container) e é relida enquanto o proxy roda: o ambiente de um container não muda sem recriar o Pod
(change proxy-sem-recriar-pod).

Uso: LISTEN_PORT=<porta> ALLOWED_HOSTS='[["host",porta],...]' python3 sidecar.py
     LISTEN_PORT=<porta> ALLOWED_HOSTS_FILE=<arquivo com o mesmo JSON> python3 sidecar.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from proxy import AllowList, LiveAllowList, serve  # noqa: E402

RELOAD_SECONDS = 1.0


def log(*args) -> None:
    print("[httpsproxy-sidecar]", *args, flush=True)


def parse_allow_list(text: str) -> AllowList:
    return AllowList.from_pairs([(host.lower(), int(p)) for host, p in json.loads(text)])


def allow_list_from_env() -> AllowList:
    return parse_allow_list(os.environ.get("ALLOWED_HOSTS", "[]"))


class AllowListFile:
    """Aplica o arquivo a uma `LiveAllowList` quando o conteúdo muda. Sem nunca ter lido um arquivo
    válido, nada é liberado; depois disso, um arquivo ausente ou inválido mantém a última lista."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.live = LiveAllowList(AllowList.empty())
        self._seen: str | None = None
        self._problem = ""

    def reload(self) -> None:
        try:
            with open(self.path, encoding="utf-8") as f:
                text = f.read()
            if text == self._seen:
                self._problem = ""
                return
            new = parse_allow_list(text)
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            problem = f"{type(exc).__name__}: {exc}"
            if problem != self._problem:
                log("lista de destinos ilegível; segue a que está em uso:", problem)
            self._problem = problem
            return
        cut = self.live.replace(new)
        self._seen, self._problem = text, ""
        log(f"lista de destinos aplicada: {len(new.hosts)} destino(s), {cut} conexão(ões) cortada(s)")

    async def watch(self) -> None:
        while True:
            await asyncio.sleep(RELOAD_SECONDS)
            self.reload()


def port_from_env() -> int:
    return int(os.environ.get("LISTEN_PORT", "15500"))


async def run() -> None:
    path = os.environ.get("ALLOWED_HOSTS_FILE", "")
    if not path:
        await serve("127.0.0.1", port_from_env(), allow_list_from_env(), log=log)
        return
    source = AllowListFile(path)
    source.reload()
    # se um dos dois parar, o processo sai e o kubelet o religa: proxy no ar com lista parada, não
    await asyncio.gather(serve("127.0.0.1", port_from_env(), source.live, log=log), source.watch())


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
