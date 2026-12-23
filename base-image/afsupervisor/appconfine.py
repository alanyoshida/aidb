"""Lançador da app gerada no modo `sandboxed` (change authenticate-agent-harness-api, D5).

    python -P -m afsupervisor.appconfine 4096,4097 -- <comando da app...>

Aplica a este processo a regra de rede que nega conexão TCP às portas da API do agente e então
troca a si mesmo pelo comando da app (`exec`): a regra é herdada pela app e por tudo que ela criar,
e não pode ser desfeita. É um processo próprio, e não um `preexec_fn` do supervisor, porque o
supervisor tem threads (o proxy do harness) e rodar código Python entre `fork` e `exec` num
processo com threads pode travar.

Erro ao instalar a regra: sai com código 1 sem executar a app (o supervisor tenta de novo com o
backoff normal). Kernel com Landlock sem direitos de rede: avisa e executa a app sem a regra, como
já acontece com o confinamento de rede do agente.
"""

import os
import sys

from . import sandbox


def main(argv: list[str]) -> int:
    try:
        sep = argv.index("--")
        ports = [int(p) for p in argv[0].split(",") if p] if sep == 1 else None
        command = argv[sep + 1:]
    except ValueError:
        ports, command = None, []
    if ports is None or not command:
        print("uso: appconfine <porta[,porta...]> -- <comando...>", file=sys.stderr)
        return 2
    try:
        installed = sandbox.apply_app_net_deny(ports)
    except Exception as exc:  # noqa: BLE001 - qualquer falha aqui é "não suba a app desprotegida"
        print(f"[afsupervisor] regra de rede da app falhou ({exc!r}); app não iniciada", file=sys.stderr)
        return 1
    if not installed:
        print("[afsupervisor] Landlock sem direitos de rede neste host: app sobe sem a regra que "
              "nega as portas do harness", file=sys.stderr)
    os.execvp(command[0], command)
    return 1  # inalcançável: execvp só volta por exceção


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
