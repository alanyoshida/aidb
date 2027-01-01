"""Integração com um cluster real do gateway de saída no Pod do sistema (change gateway-no-kubernetes).

O portal roda no processo do teste, com as rotas seladas reais. Um Pod auxiliar, com os rótulos que a
política de rede do sistema reconhece como "portal", repassa as conexões para ele: a saída para o portal
passa pela política de verdade. Os destinos também são Pods auxiliares:

- `destino` e `outro`: declarados como destinos internos, com o Service na porta 80 e o Pod na 8080;
- `vizinho`: igual a eles, na mesma porta, mas não declarado.

Requer um cluster cujo CNI aplique NetworkPolicy, com o namespace de teste criado, que alcance este host,
e a imagem base deste código no nó (`APPAIFORGE_BASE_IMAGE`; padrão: a da versão do portal). Ajustes:
`APPAIFORGE_TEST_K8S_CONTEXT`, `APPAIFORGE_TEST_K8S_NAMESPACE` e `APPAIFORGE_TEST_K8S_HOST_IP` (endereço
deste host visto do cluster; sem ele, é o gateway da rede Docker do nó, como no kind).
"""

import ipaddress
import functools
import json
import os
import shutil
import subprocess
import threading
import time
from types import SimpleNamespace

import pytest
from tests.integration.conftest import delete_all, remove_k8s_system, start_http_server
from tests.integration.test_api_gateway import PRAZO_MAXIMO, VALOR, VALOR_NOVO, _esperar, _esperar_refresh, _sha

pytestmark = pytest.mark.integration

CONTEXTO = os.environ.get("APPAIFORGE_TEST_K8S_CONTEXT", "kind-appaiforge-dev")
NAMESPACE = os.environ.get("APPAIFORGE_TEST_K8S_NAMESPACE", "appaiforge-test")
PORTA_POD = 8080
PAPEIS_DESTINO = ("destino", "outro", "vizinho")

# Responde quem é e só o SHA-256 da credencial recebida
DESTINO = r"""
import hashlib, json, os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        auth = self.headers.get("Authorization", "")
        body = json.dumps({"quem": os.environ["PAPEL"], "path": self.path,
                           "auth_sha": hashlib.sha256(auth.encode()).hexdigest()}).encode()
        self.send_response(200)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass

ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
"""

REPASSE = r"""
import asyncio, os

async def copiar(leitor, escritor):
    try:
        while dados := await leitor.read(65536):
            escritor.write(dados)
            await escritor.drain()
    except OSError:
        pass
    finally:
        escritor.close()

async def atender(leitor, escritor):
    try:
        para_leitor, para_escritor = await asyncio.open_connection(os.environ["HOST"], int(os.environ["PORTA"]))
    except OSError:
        escritor.close()
        return
    await asyncio.gather(copiar(leitor, para_escritor), copiar(para_leitor, escritor))

async def main():
    async with await asyncio.start_server(atender, "0.0.0.0", 8080) as servidor:
        await servidor.serve_forever()

asyncio.run(main())
"""

PRAZO_DA_SONDA = 30  # segundos até desistir de um Service que nunca respondeu

# Abre uma conexão nova a cada 0,1 s, como quem chega pelo Service, até a entrada padrão fechar
SONDA = r"""
import http.client, json, os, sys, threading, time
inicio = time.monotonic()
fim = threading.Event()
threading.Thread(target=lambda: (sys.stdin.read(), fim.set()), daemon=True).start()
falhas, primeira, maior, tentativas, avisou = 0, None, 0.0, 0, False
while not fim.is_set():
    agora = time.monotonic()
    tentativas += 1
    try:
        conexao = http.client.HTTPConnection(sys.argv[1], 8080, timeout=1)
        conexao.request("GET", "/")
        status = conexao.getresponse().status
        ok, motivo = status < 500, f"HTTP {status}"
        conexao.close()
    except (OSError, http.client.HTTPException) as exc:
        ok, motivo = False, f"{type(exc).__name__}: {exc}"
    if ok:
        if primeira is not None:
            maior, primeira = max(maior, time.monotonic() - primeira), None
        if not avisou:
            avisou = True
            print("no ar", flush=True)
    elif avisou:
        falhas += 1
        primeira = agora if primeira is None else primeira
    elif time.monotonic() - inicio > float(sys.argv[2]):
        print(f"o Service não respondeu em {sys.argv[2]} s; última tentativa: {motivo}", flush=True)
        os._exit(1)  # a thread presa na entrada padrão impediria a saída normal
    time.sleep(0.1)
print(json.dumps({"fora_s": round(maior, 1), "falhas": falhas, "tentativas": tentativas, "no_ar": primeira is None}))
"""


def _api():
    from kubernetes import client as k8s

    return k8s.CoreV1Api()


@pytest.fixture(scope="module")
def cluster():
    """Pula, com o motivo, se não há cluster de teste; devolve o endereço deste host visto dele."""
    from kubernetes import config as k8s_config
    from kubernetes.client.rest import ApiException

    if NAMESPACE == "appaiforge":
        pytest.fail("APPAIFORGE_TEST_K8S_NAMESPACE=appaiforge é o namespace do portal instalado; use um de teste")
    if shutil.which("kubectl") is None:
        pytest.skip("sem o comando kubectl neste host")
    try:
        k8s_config.load_kube_config(context=CONTEXTO)
    except Exception as exc:  # noqa: BLE001 - sem kubeconfig, ou sem o contexto nele
        pytest.skip(f"contexto {CONTEXTO!r} indisponível no kubeconfig: {exc}")
    try:
        _api().read_namespace(NAMESPACE, _request_timeout=5)
        nos = _api().list_node(_request_timeout=5).items
    except ApiException as exc:
        pytest.skip(f"namespace {NAMESPACE!r} inacessível no cluster {CONTEXTO!r} (HTTP {exc.status})")
    except Exception as exc:  # noqa: BLE001 - cluster parado
        pytest.skip(f"cluster {CONTEXTO!r} não responde: {type(exc).__name__}")
    host = os.environ.get("APPAIFORGE_TEST_K8S_HOST_IP") or _gateway_docker(nos)
    if not host:
        pytest.skip("o nó do cluster não está numa rede Docker deste host; informe APPAIFORGE_TEST_K8S_HOST_IP")
    return host


def _gateway_docker(nos) -> str | None:
    import docker

    try:
        redes = docker.from_env().networks.list()
    except (docker.errors.DockerException, OSError) as exc:
        pytest.skip(f"sem Docker neste host ({type(exc).__name__}), de que o teste precisa também para o Postgres")
    enderecos = [ipaddress.ip_address(a.address) for no in nos for a in no.status.addresses if a.type == "InternalIP"]
    for rede in redes:
        for faixa in (rede.attrs.get("IPAM") or {}).get("Config") or []:
            gateway = faixa.get("Gateway")
            if gateway and any(ip in ipaddress.ip_network(faixa["Subnet"]) for ip in enderecos):
                return gateway
    return None


def _kubectl(*args: str, entrada: str | None = None) -> str:
    result = subprocess.run(["kubectl", "--context", CONTEXTO, "-n", NAMESPACE, *args],
                            input=entrada, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, f"stdout={result.stdout!r} stderr={result.stderr!r}"
    return result.stdout


def _rotulos(rodada: str, papel: str) -> dict[str, str]:
    return {"aidb-it/rodada": rodada, "aidb-it/papel": papel}


def _pronto(nome: str) -> bool:
    pod = _api().read_namespaced_pod(nome, NAMESPACE)
    estados = pod.status.container_statuses or []
    for estado in estados:
        motivo = estado.state.waiting.reason if estado.state.waiting else ""
        assert motivo not in ("ErrImagePull", "ImagePullBackOff"), (
            f"o nó não tem a imagem {estado.image}; carregue-a no cluster ou ajuste APPAIFORGE_BASE_IMAGE")
    return len(estados) == len(pod.spec.containers) and all(e.ready for e in estados)


@pytest.fixture()
def ambiente(cluster, clean_db, tmp_path, monkeypatch):
    """O portal de teste no ar e os Pods auxiliares prontos, com o driver Kubernetes configurado."""
    from fastapi import FastAPI
    from kubernetes import client as k8s

    from appaiforge.api_gateway_routes import router
    from appaiforge.config import get_settings

    app = FastAPI()
    app.include_router(router)
    porta, parar = start_http_server(app)
    rodada = f"apigw-it-{os.urandom(3).hex()}"
    papeis = ("portal", *PAPEIS_DESTINO)
    host = lambda papel: f"{rodada}-{papel}.{NAMESPACE}.svc.cluster.local"  # noqa: E731

    for nome, valor in {
        "WORKSPACES_DIR": tmp_path / "workspaces", "HOST_WORKSPACES_DIR": tmp_path / "workspaces",
        "DYNAMIC_CONFIG_DIR": tmp_path / "dynamic",
        "CONFIGS_DIR": tmp_path / "configs", "HOST_CONFIG_DIR": tmp_path / "configs",
        "PROVISIONING_DRIVER": "kubernetes", "K8S_NAMESPACE": NAMESPACE, "K8S_KUBECONFIG_CONTEXT": CONTEXTO,
        "K8S_PORTAL_NAMESPACE": NAMESPACE,
        "K8S_PORTAL_POD_LABELS": ",".join(f"{k}={v}" for k, v in _rotulos(rodada, "portal").items()),
        "PORTAL_INTERNAL_URL": f"http://{host('portal')}",
        "API_GATEWAY_ALLOW_PRIVATE_DESTINATIONS": "false",
        "API_GATEWAY_INTERNAL_DESTINATIONS": json.dumps([
            {"scheme": "http", "host": host(papel), "port": 80, "namespace": NAMESPACE,
             "podLabels": _rotulos(rodada, papel), "podPort": PORTA_POD}
            for papel in ("destino", "outro")]),
    }.items():
        monkeypatch.setenv(f"APPAIFORGE_{nome}", str(valor))
    get_settings.cache_clear()

    try:
        for papel in papeis:
            nome, rotulos = f"{rodada}-{papel}", _rotulos(rodada, papel)
            env = {"PAPEL": papel, "HOST": cluster, "PORTA": str(porta)}
            _api().create_namespaced_pod(NAMESPACE, k8s.V1Pod(
                metadata=k8s.V1ObjectMeta(name=nome, labels=rotulos),
                spec=k8s.V1PodSpec(
                    automount_service_account_token=False, termination_grace_period_seconds=0,
                    containers=[k8s.V1Container(
                        name="aux", image=get_settings().base_image,
                        command=["python3", "-c", REPASSE if papel == "portal" else DESTINO],
                        env=[k8s.V1EnvVar(name=k, value=v) for k, v in env.items()],
                        readiness_probe=k8s.V1Probe(tcp_socket=k8s.V1TCPSocketAction(port=PORTA_POD),
                                                    period_seconds=1),
                    )])))
            _api().create_namespaced_service(NAMESPACE, k8s.V1Service(
                metadata=k8s.V1ObjectMeta(name=nome, labels=rotulos),
                spec=k8s.V1ServiceSpec(selector=rotulos,
                                       ports=[k8s.V1ServicePort(port=80, target_port=PORTA_POD)])))
        for papel in papeis:
            _esperar(lambda: _pronto(f"{rodada}-{papel}"), 90, f"Pod auxiliar {papel}")
        # 401 ou 400: qualquer resposta HTTP prova o caminho Pod -> host -> rotas do portal
        _esperar(lambda: _http_do_auxiliar(f"{rodada}-portal", "http://127.0.0.1:8080/internal/api-gateway/v1/config"),
                 20, f"portal de teste alcançável do cluster em {cluster}:{porta} (firewall do host?)")
        yield SimpleNamespace(rodada=rodada, host=host, pod=lambda papel: f"{rodada}-{papel}")
    finally:
        try:
            delete_all([functools.partial(apagar, f"{rodada}-{papel}", NAMESPACE) for papel in papeis
                        for apagar in (_api().delete_namespaced_pod, _api().delete_namespaced_service)])
        finally:
            try:
                parar()
            finally:
                get_settings.cache_clear()


def _http_do_auxiliar(pod: str, url: str) -> bool:
    script = """
import sys, urllib.error, urllib.request
try:
    urllib.request.urlopen(sys.argv[1], data=b"x", timeout=3)
    print("respondeu")
except urllib.error.HTTPError:
    print("respondeu")
except OSError as exc:
    print("falhou", exc)
"""
    return _kubectl("exec", pod, "--", "python3", "-c", script, url).strip() == "respondeu"


@pytest.fixture()
def ligado(ambiente, monkeypatch):
    """Sistema no ar com duas APIs ativas: `eco`, no `destino`, e `outra`, no `outro`."""
    from appaiforge import auth
    from appaiforge.models import SystemStatus, UserType
    from appaiforge.services import catalog
    from appaiforge.services import external_secrets as es
    from appaiforge.services.systems import create_system, set_status

    catalog.ensure_presets()
    admin = auth.create_user("adm-it@gw.local", "pw", UserType.admin.value)
    system = create_system(admin, "Gateway K8s", f"apigw-{os.urandom(3).hex()}")
    # só ativar e desativar passam por aqui; o Pod é criado uma vez, por quem usa a fixture
    monkeypatch.setattr(es, "_refresh_systems", lambda ids: None)
    ids, urls = {}, {"eco": f"http://{ambiente.host('destino')}/v1", "outra": f"http://{ambiente.host('outro')}/v1"}
    for alias, url in urls.items():
        secret_id = es.create_secret(alias.capitalize(), url, "Authorization", VALOR, header_prefix="Bearer ",
                                     actor=admin)["id"]
        grant_id = es.grant_secret(secret_id, system.id, 600, alias, actor=admin)["grant_id"]
        es.activate(system, grant_id, actor=admin)
        ids[alias] = SimpleNamespace(secret=secret_id, grant=grant_id)
    set_status(system.id, SystemStatus.active, "")
    try:
        yield SimpleNamespace(system=system, admin=admin, ids=ids, urls=urls, ambiente=ambiente)
    finally:
        try:
            _esperar_refresh()
        finally:
            remove_k8s_system(system.slug, NAMESPACE)


@pytest.fixture()
def no_ar(ligado):
    from appaiforge.provisioning import provision_system

    provision_system(ligado.system)
    _esperar_atender(ligado.system)
    return ligado


def _nome(system) -> str:
    from appaiforge.edge import system_container_name

    return system_container_name(system.slug)


def _pod(system):
    return _api().read_namespaced_pod(_nome(system), NAMESPACE)


def _execucao(system) -> tuple:
    """Muda se o Pod for recriado ou um container dele reiniciar."""
    pod = _pod(system)
    return pod.metadata.uid, {c.name: (c.container_id, c.restart_count) for c in pod.status.container_statuses}


def _no_agente(system, script: str, *args: str) -> dict:
    """Roda o script no container `agent` e devolve o JSON da última linha."""
    out = _kubectl("exec", _nome(system), "-c", "agent", "--", "python3", "-c", script, *args)
    return json.loads(out.strip().splitlines()[-1])


def _chamar(system, alias: str = "eco", path: str = "/modelos") -> dict:
    """Chamada da app: cliente HTTP comum, respeitando HTTP_PROXY/NO_PROXY do container."""
    return _no_agente(system, """
import json, os, sys, urllib.error, urllib.request
try:
    with urllib.request.urlopen(os.environ["EXTERNAL_API_" + sys.argv[1].upper()] + sys.argv[2], timeout=20) as r:
        print(json.dumps({"status": r.status, "body": json.loads(r.read())}))
except urllib.error.HTTPError as e:
    print(json.dumps({"status": e.code, "body": e.read().decode()}))
except OSError as e:
    print(json.dumps({"status": 0, "body": str(e)}))
""", alias, path)


def _esperar_atender(system) -> None:
    _esperar(lambda: _pronto(_nome(system)), 120, "Pod do sistema pronto")
    _esperar(lambda: _chamar(system)["status"] == 200, 30, "gateway atendendo")


def _conecta(system, host: str, porta: int) -> bool:
    """Conexão TCP direta da app, sem o gateway: só a política de rede decide."""
    return _no_agente(system, """
import json, socket, sys
try:
    socket.create_connection((sys.argv[1], int(sys.argv[2])), timeout=3).close()
    print(json.dumps(True))
except (TimeoutError, ConnectionRefusedError):
    print(json.dumps(False))
""", host, str(porta))


def _chave(system) -> str:
    """A chave vigente do gateway, derivada como o portal faz."""
    from appaiforge import api_gateway_key
    from appaiforge.services.systems import get_system

    return api_gateway_key.emit(system.id, get_system(system.id).api_gateway_key_version)


def test_app_usa_o_segredo_e_o_agente_nao_alcanca_o_gateway(no_ar):
    from appaiforge.models import ExecutionMode
    from appaiforge.provisioning import HTTPS_PROXY_PORT
    from appaiforge.services import external_secrets as es

    system = no_ar.system
    assert system.execution_mode == ExecutionMode.sandboxed, "o host precisa suportar Landlock para este teste"

    out = _chamar(system, path="/modelos?x=1")
    assert out["status"] == 200
    assert out["body"] == {"quem": "destino", "path": "/v1/modelos?x=1", "auth_sha": _sha(VALOR)}
    assert _chamar(system, "outra")["body"]["quem"] == "outro"

    # O mesmo processo, antes e depois do confinamento de rede do perfil gerado para o agente. A porta do
    # proxy, que o perfil libera, mostra que depois dele a rede não está toda fechada.
    saida = _no_agente(system, """
import json, socket, sys
sys.path.insert(0, "/opt/afsupervisor")
from afsupervisor import sandbox
perfil = json.load(open("/opencode-config/agent-profile.json"))

def tentar(porta):
    try:
        socket.create_connection(("127.0.0.1", porta), timeout=5).close()
        return "conectou"
    except OSError as exc:
        return type(exc).__name__

gateway, proxy = int(sys.argv[1]), int(sys.argv[2])
antes = tentar(gateway)
sandbox.apply_landlock_net(connect_tcp_ports=perfil["connect_tcp_ports"], bind_tcp_ports=perfil["bind_tcp_ports"])
print(json.dumps({"app": antes, "agente": tentar(gateway), "agente_no_proxy": tentar(proxy),
                  "liberada": gateway in perfil["connect_tcp_ports"]}))
""", str(es.API_GATEWAY_PORT), str(HTTPS_PROXY_PORT))
    assert saida == {"app": "conectou", "agente": "PermissionError", "agente_no_proxy": "conectou", "liberada": False}


def test_chave_e_valor_fora_do_spec_e_do_container_do_agente(no_ar):
    from appaiforge import api_gateway_key

    system = no_ar.system
    nome, chave = _nome(system), _chave(system)
    pod = _api().api_client.sanitize_for_serialization(_pod(system))

    # a chave procurada é a que o gateway usa, e só ele a recebe
    assert _kubectl("exec", nome, "-c", "apigateway", "--",
                    "printenv", "APPAIFORGE_API_GATEWAY_KEY").strip() == chave
    assert pod["metadata"]["annotations"]["appaiforge.apigw-key"] == api_gateway_key.fingerprint(chave)
    com_a_chave = [c["name"] for c in pod["spec"]["containers"] if "APPAIFORGE_API_GATEWAY_KEY" in json.dumps(c)]
    assert com_a_chave == ["apigateway"]

    spec = json.dumps(pod)
    # O supervisor (PID 1) fecha o próprio `/proc`, até para quem entra no container com o usuário dele.
    # Os filhos dele, harness incluído, herdam o ambiente do container e têm de estar legíveis.
    processos = _no_agente(system, """
import json, os, pathlib
vistos = []
for pasta in pathlib.Path("/proc").glob("[0-9]*"):
    try:
        ambiente = (pasta / "environ").read_bytes().decode("utf-8", "replace").split("\\0")
        pai = int((pasta / "stat").read_text().rpartition(")")[2].split()[1])
    except OSError:
        continue
    if int(pasta.name) != os.getpid():
        vistos.append({"pai": pai, "ambiente": ambiente})
print(json.dumps(vistos))
""")
    filhos = [p for p in processos if p["pai"] == 1]
    assert any("EXTERNAL_API_ECO=http://127.0.0.1:15600/eco" in p["ambiente"] for p in filhos), (
        f"a busca não leu o ambiente de nenhum filho do supervisor ({len(processos)} processos lidos)")
    ambiente = json.dumps(processos) + _kubectl("exec", nome, "-c", "agent", "--", "env")
    logs_por_container = {c["name"]: _kubectl("logs", nome, "-c", c["name"]) for c in pod["spec"]["containers"]}
    assert "ouvindo em 127.0.0.1:15600" in logs_por_container["apigateway"]
    logs = "".join(logs_por_container.values())
    for segredo in (chave, VALOR):
        assert segredo not in spec and segredo not in ambiente and segredo not in logs

    def arquivos_com(texto: str) -> list[str]:  # pela entrada padrão, para não aparecer em argumentos
        return _kubectl("exec", "-i", nome, "-c", "agent", "--", "sh", "-c",
                        "grep -rlF -f - /workspace /opencode-config /opt /etc /home /tmp /run /var 2>/dev/null; true",
                        entrada=texto + "\n").split()

    # a busca enxerga os arquivos do agente (o ConfigMap é montado por links: o caminho tem a versão dele)
    _kubectl("exec", nome, "-c", "agent", "--", "sh", "-c", "echo texto-de-controle > /workspace/controle.txt")
    assert arquivos_com("texto-de-controle") == ["/workspace/controle.txt"]
    assert any(a.startswith("/opencode-config/") for a in arquivos_com("connect_tcp_ports"))
    assert arquivos_com(chave) == [] and arquivos_com(VALOR) == []


def test_trocar_o_valor_vale_em_segundos_no_mesmo_pod(no_ar):
    from appaiforge.services import external_secrets as es

    system, antes = no_ar.system, _execucao(no_ar.system)
    assert _chamar(system)["body"]["auth_sha"] == _sha(VALOR)
    es.update_secret(no_ar.ids["eco"].secret, name="Eco", base_url=no_ar.urls["eco"], header_name="Authorization",
                     header_prefix="Bearer ", value=VALOR_NOVO, actor=no_ar.admin)

    def _com_o_valor_novo() -> bool:
        out = _chamar(system)
        return out["status"] == 200 and out["body"]["auth_sha"] == _sha(VALOR_NOVO)

    _esperar(_com_o_valor_novo, PRAZO_MAXIMO, "troca do valor")
    assert _chamar(system, "outra")["body"]["auth_sha"] == _sha(VALOR)
    _esperar_refresh()
    assert _execucao(system) == antes


def test_revogar_vale_em_segundos_no_mesmo_pod_e_fecha_a_rede(no_ar):
    from appaiforge.services import external_secrets as es

    system, antes = no_ar.system, _execucao(no_ar.system)
    destino = no_ar.ambiente.host("destino")
    assert _chamar(system)["status"] == 200
    assert _conecta(system, destino, 80)

    es.revoke_grant(no_ar.ids["eco"].grant, actor=no_ar.admin)
    _esperar(lambda: _chamar(system)["status"] == 404, PRAZO_MAXIMO, "revogação")
    _esperar(lambda: not _conecta(system, destino, 80), PRAZO_MAXIMO, "política fechada para o destino revogado")
    assert _chamar(system, "outra")["status"] == 200  # a outra API do sistema segue

    es.revoke_grant(no_ar.ids["outra"].grant, actor=no_ar.admin)  # a última
    _esperar(lambda: _chamar(system, "outra")["status"] == 404, PRAZO_MAXIMO, "última revogação")
    _esperar_refresh()
    assert _execucao(system) == antes


def test_destino_interno_alcanca_so_os_pods_declarados(no_ar):
    """O Service escuta na 80 e o Pod na 8080: a política vê a porta do Pod (`podPort`)."""
    system, ambiente = no_ar.system, no_ar.ambiente
    assert _chamar(system)["body"]["quem"] == "destino"

    ip = lambda papel: _api().read_namespaced_pod(ambiente.pod(papel), NAMESPACE).status.pod_ip  # noqa: E731
    # o vizinho atende: quem não o alcança é o sistema
    assert _http_do_auxiliar(ambiente.pod("portal"), f"http://{ip('vizinho')}:{PORTA_POD}/")
    alcancados = {papel: (_conecta(system, ip(papel), PORTA_POD), _conecta(system, ambiente.host(papel), 80))
                  for papel in PAPEIS_DESTINO}
    assert alcancados == {"destino": (True, True), "outro": (True, True), "vizinho": (False, False)}


def test_pod_sem_o_gateway_e_recriado_pela_reconciliacao(ligado, monkeypatch):
    from appaiforge.provisioning import provision_system, reconcile
    from appaiforge.services import external_secrets as es

    system = ligado.system
    with monkeypatch.context() as m:  # o Pod como o de um portal que não conhece o gateway
        m.setattr(es, "has_active_apis", lambda system_id: False)
        provision_system(system)
    _esperar(lambda: _pronto(_nome(system)), 120, "Pod sem o gateway pronto")
    sem_gateway = _pod(system)
    assert "apigateway" not in {c.name for c in sem_gateway.spec.containers}
    assert _chamar(system)["status"] == 0

    reconcile()
    _esperar_atender(system)
    antes = _execucao(system)
    assert antes[0] != sem_gateway.metadata.uid
    assert _chamar(system)["body"]["auth_sha"] == _sha(VALOR)

    reconcile()  # e fica como está
    assert _execucao(system) == antes


def test_gateway_morto_volta_com_a_mesma_chave(no_ar, record_property):
    """O processo do gateway morre duas vezes. O kubelet o religa, e o Pod, a chave e os outros containers
    ficam. Mede quanto tempo a app passa fora do Service: a segunda queda já tem a espera do kubelet."""
    from appaiforge.edge import publish_app

    system, chave = no_ar.system, _chave(no_ar.system)
    publish_app(system)
    uid, containers = _execucao(system)
    outros = {n: v for n, v in containers.items() if n != "apigateway"}

    for queda in (1, 2):
        sonda = subprocess.Popen(
            ["kubectl", "--context", CONTEXTO, "-n", NAMESPACE, "exec", "-i", no_ar.ambiente.pod("portal"), "--",
             "python3", "-c", SONDA, _nome(system), str(PRAZO_DA_SONDA)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        desistir = threading.Timer(PRAZO_DA_SONDA + 15, sonda.kill)  # se nem o `kubectl exec` responder
        desistir.start()
        try:
            primeira_linha = sonda.stdout.readline().strip()
            desistir.cancel()
            assert primeira_linha == "no ar", f"a sonda não começou: {primeira_linha or 'sem resposta do kubectl'}"
            morto_em = time.monotonic()
            _kubectl("exec", _nome(system), "-c", "apigateway", "--",
                     "python3", "-c", "import os, signal; os.kill(1, signal.SIGTERM)")
            _esperar(lambda: _execucao(system)[1]["apigateway"][1] == queda and _pronto(_nome(system)), 60,
                     f"gateway religado depois da queda {queda}")
            _esperar(lambda: _chamar(system)["status"] == 200, 30, "gateway atendendo de novo")
            voltou_em = round(time.monotonic() - morto_em, 1)
            time.sleep(3)  # o Service volta a apontar para o Pod
            saida, _ = sonda.communicate(timeout=20)  # fecha a entrada: a sonda resume e termina
        finally:
            desistir.cancel()
            sonda.kill()
        medida = json.loads(saida.strip().splitlines()[-1])
        assert medida.pop("no_ar"), f"a app não voltou a responder pelo Service: {medida}"
        print(f"queda {queda}: app fora do Service por {medida['fora_s']} s; API externa de volta em {voltou_em} s")
        record_property(f"queda_{queda}", {**medida, "api_de_volta_s": voltou_em})

        assert _chamar(system)["body"]["auth_sha"] == _sha(VALOR)
        depois = _execucao(system)
        assert depois[0] == uid and {n: v for n, v in depois[1].items() if n != "apigateway"} == outros
        assert _chave(system) == chave
        assert _kubectl("exec", _nome(system), "-c", "apigateway", "--",
                        "printenv", "APPAIFORGE_API_GATEWAY_KEY").strip() == chave
