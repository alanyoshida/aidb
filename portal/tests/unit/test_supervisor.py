"""Unitários do supervisor (task 4.2; tasks 2.1/2.2/2.3 do perfil de runtime):
backoff, mudança de arquivos, decisões, e subida do agente dirigida pelo perfil."""

import hashlib
import json
import os
import time

import pytest

from afsupervisor import supervisor as _supervisor_module
from afsupervisor.supervisor import Supervisor as _RealSupervisor
from afsupervisor.supervisor import (
    app_entry_exists,
    backoff_seconds,
    dir_signature,
    load_agent_profile,
)

FAKE_PROFILE = {
    "command": ["opencode", "serve", "--hostname", "127.0.0.1", "--port", "4097"],
    "cwd": "/opencode-config",
    "harness_port": 4096,
    "harness_auth": "supervisor-proxy",
    "harness_backend_port": 4097,
    "backend_password_env": "OPENCODE_SERVER_PASSWORD",
}
HARNESS_TOKEN = "token-de-teste-do-sistema"
# O container só conhece o resumo do token (change keep-harness-token-out-of-container).
HARNESS_DIGEST = hashlib.sha256(HARNESS_TOKEN.encode()).hexdigest()
DIGEST_ENV = "AIDB_HARNESS_TOKEN_SHA256"


class FakeProxy:
    """Registra as chamadas que subiriam o proxy autenticador, sem abrir porta."""

    def __init__(self):
        self.calls: list[tuple] = []

    def __call__(self, token_digest, listen_port, backend_port, backend_password):
        self.calls.append((token_digest, listen_port, backend_port, backend_password))
        return object()


def Supervisor(*args, **kwargs):
    """O supervisor real, com o resumo do token e um proxy falso por padrão: sem o resumo ele
    (corretamente) não sobe agente nenhum, e os testes abaixo que não são sobre autenticação
    não devem abrir porta de verdade."""
    kwargs.setdefault("harness_token_digest", HARNESS_DIGEST)
    kwargs.setdefault("proxy_starter", FakeProxy())
    return _RealSupervisor(*args, **kwargs)


@pytest.fixture(autouse=True)
def _pid_file(tmp_path, monkeypatch):
    path = tmp_path / "aidb-app.pid"
    monkeypatch.setattr(_supervisor_module, "APP_PID_FILE", str(path))
    return path


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    """`start()` muda a permissão de `~/.config/opencode`: nunca a pasta de quem roda os testes."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))

class FakeRunner:
    def __init__(self):
        self.spawned: list[tuple[list, str | None]] = []
        self.preexec_fns: list = []
        self.envs: list = []
        self.killed: list[int] = []
        self.dead: set[int] = set()
        self._next = 100
        self.ran: list[tuple[list, str | None, float | None]] = []
        self.run_result: int | Exception = 0

    def spawn(self, cmd, env=None, cwd=None, preexec_fn=None):
        self._next += 1
        self.spawned.append((cmd, cwd))
        self.envs.append(env)
        self.preexec_fns.append(preexec_fn)
        return self._next

    def run(self, cmd, cwd=None, timeout=None):
        self.ran.append((cmd, cwd, timeout))
        if isinstance(self.run_result, Exception):
            raise self.run_result
        return self.run_result

    def alive(self, pid):
        return pid not in self.dead

    def reap_orphans(self):
        return 0

    def kill(self, pid):
        self.killed.append(pid)
        self.dead.add(pid)


def test_backoff_exponencial_com_teto():
    assert backoff_seconds(0) == 1.0
    assert backoff_seconds(1) == 1.0
    assert backoff_seconds(2) == 2.0
    assert backoff_seconds(3) == 4.0
    assert backoff_seconds(10) == 30.0  # cap


def test_assinatura_muda_quando_arquivo_muda(tmp_path):
    (tmp_path / "main.py").write_text("print('v1')\n")
    sig1 = dir_signature(str(tmp_path))
    time.sleep(0.01)
    (tmp_path / "main.py").write_text("print('v2 agora maior')\n")
    sig2 = dir_signature(str(tmp_path))
    assert sig1 != sig2


def test_supervisor_sobe_placeholder_sem_app(tmp_path):
    runner = FakeRunner()
    sup = Supervisor(runner=runner, workspace=str(tmp_path), app_port=8080, agent_profile=FAKE_PROFILE)
    sup.start_harness()
    sup.start_app()
    assert sup.harness_pid is not None
    # placeholder: comando python -c com o código do placeholder
    cmds = [c for c, _ in runner.spawned]
    assert any("-c" in c for c in cmds)
    assert not any("main.py" in c for c in cmds)


def test_supervisor_sobe_agente_conforme_o_perfil(tmp_path):
    """Task 2.1: comando e cwd do harness vêm do perfil, não de constante embutida."""
    runner = FakeRunner()
    sup = Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=FAKE_PROFILE)
    sup.start_harness()
    assert sup.harness_pid is not None
    assert sup.harness_failed is False
    cmd, cwd = runner.spawned[0]
    assert cmd == FAKE_PROFILE["command"]
    assert cwd == FAKE_PROFILE["cwd"]


def test_supervisor_outro_perfil_sobe_outro_comando(tmp_path):
    """Conjunto de perfis extensível: trocar o perfil troca o comando sem tocar o supervisor."""
    runner = FakeRunner()
    outro_perfil = {"command": ["um-outro-agente", "serve"], "cwd": "/outro-config", "harness_auth": "token-env"}
    sup = Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=outro_perfil)
    sup.start_harness()
    cmd, cwd = runner.spawned[0]
    assert cmd == ["um-outro-agente", "serve"]
    assert cwd == "/outro-config"


def test_supervisor_sandboxed_instala_confinamento_antes_do_spawn_do_agente(tmp_path):
    """Task 6.1: em modo sandboxed, o confinamento é passado como preexec_fn
    (roda no filho, entre o fork e o exec) — nunca no processo do supervisor."""
    runner = FakeRunner()
    sup = Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=FAKE_PROFILE, execution_mode="sandboxed")
    sup.start_harness()
    assert sup.harness_failed is False
    assert sup.harness_pid is not None
    assert runner.preexec_fns[0] is not None


def test_supervisor_sandboxed_confinamento_falha_impede_subida_do_agente(tmp_path, monkeypatch):
    """Task 6.2: confinamento sandboxed que falha é falha explícita — mesmo
    contrato de perfil ausente, nunca sobe o agente menos confinado."""

    class FailingRunner(FakeRunner):
        def spawn(self, cmd, env=None, cwd=None, preexec_fn=None):
            if preexec_fn is not None:
                raise OSError("landlock_restrict_self")
            return super().spawn(cmd, env=env, cwd=cwd, preexec_fn=preexec_fn)

    runner = FailingRunner()
    sup = Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=FAKE_PROFILE, execution_mode="sandboxed")
    sup.start_harness()
    assert sup.harness_failed is True
    assert sup.harness_pid is None


def test_supervisor_reduced_e_legacy_sobem_sem_confinamento(tmp_path):
    """Task 6.3: regressão da etapa 1 — modos reduced/legacy continuam subindo
    o agente sem seccomp/Landlock (preexec_fn=None)."""
    for mode in ("reduced", "legacy"):
        runner = FakeRunner()
        sup = Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=FAKE_PROFILE, execution_mode=mode)
        sup.start_harness()
        assert sup.harness_failed is False
        assert sup.harness_pid is not None
        assert runner.preexec_fns[0] is None


def test_supervisor_sem_perfil_nao_sobe_agente_nenhum(tmp_path):
    """Task 2.2: perfil ausente é falha explícita, nunca um agente embutido."""
    runner = FakeRunner()
    sup = Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=None)
    sup.start_harness()
    assert sup.harness_pid is None
    assert sup.harness_failed is True
    assert runner.spawned == []


def test_load_agent_profile_caminho_ausente_devolve_none():
    assert load_agent_profile(None) is None
    assert load_agent_profile("") is None


def test_load_agent_profile_arquivo_inexistente_devolve_none(tmp_path):
    assert load_agent_profile(str(tmp_path / "nao-existe.json")) is None


def test_load_agent_profile_json_invalido_devolve_none(tmp_path):
    bad = tmp_path / "ruim.json"
    bad.write_text("{nao e json valido")
    assert load_agent_profile(str(bad)) is None


def test_load_agent_profile_le_perfil_valido(tmp_path):
    good = tmp_path / "perfil.json"
    good.write_text(json.dumps(FAKE_PROFILE))
    assert load_agent_profile(str(good)) == FAKE_PROFILE


def test_supervisor_run_forever_nao_falha_sem_perfil_e_app_sobe(tmp_path, monkeypatch):
    """Task 2.3: app gerada/placeholder sobem independentemente do perfil do agente."""
    app = tmp_path / "app"
    app.mkdir()
    (app / "main.py").write_text("print('oi')\n")
    runner = FakeRunner()
    sup = Supervisor(runner=runner, workspace=str(tmp_path), app_port=9000, agent_profile=None)

    calls = {"n": 0}

    def fake_sleep(_):
        calls["n"] += 1
        if calls["n"] > 1:
            raise KeyboardInterrupt

    monkeypatch.setattr(time, "sleep", fake_sleep)
    try:
        sup.run_forever(poll_interval=0)
    except KeyboardInterrupt:
        pass
    assert sup.harness_failed is True
    assert sup.app_pid is not None
    assert "main.py" in str(runner.spawned[-1][0][-1])


def test_supervisor_sobe_app_e_detecta_mudanca(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    (app / "main.py").write_text("print('oi')\n")
    runner = FakeRunner()
    sup = Supervisor(runner=runner, workspace=str(tmp_path), app_port=9000)
    sup.start_app()
    assert ("main.py", str(app)) in [(os.path.basename(c[0][1]) if len(c) > 1 else None, c[1]) for c in runner.spawned]
    # muda arquivo -> poll reinicia a app
    before = len(runner.spawned)
    (app / "main.py").write_text("print('novo')\n")
    sup.poll()
    assert len(runner.spawned) == before + 1
    # e matou a anterior
    assert len(runner.killed) == 1


def test_supervisor_reinicia_app_morta_com_contagem(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    (app / "main.py").write_text("print('oi')\n")
    runner = FakeRunner()
    sup = Supervisor(runner=runner, workspace=str(tmp_path), app_port=9000)
    sup.start_app()
    first_pid = sup.app_pid
    runner.dead.add(first_pid)  # app "morre"
    sup.poll()
    assert sup.app_failures == 1
    assert sup.app_pid not in (None, first_pid)


def test_supervisor_volta_ao_placeholder_quando_app_removida(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    (app / "main.py").write_text("print('oi')\n")
    runner = FakeRunner()
    sup = Supervisor(runner=runner, workspace=str(tmp_path), app_port=9000)
    sup.start_app()
    assert "main.py" in str(runner.spawned[-1])
    (app / "main.py").unlink()
    sup.poll()
    cmds = [c for c, _ in runner.spawned]
    assert any("-c" in c for c in cmds[-1:])  # último spawn é o placeholder


def test_supervisor_troca_placeholder_pela_app_quando_ela_aparece(tmp_path):
    runner = FakeRunner()
    sup = Supervisor(runner=runner, workspace=str(tmp_path), app_port=9000)
    sup.start_app()
    assert sup.is_placeholder
    # app aparece no workspace -> próximo poll a sobe no lugar do placeholder
    app = tmp_path / "app"
    app.mkdir()
    (app / "main.py").write_text("print('surgiu')\n")
    sup.poll()
    assert not sup.is_placeholder
    assert "main.py" in str(runner.spawned[-1][0][-1])


# --- bootstrap do OpenSpec (change add-openspec-to-system-container, task 2.1) ---

def test_openspec_workspace_vazio_faz_init_em_pt_br(tmp_path):
    runner = FakeRunner()
    sup = Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=FAKE_PROFILE)
    assert sup.ensure_openspec() == "init"
    cmd, cwd, timeout = runner.ran[0]
    assert cmd == ["openspec", "init", "--tools", "opencode", "--language", "pt-BR", str(tmp_path)]
    assert cwd == str(tmp_path) and timeout == 30


def test_openspec_workspace_inicializado_faz_update(tmp_path):
    (tmp_path / "openspec" / "changes" / "minha-change").mkdir(parents=True)
    runner = FakeRunner()
    sup = Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=FAKE_PROFILE)
    assert sup.ensure_openspec() == "update"
    assert runner.ran[0][0] == ["openspec", "update", str(tmp_path)]


def test_openspec_roda_antes_do_harness(tmp_path, monkeypatch):
    import afsupervisor.supervisor as mod

    order = []
    runner = FakeRunner()
    sup = Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=FAKE_PROFILE)
    monkeypatch.setattr(sup, "ensure_openspec", lambda: order.append("openspec"))
    monkeypatch.setattr(sup, "start_harness", lambda: order.append("harness"))
    monkeypatch.setattr(sup, "start_app", lambda: order.append("app"))
    monkeypatch.setattr(mod.time, "sleep", lambda _s: (_ for _ in ()).throw(KeyboardInterrupt()))
    try:
        sup.run_forever()
    except KeyboardInterrupt:
        pass
    assert order == ["openspec", "harness", "app"]


def test_openspec_falha_ou_timeout_nao_impede_o_harness(tmp_path, capsys):
    import subprocess

    for erro in (subprocess.TimeoutExpired(["openspec"], 30), FileNotFoundError("openspec"), 1):
        runner = FakeRunner()
        runner.run_result = erro
        sup = Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=FAKE_PROFILE)
        assert sup.ensure_openspec() == "failed"
        sup.start_harness()
        assert sup.harness_pid is not None and not sup.harness_failed
    assert "openspec init" in capsys.readouterr().err


def test_openspec_liga_comandos_do_workspace_no_diretorio_global_do_opencode(tmp_path, monkeypatch):
    """O opencode do sistema roda em /opencode-config (fora do workspace, para o agente não
    alterar a própria config) e por isso não lê `/workspace/.opencode/`. Só os comandos são
    expostos, pelo diretório global de comandos do opencode — nunca a config do projeto."""
    home = tmp_path / "home"
    ws = tmp_path / "ws"
    (ws / ".opencode" / "commands").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    sup = Supervisor(runner=FakeRunner(), workspace=str(ws), agent_profile=FAKE_PROFILE)
    assert sup.ensure_openspec() == "init"
    link = home / ".config" / "opencode" / "commands"
    assert link.is_symlink() and os.readlink(link) == str(ws / ".opencode" / "commands")
    # idempotente em reinícios
    assert sup.ensure_openspec() in ("init", "update")
    assert link.is_symlink()


def test_openspec_nao_sobrescreve_diretorio_global_real(tmp_path, monkeypatch):
    home = tmp_path / "home"
    real = home / ".config" / "opencode" / "commands"
    real.mkdir(parents=True)
    (real / "meu.md").write_text("x")
    ws = tmp_path / "ws"
    (ws / ".opencode" / "commands").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    Supervisor(runner=FakeRunner(), workspace=str(ws), agent_profile=FAKE_PROFILE).ensure_openspec()
    assert not real.is_symlink() and (real / "meu.md").exists()


def _start(ws, profile=FAKE_PROFILE):
    sup = Supervisor(runner=FakeRunner(), workspace=str(ws), agent_profile=profile)
    sup.start()
    return sup


def test_config_global_do_opencode_fica_so_para_leitura(tmp_path):
    """Com a pasta gravável, o opencode instala um pacote do npm na primeira conversa e não para
    mais (change opencode-sem-npm-e-glm-no-broker)."""
    config = tmp_path / "home" / ".config" / "opencode"
    sup = _start(tmp_path / "ws")
    assert sup.harness_pid is not None
    assert config.stat().st_mode & 0o777 == 0o555


def test_config_so_para_leitura_nao_impede_expor_os_comandos(tmp_path):
    """Os comandos podem surgir só num reinício, com a pasta já travada pela subida anterior."""
    ws = tmp_path / "ws"
    config = tmp_path / "home" / ".config" / "opencode"
    _start(ws)
    (ws / ".opencode" / "commands").mkdir(parents=True)
    _start(ws)
    assert os.readlink(config / "commands") == str(ws / ".opencode" / "commands")
    assert config.stat().st_mode & 0o777 == 0o555


def test_config_do_opencode_nao_e_criada_para_outro_agente(tmp_path):
    _start(tmp_path / "ws", {**FAKE_PROFILE, "command": ["python3", "-m", "shim"]})
    assert not (tmp_path / "home" / ".config" / "opencode").exists()


def test_falha_ao_travar_a_config_nao_impede_o_harness(tmp_path, monkeypatch, capsys):
    def recusa(*_a, **_k):
        raise PermissionError("recusado")

    monkeypatch.setattr(_supervisor_module.os, "chmod", recusa)
    assert _start(tmp_path / "ws").harness_pid is not None
    assert "só para leitura" in capsys.readouterr().err


def test_supervisor_so_implantacao_sobe_so_a_app(tmp_path):
    """change add-deploy-only-system, tarefa 2.1: sem harness e sem OpenSpec, só a app."""
    app = tmp_path / "app"
    app.mkdir()
    (app / "main.py").write_text("print('app')\n")
    runner = FakeRunner()
    sup = Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=FAKE_PROFILE,
                     system_kind="deploy_only")
    sup.start()
    assert sup.harness_pid is None
    assert runner.ran == [], "nenhum comando de preparação (OpenSpec) roda"
    assert len(runner.spawned) == 1
    cmd, cwd = runner.spawned[0]
    assert cmd[-1] == "main.py" and cwd == str(app)
    assert not (tmp_path / "openspec").exists()


def test_supervisor_com_agente_continua_subindo_harness(tmp_path):
    runner = FakeRunner()
    sup = Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=FAKE_PROFILE)
    sup.start()
    assert sup.harness_pid is not None
    assert any(cmd == FAKE_PROFILE["command"] for cmd, _ in runner.spawned)


def test_supervisor_grava_o_pid_da_app_a_cada_subida(tmp_path, _pid_file):
    """O portal compara o PID antes e depois de implantar (add-deploy-only-system, D5)."""
    runner = FakeRunner()
    sup = Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=FAKE_PROFILE, system_kind="deploy_only")
    sup.start()
    assert _pid_file.read_text().split() == [str(sup.app_pid), "placeholder"]
    (tmp_path / "app").mkdir(exist_ok=True)
    (tmp_path / "app" / "main.py").write_text("print('app')\n")
    sup.poll()
    assert _pid_file.read_text().split() == [str(sup.app_pid), "app"]


def _placeholder_text(tmp_path, system_kind: str) -> str:
    """Sobe o código do placeholder de verdade e lê a página com um token legado válido."""
    import base64
    import hashlib
    import hmac
    import socket
    import subprocess
    import sys
    import urllib.request

    runner = FakeRunner()
    sup = Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=FAKE_PROFILE,
                     system_kind=system_kind)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        sup.app_port = s.getsockname()[1]
    sup.start_app()
    cmd = next(c for c, _ in runner.spawned if "-c" in c)
    secret = "segredo-de-teste"
    body = base64.urlsafe_b64encode(json.dumps({"exp": time.time() + 60}).encode()).decode().rstrip("=")
    token = body + "." + hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    proc = subprocess.Popen([sys.executable, *cmd[1:]], env={**os.environ, "APP_IDENTITY_SECRET": secret})
    try:
        for _ in range(50):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{sup.app_port}/?t={token}", timeout=1) as r:
                    return r.read().decode()
            except OSError:
                time.sleep(0.1)
        raise AssertionError("placeholder não respondeu")
    finally:
        proc.kill()
        proc.wait()


def test_placeholder_de_sistema_com_agente_aponta_para_o_chat(tmp_path):
    text = _placeholder_text(tmp_path, "agent")
    assert "ainda nao gerada" in text and "chat do portal" in text


def test_placeholder_de_sistema_so_implantacao_aponta_para_a_tela_da_app(tmp_path):
    text = _placeholder_text(tmp_path, "deploy_only")
    assert "chat" not in text
    assert "nenhuma versao implantada" in text and "tela da app" in text


_ORPHAN_SCRIPT = r"""
import ctypes, os, subprocess, sys, time
sys.path.insert(0, sys.argv[1])
from afsupervisor.supervisor import ProcessRunner

# subreaper: os órfãos dos descendentes viram filhos deste processo, como no PID 1 de um container
assert ctypes.CDLL(None, use_errno=True).prctl(36, 1, 0, 0, 0) == 0  # PR_SET_CHILD_SUBREAPER
runner = ProcessRunner()
tracked = runner.spawn([sys.executable, "-c", "import sys; sys.exit(3)"])
# o filho cria um neto e sai na hora; o neto sai logo depois, órfão
subprocess.run(["sh", "-c", "(sleep 0.3; exit 0) & exit 0"])
time.sleep(1.5)

def zombies():
    out = []
    for e in os.listdir("/proc"):
        if e.isdigit():
            try:
                st = open(f"/proc/{e}/stat").read()
            except OSError:
                continue
            f = st[st.rfind(")") + 2:].split()
            if f[0] == "Z" and int(f[1]) == os.getpid():
                out.append(int(e))
    return out

before = zombies()
reaped = runner.reap_orphans()
after = zombies()
print(len(before), reaped, after == [tracked], runner._children[tracked].poll())
"""


def test_supervisor_recolhe_orfaos_sem_tocar_nos_filhos_registrados():
    """Os processos que o agente abandona viram filhos do PID 1 (o supervisor) e ficavam zumbis
    para sempre. O supervisor recolhe só os que não registrou: o status de saída dos registrados
    (que alive() consulta) fica intacto."""
    import pathlib
    import subprocess
    import sys

    base_image = pathlib.Path(__file__).parents[3] / "base-image"
    out = subprocess.run([sys.executable, "-c", _ORPHAN_SCRIPT, str(base_image)],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    zumbis_antes, recolhidos, so_o_registrado_sobra, status_registrado = out.stdout.split()
    assert int(zumbis_antes) == 2  # o neto órfão e o filho registrado que já saiu
    assert int(recolhidos) == 1
    assert so_o_registrado_sobra == "True"
    assert status_registrado == "3"


# --- espera dos endpoints MCP antes do agente (change agent-db-access-via-mcp-only, D8) ---

from afsupervisor.supervisor import wait_tcp_ports  # noqa: E402


class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def test_wait_tcp_ports_devolve_vazio_quando_todas_abrem_na_hora():
    clock = _Clock()
    tried = []

    def connect(port):
        tried.append(port)

    assert wait_tcp_ports([15450, 15451], timeout=30, connect=connect, clock=clock, sleep=clock.sleep) == []
    assert tried == [15450, 15451]


def test_wait_tcp_ports_espera_a_porta_que_abre_depois():
    clock = _Clock()

    def connect(port):
        if clock.now < 3:
            raise ConnectionRefusedError

    assert wait_tcp_ports([15450], timeout=30, connect=connect, clock=clock, sleep=clock.sleep) == []
    assert 3 <= clock.now < 30


def test_wait_tcp_ports_desiste_no_tempo_limite_e_lista_as_que_faltaram():
    clock = _Clock()

    def connect(port):
        if port == 15451:
            raise ConnectionRefusedError

    missing = wait_tcp_ports([15450, 15451], timeout=30, connect=connect, clock=clock, sleep=clock.sleep)
    assert missing == [15451]
    assert clock.now >= 30


def test_harness_espera_as_portas_mcp_antes_de_subir(capsys):
    runner = FakeRunner()
    order = []
    profile = dict(FAKE_PROFILE, wait_tcp_ports=[15450])
    sup = Supervisor(runner=runner, agent_profile=profile,
                     port_waiter=lambda ports: order.append(("espera", list(ports))) or [])
    original_spawn = runner.spawn
    runner.spawn = lambda *a, **k: order.append(("spawn",)) or original_spawn(*a, **k)
    sup.start_harness()
    assert order == [("espera", [15450]), ("spawn",)]


def test_harness_sobe_mesmo_com_porta_mcp_fora_do_ar_e_registra(capsys):
    runner = FakeRunner()
    profile = dict(FAKE_PROFILE, wait_tcp_ports=[15450, 15451])
    sup = Supervisor(runner=runner, agent_profile=profile, port_waiter=lambda ports: [15451])
    sup.start_harness()
    assert len(runner.spawned) == 1
    assert "15451" in capsys.readouterr().err


def test_harness_sem_portas_mcp_nao_espera():
    runner = FakeRunner()
    called = []
    sup = Supervisor(runner=runner, agent_profile=FAKE_PROFILE, port_waiter=lambda ports: called.append(ports) or [])
    sup.start_harness()
    assert called == [] and len(runner.spawned) == 1


# ---------- autenticação da API do agente (change authenticate-agent-harness-api) ----------

SHIM_PROFILE = {
    "command": ["python3", "/opt/claude-code-shim/shim.py"],
    "cwd": "/workspace",
    "harness_port": 8091,
    "harness_auth": "token-env",
}


@pytest.mark.parametrize("digest", ["", "abc123", HARNESS_TOKEN, "z" * 64],
                         ids=["ausente", "curto", "token-em-claro", "nao-hex"])
def test_sem_resumo_valido_o_agente_nao_sobe_e_a_app_sobe(tmp_path, capsys, digest):
    runner, proxy = FakeRunner(), FakeProxy()
    sup = Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=FAKE_PROFILE,
                     harness_token_digest=digest, proxy_starter=proxy)
    sup.start()
    assert sup.harness_failed is True and sup.harness_pid is None
    assert proxy.calls == []
    assert not any(cmd == FAKE_PROFILE["command"] for cmd, _ in runner.spawned)
    assert sup.app_pid is not None  # a app (placeholder aqui) sobe do mesmo jeito
    assert DIGEST_ENV in capsys.readouterr().err


@pytest.mark.parametrize("auth", [None, "none", "basic"])
def test_perfil_sem_forma_de_autenticacao_nao_sobe_o_agente(tmp_path, auth):
    """Perfil de um portal anterior à mudança (sem `harness_auth`): a API nunca sobe aberta."""
    profile = {k: v for k, v in FAKE_PROFILE.items() if k != "harness_auth"}
    if auth is not None:
        profile["harness_auth"] = auth
    runner, proxy = FakeRunner(), FakeProxy()
    sup = Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=profile, proxy_starter=proxy)
    sup.start_harness()
    assert sup.harness_failed is True and runner.spawned == [] and proxy.calls == []


def test_agente_atras_do_proxy_recebe_senha_interna_e_nunca_o_token(tmp_path, monkeypatch):
    monkeypatch.setenv(DIGEST_ENV, HARNESS_DIGEST)  # mesmo que sobre no ambiente
    runner, proxy = FakeRunner(), FakeProxy()
    sup = Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=FAKE_PROFILE, proxy_starter=proxy)
    sup.start_harness()
    env = runner.envs[0]
    assert DIGEST_ENV not in env
    assert HARNESS_TOKEN not in env.values() and HARNESS_DIGEST not in env.values()
    password = env["OPENCODE_SERVER_PASSWORD"]
    assert len(password) >= 32 and password != HARNESS_TOKEN
    # o proxy atende a porta do harness com o resumo do token e fala com a porta interna com a senha
    assert proxy.calls == [(HARNESS_DIGEST, 4096, 4097, password)]
    assert sup.harness_proxy is not None and sup.harness_failed is False


def test_senha_interna_muda_a_cada_boot(tmp_path):
    passwords = set()
    for _ in range(3):
        runner = FakeRunner()
        Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=FAKE_PROFILE).start_harness()
        passwords.add(runner.envs[0]["OPENCODE_SERVER_PASSWORD"])
    assert len(passwords) == 3


def test_agente_que_confere_o_token_recebe_so_o_resumo_e_nao_ha_proxy(tmp_path):
    runner, proxy = FakeRunner(), FakeProxy()
    sup = Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=SHIM_PROFILE, proxy_starter=proxy)
    sup.start_harness()
    assert runner.envs[0][DIGEST_ENV] == HARNESS_DIGEST
    assert HARNESS_TOKEN not in runner.envs[0].values()
    assert proxy.calls == [] and sup.harness_failed is False


def test_proxy_que_nao_sobe_e_falha_explicita(tmp_path):
    def broken(*args):
        raise OSError("address already in use")

    sup = Supervisor(runner=FakeRunner(), workspace=str(tmp_path), agent_profile=FAKE_PROFILE, proxy_starter=broken)
    sup.start_harness()
    assert sup.harness_failed is True and sup.harness_proxy is None


def test_proxy_so_sobe_depois_do_spawn_do_agente(tmp_path):
    """O confinamento do agente roda entre fork e exec; o supervisor só pode ganhar threads depois."""
    order = []

    class Runner(FakeRunner):
        def spawn(self, cmd, env=None, cwd=None, preexec_fn=None):
            order.append("spawn")
            return super().spawn(cmd, env=env, cwd=cwd, preexec_fn=preexec_fn)

    sup = Supervisor(runner=Runner(), workspace=str(tmp_path), agent_profile=FAKE_PROFILE,
                     execution_mode="sandboxed", proxy_starter=lambda *a: order.append("proxy") or object())
    sup.start_harness()
    assert order == ["spawn", "proxy"]


def _app(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    (app / "main.py").write_text("print('oi')")


@pytest.mark.parametrize("mode", ["legacy", "reduced", "sandboxed"])
def test_app_gerada_nunca_herda_o_token(tmp_path, monkeypatch, mode):
    monkeypatch.setenv(DIGEST_ENV, HARNESS_DIGEST)
    _app(tmp_path)
    runner = FakeRunner()
    sup = Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=FAKE_PROFILE, execution_mode=mode)
    sup.start_app()
    env = runner.envs[-1]
    assert DIGEST_ENV not in env and HARNESS_DIGEST not in env.values()
    assert env["PORT"] == "8080"


def test_app_sandboxed_sobe_pelo_lancador_que_nega_as_portas_do_harness(tmp_path):
    import sys

    _app(tmp_path)
    runner = FakeRunner()
    sup = Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=FAKE_PROFILE, execution_mode="sandboxed")
    sup.start_app()
    cmd, cwd = runner.spawned[-1]
    assert cmd[:5] == [sys.executable, "-P", "-m", "afsupervisor.appconfine", "4096,4097"]
    assert cmd[5] == "--" and cmd[-1] == "main.py"
    assert runner.preexec_fns[-1] is None  # nada de Python entre fork e exec com o proxy em threads


def test_app_sandboxed_do_claude_code_nega_a_porta_do_shim(tmp_path):
    _app(tmp_path)
    runner = FakeRunner()
    Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=SHIM_PROFILE,
               execution_mode="sandboxed").start_app()
    assert runner.spawned[-1][0][4] == "8091"


@pytest.mark.parametrize("mode", ["legacy", "reduced"])
def test_app_fora_do_sandboxed_sobe_como_antes(tmp_path, mode):
    _app(tmp_path)
    runner = FakeRunner()
    Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=FAKE_PROFILE, execution_mode=mode).start_app()
    assert runner.spawned[-1][0][-1] == "main.py" and "afsupervisor.appconfine" not in runner.spawned[-1][0]


def test_placeholder_e_sistema_sem_agente_nao_usam_o_lancador(tmp_path):
    runner = FakeRunner()
    Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=FAKE_PROFILE,
               execution_mode="sandboxed").start_app()  # sem app: placeholder
    assert "afsupervisor.appconfine" not in runner.spawned[-1][0]
    _app(tmp_path)
    runner = FakeRunner()
    Supervisor(runner=runner, workspace=str(tmp_path), agent_profile=None, execution_mode="sandboxed",
               system_kind="deploy_only").start_app()
    assert "afsupervisor.appconfine" not in runner.spawned[-1][0]


def test_main_entrega_o_resumo_ao_supervisor_tira_do_ambiente_e_fica_nao_dumpable(monkeypatch):
    seen = {}

    class _Sup:
        def __init__(self, **kwargs):
            seen.update(kwargs)
            seen["env_at_start"] = os.environ.get(DIGEST_ENV)

        def run_forever(self):
            pass

    monkeypatch.setenv(DIGEST_ENV, HARNESS_DIGEST)
    monkeypatch.setattr(_supervisor_module, "Supervisor", _Sup)
    monkeypatch.setattr(_supervisor_module.harness_auth, "set_non_dumpable", lambda: seen.setdefault("nd", True))
    _supervisor_module.main()
    assert seen["harness_token_digest"] == HARNESS_DIGEST
    assert seen["env_at_start"] is None and seen["nd"] is True


def test_token_em_claro_na_env_antiga_nao_e_lido(monkeypatch):
    """`AIDB_HARNESS_TOKEN` (entrega anterior) não é mais um caminho: o supervisor a ignora."""
    seen = {}

    class _Sup:
        def __init__(self, **kwargs):
            seen.update(kwargs)

        def run_forever(self):
            pass

    monkeypatch.delenv(DIGEST_ENV, raising=False)
    monkeypatch.setenv("AIDB_HARNESS_TOKEN", HARNESS_TOKEN)
    monkeypatch.setattr(_supervisor_module, "Supervisor", _Sup)
    monkeypatch.setattr(_supervisor_module.harness_auth, "set_non_dumpable", lambda: True)
    _supervisor_module.main()
    assert seen["harness_token_digest"] == ""


def test_resumo_em_maiusculas_ou_com_espacos_e_aceito(tmp_path):
    sup = Supervisor(runner=FakeRunner(), workspace=str(tmp_path), agent_profile=FAKE_PROFILE,
                     harness_token_digest=f"  {HARNESS_DIGEST.upper()}\n")
    assert sup.harness_token_digest == HARNESS_DIGEST
