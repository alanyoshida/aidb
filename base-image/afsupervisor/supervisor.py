"""Supervisor do container de sistema (PID 1) — ADR 0003, ADR 0018.

Responsabilidades:
- subir o agente conforme o perfil de runtime (capability agent-runtime)
  apontado por AIDB_AGENT_PROFILE — o supervisor não embute comando, cwd nem
  porta de nenhum agente específico;
- gerir a app gerada em /workspace/app: sobe `python main.py` (cwd=app),
  reinicia com backoff em falha e reinicia quando arquivos mudam;
- servir um placeholder na porta da app enquanto não há app gerada, para a
  rota do edge responder com estado honesto.

Lógica de decisão (backoff, assinatura de mudança) é funções puras testáveis;
a classe Supervisor orquestra subprocessos via ProcessRunner (fake nos testes).
"""

import json
import os
import secrets
import signal
import socket
import subprocess
import sys
import time

from . import harness_auth


def load_agent_profile(path: str | None) -> dict | None:
    """Carrega o perfil de runtime do agente do caminho em AIDB_AGENT_PROFILE.

    Devolve None quando o caminho não está definido, o arquivo não existe ou
    não é um JSON válido — o chamador trata isso como falha explícita, nunca
    recorrendo silenciosamente a um agente padrão embutido (spec agent-runtime)."""
    if not path:
        return None
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def backoff_seconds(failures: int, base: float = 1.0, cap: float = 30.0) -> float:
    """Backoff exponencial simples: 1s, 2s, 4s, ... cap 30s."""
    return min(cap, base * (2 ** max(0, failures - 1)))


MCP_WAIT_TIMEOUT = 30.0


def _connect_loopback(port: int) -> None:
    with socket.create_connection(("127.0.0.1", port), timeout=1):
        pass


def wait_tcp_ports(ports: list[int], timeout: float = MCP_WAIT_TIMEOUT, connect=_connect_loopback,
                   clock=time.monotonic, sleep=time.sleep, interval: float = 0.5) -> list[int]:
    """Espera cada porta de loopback aceitar conexão, até `timeout` no total; devolve as que
    não ficaram prontas (change agent-db-access-via-mcp-only, D8).

    São os endpoints MCP de banco servidos pelo sidecar: no Docker o sidecar nasce depois do
    container do sistema, e no K8s os containers do Pod sobem sem ordem — sem esta espera, o
    agente marcaria a ferramenta como falha na partida."""
    pending = list(ports)
    deadline = clock() + timeout
    while pending:
        still = []
        for port in pending:
            try:
                connect(port)
            except OSError:
                still.append(port)
        pending = still
        if not pending or clock() >= deadline:
            break
        sleep(interval)
    return pending


APP_PID_FILE = os.environ.get("AIDB_APP_PID_FILE", "/tmp/aidb-app.pid")


def dir_signature(app_dir: str) -> tuple:
    """Assinatura (mtime, size) dos arquivos da app para detecção de mudanças."""
    sig = []
    for root, dirs, files in os.walk(app_dir):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__") and not d.startswith(".")]
        for f in files:
            path = os.path.join(root, f)
            try:
                st = os.stat(path)
                sig.append((path, st.st_mtime_ns, st.st_size))
            except FileNotFoundError:
                continue
    return tuple(sorted(sig))


def app_entry_exists(app_dir: str) -> bool:
    return os.path.isfile(os.path.join(app_dir, "main.py"))


# Texto do placeholder por tipo de sistema: o sistema só implantação não tem chat nem agente,
# a app dele chega por uma versão implantada pela tela da app no portal.
PLACEHOLDER_MESSAGES = {
    "agent": "AIDB: app ainda nao gerada para este sistema.\nUse o chat do portal.\n",
    "deploy_only": "AIDB: nenhuma versao implantada neste sistema ainda.\n"
                   "O dono implanta uma versao pela tela da app no portal.\n",
}


def placeholder_message(system_kind: str) -> str:
    return PLACEHOLDER_MESSAGES.get(system_kind, PLACEHOLDER_MESSAGES["agent"])


_PLACEHOLDER_CODE = '''
import base64, hashlib, hmac, json, os, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs

SECRET = os.environ.get("APP_IDENTITY_SECRET", "")
AUD = "aidb-app:" + os.environ.get("APPAIFORGE_SLUG", "")


def _b64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _identity(token):
    """Espelho de app_template.identity.verify_identity (spec app-serving): JWT HS256
    do header X-AIDB-Identity, emitido pelo portal para ESTA app."""
    if not SECRET or not token:
        return None
    try:
        h, p, sig = token.split(".")
        if json.loads(_b64(h)).get("alg") != "HS256":
            return None
        expected = hmac.new(SECRET.encode(), (h + "." + p).encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _b64(sig)):
            return None
        claims = json.loads(_b64(p))
        aud = claims.get("aud")
        if claims.get("iss") != "aidb-portal" or AUD not in (aud if isinstance(aud, list) else [aud]):
            return None
        if int(claims.get("exp", 0)) < time.time():
            return None
        return claims
    except Exception:
        return None


def _legacy(token):
    """Handoff legado ?t= (ADR 0006) — mantido para portais anteriores ao forwardAuth."""
    if not SECRET or not token:
        return None
    try:
        body_b64, sig = token.rsplit(".", 1)
        expected = hmac.new(SECRET.encode(), body_b64.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(_b64(body_b64))
        if int(payload.get("exp", 0)) < time.time():
            return None
        return payload
    except Exception:
        return None


class R(BaseHTTPRequestHandler):
    def do_GET(self):
        legacy = parse_qs(urlparse(self.path).query).get("t", [None])[0]
        if _identity(self.headers.get("X-AIDB-Identity")) is None and _legacy(legacy) is None:
            body = "AIDB: acesso restrito. Abra a app pelo portal.\\n".encode()
            self.send_response(401)
        else:
            body = {message!r}.encode()
            self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass

HTTPServer(("0.0.0.0", {port}), R).serve_forever()
'''


OPENSPEC_TIMEOUT_SECONDS = 30


class ProcessRunner:
    """Abstração mínima sobre subprocess; testes injetam um fake.

    Guarda os Popen para reap automático (poll() colhe zumbis) e para saber
    o estado real dos filhos — kill(pid, 0) consideraria zumbi vivo.
    """

    def __init__(self) -> None:
        self._children: dict[int, subprocess.Popen] = {}

    def spawn(self, cmd: list[str], env: dict | None = None, cwd: str | None = None,
              preexec_fn=None) -> int:
        """`preexec_fn`, quando dado, roda no filho entre o fork e o exec —
        é aí que o confinamento sandboxed é instalado, nunca no processo do
        supervisor em si (que precisa continuar operando sem a restrição
        pensada para o agente). Uma exceção levantada dentro de `preexec_fn`
        é propagada de volta para este processo pelo próprio `subprocess`,
        então nunca falha silenciosamente no filho."""
        popen = subprocess.Popen(
            cmd, env=env, cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
            preexec_fn=preexec_fn,
        )
        self._children[popen.pid] = popen
        return popen.pid

    def run(self, cmd: list[str], cwd: str | None = None, timeout: float | None = None) -> int:
        """Execução síncrona (passos de preparo do workspace); levanta TimeoutExpired."""
        return subprocess.run(
            cmd, cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, timeout=timeout,
        ).returncode

    def alive(self, pid: int) -> bool:
        popen = self._children.get(pid)
        if popen is None:
            return False
        return popen.poll() is None

    def reap_orphans(self) -> int:
        """Recolhe os filhos zumbis que este processo não criou com `spawn`.

        O supervisor é o PID 1 do container: os processos que o agente cria e abandona (netos que
        ficam órfãos quando o pai encerra) passam a ser filhos dele, e sem um `wait` ficam como
        zumbis para sempre (achado com dezenas de `opencode <defunct>` em containers antigos).
        Só os PIDs fora de `_children`, um a um: um `waitpid(-1)` roubaria o status de saída dos
        filhos registrados, que `alive()` consulta. Devolve quantos recolheu."""
        me, reaped = os.getpid(), 0
        try:
            entries = os.listdir("/proc")
        except OSError:
            return 0
        for entry in entries:
            if not entry.isdigit() or int(entry) in self._children:
                continue
            try:
                with open(f"/proc/{entry}/stat") as f:
                    stat = f.read()
            except OSError:
                continue
            # o nome do processo vem entre parênteses e pode ter espaços: o resto vem depois do último ")"
            fields = stat[stat.rfind(")") + 2:].split()
            if len(fields) < 2 or fields[0] != "Z" or int(fields[1]) != me:
                continue
            try:
                os.waitpid(int(entry), os.WNOHANG)
                reaped += 1
            except ChildProcessError:
                pass
        return reaped

    def kill(self, pid: int) -> None:
        popen = self._children.pop(pid, None)
        if popen is not None and popen.poll() is None:
            popen.terminate()
            try:
                popen.wait(timeout=5)
            except subprocess.TimeoutExpired:
                popen.kill()


def _opencode_config_dir() -> str:
    """Pasta global de configuração do opencode, na camada gravável do container."""
    return os.path.join(os.path.expanduser("~"), ".config", "opencode")


class Supervisor:
    def __init__(self, runner: ProcessRunner | None = None,
                 workspace: str = "/workspace", app_port: int = 8080,
                 root_path: str | None = None, agent_profile: dict | None = None,
                 execution_mode: str = "legacy", system_kind: str = "agent", port_waiter=None,
                 harness_token_digest: str = "", proxy_starter=None):
        self.runner = runner or ProcessRunner()
        self.workspace = workspace
        self.app_dir = os.path.join(workspace, "app")
        self.app_port = app_port
        self.root_path = root_path or os.environ.get("APP_ROOT_PATH", "/")
        self.agent_profile = agent_profile
        self.execution_mode = execution_mode
        # `deploy_only` (change add-deploy-only-system): sistema que só implanta versões
        # aprovadas — nenhum agente, nenhum OpenSpec no workspace, só a app.
        self.system_kind = system_kind
        self.port_waiter = port_waiter or wait_tcp_ports
        # Resumo SHA-256 do token de serviço da API do agente (changes
        # authenticate-agent-harness-api e keep-harness-token-out-of-container): o token em si
        # nunca chega ao container. O resumo só confere; malformado vale como ausente.
        self.harness_token_digest = harness_auth.normalize_digest(harness_token_digest)
        self.proxy_starter = proxy_starter or harness_auth.start_proxy
        self.harness_proxy = None
        self.harness_pid: int | None = None
        self.harness_failed = False
        self.app_pid: int | None = None
        self.app_failures = 0
        self.is_placeholder = True
        self._signature: tuple | None = dir_signature(self.app_dir) if app_entry_exists(self.app_dir) else None

    def ensure_openspec(self) -> str:
        """Deixa o workspace com OpenSpec configurado para o opencode (change
        add-openspec-to-system-container, D2), antes do harness subir.

        Sem `openspec/`: `openspec init --tools opencode --language pt-BR`. Com `openspec/`:
        `openspec update`, que só atualiza comandos e skills do agente e preserva changes,
        specs e config. Roda com a mesma identidade do harness (o próprio supervisor), então
        os arquivos ficam com o dono certo nos dois drivers. Qualquer falha — CLI ausente,
        erro ou timeout de 30 s — só é registrada: agente e app sobem do mesmo jeito.
        Devolve "init", "update" ou "failed"."""
        try:
            return self._openspec_cli()
        finally:
            self._link_agent_commands()

    def _link_agent_commands(self) -> None:
        """Expõe `/workspace/.opencode/commands` no diretório GLOBAL de comandos do opencode.

        O opencode do sistema roda em `/opencode-config` (fora do workspace, para o agente não
        alterar a própria config — ADR 0018) e por isso não lê o `.opencode/` do workspace; só
        os comandos (prompts em markdown) são expostos aqui, nunca a config do projeto. Fica na
        camada gravável do container (HOME), refeito a cada subida. Um diretório real já
        existente nesse lugar não é sobrescrito."""
        source = os.path.join(self.workspace, ".opencode", "commands")
        if not os.path.isdir(source):
            return
        link = os.path.join(_opencode_config_dir(), "commands")
        try:
            if os.path.islink(link):
                if os.readlink(link) == source:
                    return
                os.chmod(os.path.dirname(link), 0o755)  # travada na subida anterior
                os.unlink(link)
            elif os.path.exists(link):
                print(f"[afsupervisor] {link} já existe e não é link; comandos do OpenSpec não expostos",
                      file=sys.stderr)
                return
            os.makedirs(os.path.dirname(link), exist_ok=True)
            os.chmod(os.path.dirname(link), 0o755)  # travada na subida anterior
            os.symlink(source, link)
        except OSError as exc:
            print(f"[afsupervisor] não foi possível expor os comandos do agente: {exc!r}", file=sys.stderr)

    def _lock_opencode_config(self) -> None:
        """Deixa a config global do opencode só para leitura, antes de ele subir.

        Onde consegue escrever, o opencode instala `@opencode-ai/plugin` na primeira conversa, e a
        instalação não termina: ocupa um processador e a memória cresce até o limite do container.
        O AIDB não usa plugins. Não é barreira de segurança: o agente é dono da pasta."""
        if ((self.agent_profile or {}).get("command") or [None])[0] != "opencode":
            return
        path = _opencode_config_dir()
        try:
            os.makedirs(path, exist_ok=True)
            os.chmod(path, 0o555)
        except OSError as exc:
            print(f"[afsupervisor] não foi possível deixar {path} só para leitura: {exc!r}", file=sys.stderr)

    def _openspec_cli(self) -> str:
        initialized = os.path.isdir(os.path.join(self.workspace, "openspec"))
        if initialized:
            action, cmd = "update", ["openspec", "update", self.workspace]
        else:
            action = "init"
            cmd = ["openspec", "init", "--tools", "opencode", "--language", "pt-BR", self.workspace]
        try:
            returncode = self.runner.run(cmd, cwd=self.workspace, timeout=OPENSPEC_TIMEOUT_SECONDS)
        except Exception as exc:  # noqa: BLE001 - bootstrap nunca derruba o sistema
            print(f"[afsupervisor] openspec {action} falhou: {exc!r}; seguindo sem bloquear", file=sys.stderr)
            return "failed"
        if returncode != 0:
            print(f"[afsupervisor] openspec {action} saiu com código {returncode}; seguindo sem bloquear",
                  file=sys.stderr)
            return "failed"
        print(f"[afsupervisor] openspec {action} ok", file=sys.stderr)
        return action

    def _child_env(self) -> dict:
        """Ambiente dos filhos: o do supervisor sem o token do harness."""
        return {k: v for k, v in os.environ.items() if k != harness_auth.TOKEN_DIGEST_ENV}

    def _app_env(self) -> dict:
        """Ambiente da app gerada: o dos filhos sem a credencial do provedor de LLM, que é do agente,
        e sem as variáveis internas do supervisor. O segredo de identidade fica: é com ele que a app
        confere quem está acessando."""
        credential = (self.agent_profile or {}).get("credential_env")
        return {k: v for k, v in self._child_env().items() if k != credential and not k.startswith("AIDB_")}

    def _app_denied_ports(self) -> list[int]:
        """Portas que a app não pode alcançar: as da API do agente e, no sidecar de banco, as de
        origem `agente` e as do MCP (`AIDB_APP_DENIED_PORTS`, que o portal calcula). Os listeners
        não pedem credencial; é o kernel que garante quem chega em cada um."""
        extra = [int(p) for p in os.environ.get("AIDB_APP_DENIED_PORTS", "").split(",") if p.strip().isdigit()]
        return self._harness_ports() + extra

    def _harness_ports(self) -> list[int]:
        """Portas da API do agente neste container: a do harness e, com o proxy do supervisor
        na frente, a interna do agente."""
        profile = self.agent_profile or {}
        return [p for p in (profile.get("harness_port"), profile.get("harness_backend_port")) if p]

    def start_harness(self) -> None:
        if self.agent_profile is None:
            self.harness_failed = True
            print(
                "[afsupervisor] perfil de agente ausente ou ilegível (AIDB_AGENT_PROFILE); "
                "harness não iniciado",
                file=sys.stderr,
            )
            return
        # A API do agente nunca sobe aberta (change authenticate-agent-harness-api, D4): sem o
        # resumo do token, ou com um perfil que não diz como autenticar (portal anterior a esta
        # mudança), o agente não sobe. Mesmo contrato de perfil ausente.
        auth = self.agent_profile.get("harness_auth")
        if auth not in ("supervisor-proxy", "token-env") or not self.harness_token_digest:
            self.harness_failed = True
            reason = (
                f"resumo do token do harness ausente ou malformado ({harness_auth.TOKEN_DIGEST_ENV})"
                if auth in ("supervisor-proxy", "token-env")
                else f"perfil sem forma de autenticação válida (harness_auth={auth!r})"
            )
            print(f"[afsupervisor] {reason}; harness não iniciado", file=sys.stderr)
            return
        env = self._child_env()
        backend_password = None
        if auth == "token-env":
            # o agente confere o token ele mesmo (shim do claude-code): só ele recebe o resumo
            env[harness_auth.TOKEN_DIGEST_ENV] = self.harness_token_digest
        else:
            # senha interna entre o proxy e o agente, nova a cada boot e diferente do token: é a
            # única credencial que o agente (e o bash dele) enxerga, e só serve em loopback
            backend_password = secrets.token_urlsafe(32)
            env[self.agent_profile["backend_password_env"]] = backend_password
        wait_ports = self.agent_profile.get("wait_tcp_ports") or []
        if wait_ports:
            missing = self.port_waiter(wait_ports)
            if missing:
                print(
                    f"[afsupervisor] endpoint(s) MCP de banco não ficaram prontos: {missing}; "
                    "subindo o agente mesmo assim",
                    file=sys.stderr,
                )
        confine = None
        if self.execution_mode == "sandboxed":
            # Roda no filho entre o fork e o exec (preexec_fn) — confina o
            # processo do agente e tudo que ele gerar, sem restringir o
            # supervisor (PID 1), que precisa continuar livre para gerenciar
            # a app depois (capability agent-sandbox, etapa 2).
            from . import sandbox

            confine = lambda: sandbox.apply_sandbox(self.agent_profile, sandbox.DEFAULT_DENY_SYSCALLS)  # noqa: E731
        try:
            self.harness_pid = self.runner.spawn(
                self.agent_profile["command"], env=env, cwd=self.agent_profile["cwd"], preexec_fn=confine,
            )
        except Exception as exc:
            # modo sandboxed promete confinamento; nunca sobe o agente menos
            # confinado do que o modo diz, mesmo que o host devesse suportar
            # Landlock (o portal já sondou o mesmo kernel antes de persistir
            # este modo) — mesmo contrato de perfil ausente.
            if confine is None:
                raise
            self.harness_failed = True
            print(
                f"[afsupervisor] confinamento sandboxed falhou ({exc}); harness não iniciado",
                file=sys.stderr,
            )
            return
        if backend_password is not None:
            # Depois do spawn do agente, nunca antes: o `preexec_fn` do confinamento roda entre
            # fork e exec, e isso só é seguro enquanto o supervisor não tem threads.
            try:
                self.harness_proxy = self.proxy_starter(
                    self.harness_token_digest, self.agent_profile["harness_port"],
                    self.agent_profile["harness_backend_port"], backend_password,
                )
            except Exception as exc:  # noqa: BLE001 - sem proxy o agente fica inalcançável, não aberto
                self.harness_failed = True
                print(f"[afsupervisor] proxy autenticador do harness não subiu ({exc!r})", file=sys.stderr)

    def app_python(self) -> str:
        """Python da app: venv criado pelo agente (uv) quando existir, senão o do sistema."""
        venv_python = os.path.join(self.app_dir, ".venv", "bin", "python")
        return venv_python if os.path.isfile(venv_python) else sys.executable

    def app_command(self) -> list[str]:
        """Comando da app gerada. No modo `sandboxed`, a app sobe pelo lançador que nega conexão às
        portas que não são dela (`_app_denied_ports`): sem isso a app, no mesmo namespace de rede,
        falaria com o agente por loopback e com o banco como se fosse o agente. `-P` impede que um pacote `afsupervisor` plantado no diretório
        da app (o cwd) tome o lugar do lançador."""
        command = [self.app_python(), "main.py"]
        ports = self._app_denied_ports()
        if self.execution_mode != "sandboxed" or not ports:
            return command
        return [sys.executable, "-P", "-m", "afsupervisor.appconfine",
                ",".join(str(p) for p in ports), "--", *command]

    def start_app(self) -> None:
        if self.app_pid is not None:
            self.runner.kill(self.app_pid)
            self.app_pid = None
        if app_entry_exists(self.app_dir):
            env = {**self._app_env(), "PORT": str(self.app_port), "APP_ROOT_PATH": self.root_path}
            self.app_pid = self.runner.spawn(self.app_command(), env=env, cwd=self.app_dir)
            self._signature = dir_signature(self.app_dir)
            self.is_placeholder = False
        else:
            self.app_pid = self.runner.spawn(
                [sys.executable, "-c", _PLACEHOLDER_CODE.format(port=self.app_port, message=placeholder_message(self.system_kind))]
            )
            self.is_placeholder = True
        self._record_app_start()

    def _record_app_start(self) -> None:
        """Grava o PID da app em APP_PID_FILE (melhor esforço): o portal compara antes e depois
        de implantar uma versão para saber que a app nova já subiu (add-deploy-only-system, D5)."""
        try:
            with open(APP_PID_FILE + ".tmp", "w") as f:
                f.write(f"{self.app_pid} {'placeholder' if self.is_placeholder else 'app'}\n")
            os.replace(APP_PID_FILE + ".tmp", APP_PID_FILE)
        except OSError:
            pass

    def poll(self) -> None:
        """Um passo da malha de controle: reinicia a app se morreu, mudou ou apareceu."""
        if self.app_pid is not None and not self.runner.alive(self.app_pid):
            self.app_failures += 1
            self.app_pid = None

        has_app = app_entry_exists(self.app_dir)
        if has_app:
            if self.app_pid is None:
                if self.app_failures:
                    time.sleep(backoff_seconds(self.app_failures))
                self.start_app()
                return
            sig = dir_signature(self.app_dir)
            changed = self._signature is not None and sig != self._signature
            if self.is_placeholder or changed:
                self.start_app()
            else:
                self._signature = sig
        else:
            if self.app_pid is None:
                self.start_app()
            elif not self.is_placeholder:
                self.start_app()  # app removida (rollback): volta ao placeholder

    def start(self) -> None:
        if self.system_kind != "deploy_only":
            self.ensure_openspec()
            self._lock_opencode_config()
            self.start_harness()
        self.start_app()

    def run_forever(self, poll_interval: float = 1.0) -> None:
        self.start()
        while True:
            time.sleep(poll_interval)
            self.runner.reap_orphans()
            self.poll()


def main() -> None:
    # O container recebe só o resumo SHA-256 do token (change
    # keep-harness-token-out-of-container): não é segredo, mas só interessa a quem confere, então
    # sai do ambiente que os filhos herdam. `PR_SET_DUMPABLE=0` continua valendo pela senha
    # interna do agente, que vive na memória deste processo (authenticate-agent-harness-api, D4).
    harness_token_digest = os.environ.pop(harness_auth.TOKEN_DIGEST_ENV, "")
    if not harness_auth.set_non_dumpable():
        print("[afsupervisor] PR_SET_DUMPABLE=0 recusado: a memória do supervisor segue legível "
              "por processos do mesmo usuário", file=sys.stderr)
    port = int(os.environ.get("APP_PORT", "8080"))
    profile = load_agent_profile(os.environ.get("AIDB_AGENT_PROFILE"))
    execution_mode = os.environ.get("AIDB_EXECUTION_MODE", "legacy")
    system_kind = os.environ.get("AIDB_SYSTEM_KIND", "agent")
    Supervisor(app_port=port, agent_profile=profile, execution_mode=execution_mode,
               system_kind=system_kind, harness_token_digest=harness_token_digest).run_forever()


if __name__ == "__main__":
    main()
