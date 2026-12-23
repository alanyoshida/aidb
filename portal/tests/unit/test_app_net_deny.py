"""Regra de rede da app gerada no modo sandboxed (change authenticate-agent-harness-api, D5).

Teste real, contra o Landlock do kernel, pelo lançador `afsupervisor.appconfine` (um processo
próprio, como o supervisor o usa); pulado em host sem direitos de rede no Landlock."""

import os
import socket
import subprocess
import sys
import time

import pytest

from afsupervisor import sandbox

BASE_IMAGE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "base-image"))

needs_landlock_net = pytest.mark.skipif(
    sandbox.landlock_abi() < 4, reason="Landlock sem direitos de rede neste host (ABI < 4)"
)

PROBE = """
import socket, sys
def try_connect(port):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=2).close()
        return "conectou"
    except PermissionError:
        return "negado"
def try_environ(pid):
    try:
        return "leu:" + open(f"/proc/{pid}/environ", "rb").read().decode(errors="replace")
    except PermissionError:
        return "negado"
denied, free, outsider = (int(a) for a in sys.argv[1:4])
print(try_connect(denied), try_connect(free), try_environ(outsider))
# a regra vale também para o que a app criar
import subprocess
print(subprocess.run([sys.executable, "-c",
    "import socket\\ntry:\\n socket.create_connection(('127.0.0.1', %d), timeout=2); print('conectou')\\n"
    "except PermissionError: print('negado')" % denied], capture_output=True, text=True).stdout.strip())
open(sys.argv[4], "w").write("fs livre")
"""


def _listener() -> socket.socket:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(8)
    return s


def _launch(ports: str, *command: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONPATH": BASE_IMAGE_DIR}
    return subprocess.run(
        [sys.executable, "-P", "-m", "afsupervisor.appconfine", ports, "--", *command],
        capture_output=True, text=True, timeout=60, env=env,
    )


@needs_landlock_net
def test_app_confinada_nao_alcanca_a_porta_do_harness_nem_o_ambiente_dos_outros(tmp_path):
    denied, free = _listener(), _listener()
    # processo "de fora" (como o agente ou um exec), com um segredo no ambiente
    outsider = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                                env={"OPENCODE_SERVER_PASSWORD": "senha-interna"})
    try:
        time.sleep(0.2)
        marker = tmp_path / "escrita.txt"
        result = _launch(
            str(denied.getsockname()[1]), sys.executable, "-c", PROBE,
            str(denied.getsockname()[1]), str(free.getsockname()[1]), str(outsider.pid), str(marker),
        )
        assert result.returncode == 0, result.stderr
        first, child = result.stdout.strip().splitlines()
        assert first == "negado conectou negado"
        assert child == "negado"
        assert marker.read_text() == "fs livre"  # filesystem da app não é restringido
    finally:
        outsider.kill()
        denied.close()
        free.close()


@needs_landlock_net
def test_sem_o_lancador_a_mesma_sondagem_alcanca_tudo(tmp_path):
    """Controle: prova que o teste acima mede a regra, e não um ambiente que já negava."""
    denied, free = _listener(), _listener()
    outsider = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                                env={"OPENCODE_SERVER_PASSWORD": "senha-interna"})
    try:
        time.sleep(0.2)
        result = subprocess.run(
            [sys.executable, "-c", PROBE, str(denied.getsockname()[1]), str(free.getsockname()[1]),
             str(outsider.pid), str(tmp_path / "x")], capture_output=True, text=True, timeout=30,
        )
        first, child = result.stdout.strip().splitlines()
        assert first.startswith("conectou conectou leu:") and "senha-interna" in first
        assert child == "conectou"
    finally:
        outsider.kill()
        denied.close()
        free.close()


def test_falha_ao_instalar_a_regra_nao_executa_a_app(monkeypatch, capsys):
    from afsupervisor import appconfine

    executed = []
    monkeypatch.setattr(appconfine.os, "execvp", lambda *a: executed.append(a))

    def boom(ports):
        raise OSError(1, "landlock_restrict_self(app)")

    monkeypatch.setattr(appconfine.sandbox, "apply_app_net_deny", boom)
    assert appconfine.main(["4096,4097", "--", "python", "main.py"]) == 1
    assert executed == []
    assert "app não iniciada" in capsys.readouterr().err


def test_host_sem_direitos_de_rede_avisa_e_executa_a_app(monkeypatch, capsys):
    from afsupervisor import appconfine

    executed = []
    monkeypatch.setattr(appconfine.os, "execvp", lambda *a: executed.append(a))
    monkeypatch.setattr(appconfine.sandbox, "apply_app_net_deny", lambda ports: False)
    appconfine.main(["4096,4097", "--", "python", "main.py"])
    assert executed == [("python", ["python", "main.py"])]
    assert "sem a regra" in capsys.readouterr().err


def test_apply_app_net_deny_sem_suporte_nao_instala_nada(monkeypatch):
    monkeypatch.setattr(sandbox, "landlock_abi", lambda: 3)
    assert sandbox.apply_app_net_deny([4096]) is False


@pytest.mark.parametrize("argv", [[], ["4096"], ["4096", "--"], ["--", "python"], ["x,y", "--", "python"]])
def test_lancador_recusa_argumentos_invalidos(argv, monkeypatch):
    from afsupervisor import appconfine

    monkeypatch.setattr(appconfine.os, "execvp", lambda *a: pytest.fail("não deveria executar"))
    assert appconfine.main(argv) == 2


@pytest.mark.skipif(os.geteuid() == 0, reason="root pode ter CAP_SYS_PTRACE, que ignora a proteção")
def test_processo_nao_dumpable_esconde_o_ambiente_de_processos_do_mesmo_usuario():
    """`set_non_dumpable` é o que protege o token no ambiente inicial do supervisor e do shim."""
    code = ("import sys, time; sys.path.insert(0, %r); from afsupervisor import harness_auth; "
            "print(harness_auth.set_non_dumpable(), flush=True); time.sleep(60)" % BASE_IMAGE_DIR)
    proc = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True,
                            env={**os.environ, "AIDB_HARNESS_TOKEN": "segredo"})
    try:
        assert proc.stdout.readline().strip() == "True"
        with pytest.raises(PermissionError):
            open(f"/proc/{proc.pid}/environ", "rb").read()
    finally:
        proc.kill()
