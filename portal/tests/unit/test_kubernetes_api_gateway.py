"""Gateway de saída no driver Kubernetes (change gateway-no-kubernetes, D1 a D4 e D8): o container no
Pod do sistema, a chave dele, o que conta como divergência e a política de rede. Com banco de verdade
e a API do cluster simulada em memória."""

import json
import threading
from types import SimpleNamespace

import pytest
from kubernetes import client as k8s
from kubernetes.client.rest import ApiException
from sqlalchemy import delete
from tests.conftest import ca_pem

from appaiforge import api_gateway_key, auth, provisioning
from appaiforge.config import get_settings
from appaiforge.db import session_scope
from appaiforge.drivers import ComputeUnitNotFound
from appaiforge.drivers import kubernetes_driver as kd
from appaiforge.models import AllowedDomain, ExecutionMode, System, SystemStatus, UserType
from appaiforge.services import external_secrets as es
from appaiforge.services.secret_rekey import reencrypt_all
from appaiforge.services.systems import create_system, get_system

VALOR = "sk-valor-super-secreto-123"
NS = "sis"
POD = "appaiforge-sys-gw-x"
KEY_ENV = "APPAIFORGE_API_GATEWAY_KEY"
RECRIAR_SISTEMAS = es._refresh_systems  # a função de verdade, que a fixture `ctx` substitui
ANOTACOES = {"appaiforge.egress-allowlist", "appaiforge.inference", "appaiforge.apigw-key", "appaiforge.apigw-config"}


class Cluster:
    """CoreV1Api e NetworkingV1Api em memória. `calls` guarda a ordem das escritas."""

    def __init__(self):
        self.pods, self.secrets, self.policies, self.calls = {}, {}, {}, []
        self.config_maps = {}
        self.fail_once = ""  # a próxima escrita com este nome em `calls` falha

    def _write(self, call) -> None:
        self.calls.append(call)
        if call == self.fail_once:
            self.fail_once = ""
            raise ApiException(status=500)

    def read_namespace(self, name):
        pass

    def delete_namespaced_pod(self, name, namespace, **kwargs):
        self.calls.append("pod:delete")
        if self.pods.pop(name, None) is None:
            raise ApiException(status=404)

    def create_namespaced_pod(self, namespace, pod):
        self._write("pod:create")
        pod.metadata.uid = f"uid-{len(self.calls)}"
        self.pods[pod.metadata.name] = pod
        return pod

    def read_namespaced_pod(self, name, namespace):
        if name not in self.pods:
            raise ApiException(status=404)
        return self.pods[name]

    def read_namespaced_persistent_volume_claim(self, name, namespace):
        return None

    def delete_namespaced_config_map(self, name, namespace):
        if self.config_maps.pop(name, None) is None:
            raise ApiException(status=404)

    def create_namespaced_config_map(self, namespace, body):
        self.config_maps[body.metadata.name] = body.data

    def replace_namespaced_config_map(self, name, namespace, body):
        if name not in self.config_maps:
            raise ApiException(status=404)
        self._write("allowlist")
        self.config_maps[name] = body.data

    def patch_namespaced_pod(self, name, namespace, body):
        self._write("pod:patch")
        self.pods[name].metadata.annotations = {
            **(self.pods[name].metadata.annotations or {}), **body["metadata"]["annotations"]}

    def replace_namespaced_secret(self, name, namespace, body):
        self._write("secret")
        self.secrets[name] = body.string_data

    def read_namespaced_secret(self, *args, **kwargs):
        raise AssertionError("o portal não lê Secrets")

    def replace_namespaced_network_policy(self, name, namespace, body):
        self.calls.append("policy")
        self.policies[name] = body

    def containers(self) -> dict:
        return {c.name: c for c in self.pods[POD].spec.containers}

    def spec_text(self) -> str:
        return json.dumps(k8s.ApiClient().sanitize_for_serialization(self.pods[POD]))

    def outside(self) -> list[dict]:
        """Regras de saída além do DNS do cluster (o portal dos testes roda fora do cluster)."""
        return self.policies[POD]["spec"]["egress"][1:]

    def general_ports(self) -> list[int]:
        rules = [r for r in self.outside() if r["to"][0].get("ipBlock", {}).get("cidr") == "0.0.0.0/0"]
        return [p["port"] for r in rules for p in r["ports"]]


@pytest.fixture()
def cluster(monkeypatch):
    fake = Cluster()
    monkeypatch.setattr(kd, "_api", lambda: fake)
    monkeypatch.setattr(kd, "_networking_api", lambda: fake)
    return fake


@pytest.fixture()
def config(monkeypatch, tmp_path):
    def apply(**env):
        for key, value in env.items():
            monkeypatch.setenv(f"APPAIFORGE_{key}", value)
        get_settings.cache_clear()

    apply(PROVISIONING_DRIVER="kubernetes", K8S_NAMESPACE=NS, K8S_PORTAL_POD_LABELS="",
          CONFIGS_DIR=str(tmp_path), INFERENCE_BROKER_ENABLED="false")
    yield apply
    monkeypatch.undo()
    get_settings.cache_clear()


@pytest.fixture()
def ctx(clean_db, cluster, config, monkeypatch):
    """Sistema em `sandboxed`. Ligar e desligar não recria o Pod sozinho; `refresh_gateways` roda na
    hora, sem thread."""
    monkeypatch.setattr(es, "_refresh_systems", lambda ids: None)
    monkeypatch.setattr(es, "refresh_gateways", lambda ids: [
        provisioning.refresh_api_gateway(get_system(sid)) for sid in ids])
    admin = auth.create_user("admin@gw.local", "pw", UserType.admin.value)
    owner = auth.create_user("dono@gw.local", "pw", UserType.editor.value)
    x = create_system(owner, "Sistema X", "gw-x")
    with session_scope() as s:
        row = s.get(System, x.id)
        row.execution_mode, row.container_id = ExecutionMode.sandboxed, "uid-0"
    return SimpleNamespace(admin=admin, owner=owner, id=x.id)


def _ligar(ctx, url="https://api.openai.com/v1", alias="openai") -> tuple[str, str]:
    sid = es.create_secret(alias, url, "Authorization", VALOR, header_prefix="Bearer ", actor=ctx.admin)["id"]
    gid = es.grant_secret(sid, ctx.id, 60, alias, actor=ctx.admin)["grant_id"]
    es.activate(get_system(ctx.id), gid, actor=ctx.owner)
    return sid, gid


def _mudar_destino(ctx, sid, url) -> None:
    es.update_secret(sid, name="openai", base_url=url, header_name="Authorization", header_prefix="Bearer ",
                     actor=ctx.admin)


def _provisionar(ctx, env=None, manifest=()) -> None:
    kd.KubernetesProvisioningDriver().provision(
        get_system(ctx.id), env={"APP_PORT": "8080", **(env or {})}, manifest=list(manifest))


def _versao(ctx) -> int:
    return get_system(ctx.id).api_gateway_key_version


def _drift(ctx, cluster) -> str:
    return kd._spec_drift(cluster.pods[POD], ctx.id, get_settings())


def _sem_gateway(cluster) -> None:
    pod = cluster.pods[POD]
    pod.spec.containers = [c for c in pod.spec.containers if c.name != "apigateway"]


# --- o container e a chave -----------------------------------------------------------------------

def test_pod_com_api_ativa_tem_o_gateway_e_a_chave_so_nele(ctx, cluster):
    _ligar(ctx)
    _provisionar(ctx, manifest=[{"alias": "erp"}])
    containers = cluster.containers()
    assert set(containers) == {"agent", "dbgate", "httpsproxy", "git", "apigateway"}

    gateway = containers["apigateway"]
    assert gateway.image == get_settings().base_image
    assert gateway.command == ["python", "/opt/apigateway/sidecar.py"]
    assert gateway.resources.limits == {"cpu": "500m", "memory": "256Mi"}
    env = {e.name: e for e in gateway.env}
    assert env["SYSTEM_ID"].value == ctx.id and env["LISTEN_PORT"].value == "15600"

    chave = cluster.secrets[f"{POD}-env"][f"apigateway.{KEY_ENV}"]
    assert api_gateway_key.fingerprint(chave) in api_gateway_key.accepted_fingerprints(ctx.id)
    ref = env[KEY_ENV].value_from.secret_key_ref
    assert env[KEY_ENV].value is None and (ref.name, ref.key) == (f"{POD}-env", f"apigateway.{KEY_ENV}")
    for name, container in containers.items():
        if name != "apigateway":
            assert KEY_ENV not in {e.name for e in container.env or []}, name
    assert [v for v in cluster.secrets[f"{POD}-env"].values() if v == chave] == [chave]

    pod = cluster.pods[POD]
    assert set(pod.metadata.annotations) == ANOTACOES
    assert pod.metadata.annotations["appaiforge.apigw-key"] == api_gateway_key.fingerprint(chave)
    assert chave not in cluster.spec_text()
    assert VALOR not in cluster.spec_text() and VALOR not in str(cluster.secrets)


def test_gateway_sem_workspace_sem_token_do_cluster_e_sem_prontidao(ctx, cluster):
    _ligar(ctx)
    _provisionar(ctx)
    gateway = cluster.containers()["apigateway"]
    assert not gateway.volume_mounts
    assert gateway.readiness_probe is None and gateway.liveness_probe is None and gateway.startup_probe is None
    assert cluster.pods[POD].spec.automount_service_account_token is False


@pytest.mark.parametrize("kind, mode", [
    ("agent", ExecutionMode.sandboxed),
    ("deploy_only", ExecutionMode.sandboxed),
    ("deploy_only", ExecutionMode.reduced),
])
def test_gateway_sem_root_em_todo_modo_que_aceita_apis(ctx, cluster, kind, mode):
    with session_scope() as s:
        row = s.get(System, ctx.id)
        row.kind, row.execution_mode = kind, mode
    _ligar(ctx)
    _provisionar(ctx)
    gateway = cluster.containers()["apigateway"]
    assert cluster.pods[POD].spec.security_context.run_as_user == 1000
    assert gateway.security_context.run_as_user is None  # não desfaz o do Pod
    assert gateway.security_context.allow_privilege_escalation is False
    assert gateway.security_context.capabilities.drop == ["ALL"]


def test_pod_sem_api_ativa_nao_tem_gateway_nem_gira_a_chave(ctx, cluster):
    _provisionar(ctx)
    assert "apigateway" not in cluster.containers()
    assert set(cluster.pods[POD].metadata.annotations) == {"appaiforge.egress-allowlist", "appaiforge.inference"}
    assert not any(k.startswith("apigateway.") for k in cluster.secrets[f"{POD}-env"])
    assert _versao(ctx) == 0


def test_chave_gira_depois_de_apagar_o_pod_e_antes_do_secret(ctx, cluster, monkeypatch):
    _ligar(ctx)
    rotate = api_gateway_key.rotate
    monkeypatch.setattr(api_gateway_key, "rotate", lambda sid: (cluster.calls.append("rotate"), rotate(sid))[1])
    _provisionar(ctx)
    primeira = cluster.secrets[f"{POD}-env"][f"apigateway.{KEY_ENV}"]
    ordem = [c for c in cluster.calls if c != "policy"]
    assert ordem == ["pod:delete", "rotate", "secret", "pod:create"]
    _provisionar(ctx)
    assert cluster.secrets[f"{POD}-env"][f"apigateway.{KEY_ENV}"] != primeira


# --- divergência -----------------------------------------------------------------------------------

def test_divergencia_por_gateway_ausente_chave_e_configuracao(ctx, cluster, config):
    _ligar(ctx)
    _provisionar(ctx)
    assert _drift(ctx, cluster) == ""
    versao = _versao(ctx)

    config(PORTAL_INTERNAL_URL="http://outro-portal:8080")
    assert "configuração do gateway" in _drift(ctx, cluster)
    _provisionar(ctx)
    assert _drift(ctx, cluster) == ""

    api_gateway_key.rotate(ctx.id)
    assert "chave do gateway" in _drift(ctx, cluster)
    _provisionar(ctx)
    assert _versao(ctx) == versao + 3  # conferir não gira: só o giro do teste e as duas recriações

    _sem_gateway(cluster)
    assert "gateway de saída ausente" in _drift(ctx, cluster)
    with pytest.raises(ComputeUnitNotFound):
        kd.KubernetesProvisioningDriver().reconcile_one(ctx.id, "gw-x")


def test_divergencia_nao_revela_a_chave(ctx, cluster, caplog):
    _ligar(ctx)
    _provisionar(ctx)
    chave = cluster.secrets[f"{POD}-env"][f"apigateway.{KEY_ENV}"]
    api_gateway_key.rotate(ctx.id)
    with pytest.raises(ComputeUnitNotFound):
        kd.KubernetesProvisioningDriver().reconcile_one(ctx.id, "gw-x")
    assert "chave do gateway" in caplog.text and chave not in caplog.text


def test_anotacoes_ausentes_divergem(ctx, cluster):
    _ligar(ctx)
    _provisionar(ctx)
    cluster.pods[POD].metadata.annotations = None
    assert _drift(ctx, cluster)


def test_gateway_sobrando_nao_diverge(ctx, cluster, config):
    _sid, gid = _ligar(ctx)
    _provisionar(ctx)
    es.revoke_grant(gid, actor=ctx.admin)
    api_gateway_key.rotate(ctx.id)
    config(PORTAL_INTERNAL_URL="http://outro-portal:8080")
    cluster.containers()["apigateway"].image = "r/base:antiga"
    assert _drift(ctx, cluster) == ""
    cluster.calls.clear()
    kd.KubernetesProvisioningDriver().reconcile_one(ctx.id, "gw-x")
    assert cluster.calls == ["policy", "allowlist"]


def test_imagem_antiga_do_gateway_em_uso_diverge(ctx, cluster):
    _ligar(ctx)
    _provisionar(ctx)
    cluster.containers()["apigateway"].image = "r/base:antiga"
    assert "apigateway" in _drift(ctx, cluster)


def test_ca_ruim_nao_recria(ctx, cluster, config, tmp_path):
    ca = tmp_path / "ca.pem"
    ca.write_text("# Organização\n" + ca_pem("um"))
    config(API_GATEWAY_EXTRA_CA_FILE=str(ca))
    _ligar(ctx)
    _provisionar(ctx)
    assert _drift(ctx, cluster) == ""
    ca.unlink()
    assert _drift(ctx, cluster) == ""
    ca.write_text("isto não é um certificado")
    assert _drift(ctx, cluster) == ""
    ca.write_text(ca_pem("dois"))
    assert "configuração do gateway" in _drift(ctx, cluster)


def test_gateway_em_laco_com_ca_ruim_recria_o_pod_uma_vez(ctx, cluster, config, tmp_path, monkeypatch):
    ca = tmp_path / "ca.pem"
    ca.write_text("# organização")
    config(API_GATEWAY_EXTRA_CA_FILE=str(ca))
    _ligar(ctx)
    with monkeypatch.context() as m:  # como um portal que não validava a CA
        m.setattr(provisioning, "_gateway_extra_ca", lambda current: "# organização")
        _provisionar(ctx)
    assert "configuração do gateway" in _drift(ctx, cluster)
    _provisionar(ctx)
    assert {e.name: e.value for e in cluster.containers()["apigateway"].env}["GATEWAY_EXTRA_CA_PEM"] == ""
    assert _drift(ctx, cluster) == ""


@pytest.fixture()
def no_ar(ctx, monkeypatch):
    """Sistema ativo, pronto para a reconciliação e para o provisionamento de verdade."""
    monkeypatch.setattr(provisioning, "publish_app_by_slug", lambda slug: None)
    monkeypatch.setattr(provisioning, "publish_app", lambda system: None)
    monkeypatch.setattr(provisioning, "_provider_env", lambda provider: {})
    with session_scope() as s:
        s.get(System, ctx.id).status = SystemStatus.active


def _passada(ctx) -> None:
    provisioning._reconcile_system(kd.KubernetesProvisioningDriver(), ctx.id)


def test_trocar_a_chave_mestra_so_recria_quando_a_anterior_sai_do_chaveiro(ctx, cluster, config, no_ar):
    _ligar(ctx)
    provisioning.provision_system(get_system(ctx.id))
    pod, antiga = cluster.pods[POD], get_settings().secret_key

    config(SECRET_KEY="chave-mestra-nova", SECRET_KEY_PREVIOUS=antiga)
    _passada(ctx)
    assert cluster.pods[POD] is pod

    reencrypt_all()  # o passo que a troca manda fazer antes de remover a chave anterior
    config(SECRET_KEY_PREVIOUS="")
    _passada(ctx)
    novo = cluster.pods[POD]
    assert novo is not pod, get_system(ctx.id).status_message
    assert _drift(ctx, cluster) == ""
    chave = cluster.secrets[f"{POD}-env"][f"apigateway.{KEY_ENV}"]
    assert novo.metadata.annotations["appaiforge.apigw-key"] == api_gateway_key.fingerprint(chave)
    _passada(ctx)
    assert cluster.pods[POD] is novo


def test_trocar_a_chave_mestra_nao_recria_pod_sem_api(ctx, cluster, config, no_ar):
    provisioning.provision_system(get_system(ctx.id))
    pod, antiga = cluster.pods[POD], get_settings().secret_key
    config(SECRET_KEY="chave-mestra-nova", SECRET_KEY_PREVIOUS=antiga)
    reencrypt_all()
    config(SECRET_KEY_PREVIOUS="")
    _passada(ctx)
    assert cluster.pods[POD] is pod and _drift(ctx, cluster) == ""


def test_ativar_e_desativar_recriam_o_pod(ctx, cluster, no_ar, monkeypatch):
    """Pelo caminho de produção: a thread de `_refresh_systems`, `refresh_connections` e o driver."""
    monkeypatch.setattr(es, "_refresh_systems", RECRIAR_SISTEMAS)

    def esperar() -> None:
        for thread in threading.enumerate():
            if thread.name.startswith("refresh-conn-"):
                thread.join(30)
                assert not thread.is_alive()

    def ambiente() -> set[str]:
        return {e.name for e in cluster.containers()["agent"].env}

    provisioning.provision_system(get_system(ctx.id))
    sem_api = cluster.pods[POD]
    assert "EXTERNAL_API_OPENAI" not in ambiente()

    _sid, gid = _ligar(ctx)
    esperar()
    com_api = cluster.pods[POD]
    assert com_api is not sem_api
    assert "apigateway" in cluster.containers() and "EXTERNAL_API_OPENAI" in ambiente()

    es.deactivate(get_system(ctx.id), gid, actor=ctx.owner)
    esperar()
    assert cluster.pods[POD] is not com_api
    assert "apigateway" not in cluster.containers() and "EXTERNAL_API_OPENAI" not in ambiente()


@pytest.mark.parametrize("etapa", ["secret", "pod:create"])
def test_falha_no_meio_e_consertada_na_passada_seguinte(ctx, cluster, no_ar, etapa):
    _ligar(ctx)
    _provisionar(ctx)
    api_gateway_key.rotate(ctx.id)  # o Pod diverge: a passada o recria

    cluster.fail_once = etapa
    _passada(ctx)
    assert cluster.fail_once == "" and cluster.pods == {}
    assert get_system(ctx.id).status == SystemStatus.error

    _passada(ctx)
    chave = cluster.secrets[f"{POD}-env"][f"apigateway.{KEY_ENV}"]
    digital = cluster.pods[POD].metadata.annotations["appaiforge.apigw-key"]
    assert digital == api_gateway_key.fingerprint(chave)
    assert digital in api_gateway_key.accepted_fingerprints(ctx.id)
    assert _drift(ctx, cluster) == ""
    assert get_system(ctx.id).status == SystemStatus.active


# --- política de rede -----------------------------------------------------------------------------

def test_refresh_reaplica_a_politica_e_nao_recria(ctx, cluster):
    sid, gid = _ligar(ctx)
    _provisionar(ctx)
    pod, versao = cluster.pods[POD], _versao(ctx)
    assert 8443 not in cluster.general_ports()

    cluster.calls.clear()
    _mudar_destino(ctx, sid, "https://api.exemplo.com:8443")
    assert 8443 in cluster.general_ports()
    es.revoke_grant(gid, actor=ctx.admin)  # a última API: a porta fecha
    assert 8443 not in cluster.general_ports()
    assert cluster.calls == ["policy", "policy"]
    assert cluster.pods[POD] is pod and _versao(ctx) == versao


def test_excluir_o_segredo_fecha_a_porta(ctx, cluster):
    sid, _gid = _ligar(ctx, "https://api.exemplo.com:8443")
    _provisionar(ctx)
    assert 8443 in cluster.general_ports()
    es.delete_secret(sid, actor=ctx.admin)
    assert 8443 not in cluster.general_ports()


def test_refresh_sem_pod_nao_cria_politica(ctx, cluster):
    _ligar(ctx)
    provisioning.refresh_api_gateway(get_system(ctx.id))
    assert cluster.calls == [] and cluster.policies == {}


def test_refresh_usa_o_estado_atual_do_sistema(ctx, cluster):
    """Quem esperou a trava pode trazer um sistema lido antes de a internet ser desligada."""
    _ligar(ctx, "https://api.exemplo.com:8443")
    _provisionar(ctx)
    antigo = get_system(ctx.id)
    with session_scope() as s:
        s.get(System, ctx.id).internet_enabled = False
    provisioning.refresh_api_gateway(antigo)
    assert cluster.outside() == []


DESTINO = {"host": "litellm.ia.svc", "port": 80, "scheme": "http", "podPort": 4000}
PODS = {"namespace": "ia", "podLabels": {"app": "litellm"}}
PAR_PODS = {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "ia"}},
            "podSelector": {"matchLabels": {"app": "litellm"}}}


@pytest.mark.parametrize("extra, pares", [
    (PODS, [PAR_PODS]),
    ({"cidrs": ["10.20.0.0/24"]}, [{"ipBlock": {"cidr": "10.20.0.0/24"}}]),
    ({**PODS, "cidrs": ["10.20.0.0/24"]}, [PAR_PODS, {"ipBlock": {"cidr": "10.20.0.0/24"}}]),
])
def test_politica_do_destino_interno(ctx, cluster, config, extra, pares):
    config(API_GATEWAY_INTERNAL_DESTINATIONS=json.dumps([{**DESTINO, **extra}]),
           K8S_EGRESS_EXCEPT_CIDRS="169.254.0.0/16,10.0.0.0/8")
    _ligar(ctx, "http://litellm.ia.svc/v1", "litellm")
    _ligar(ctx, "http://litellm.ia.svc/v2", "litellm-2")  # mesmo destino: uma regra só
    _provisionar(ctx)
    proprias = [r for r in cluster.outside() if r["to"][0].get("ipBlock", {}).get("cidr") != "0.0.0.0/0"]
    assert proprias == [{"to": pares, "ports": [{"protocol": "TCP", "port": 4000}]}]
    assert not {80, 4000} & set(cluster.general_ports())


@pytest.mark.parametrize("pod_port, liberada, fechada", [(4000, 4000, 80), (None, 80, 4000)])
def test_destino_interno_sem_pods_nem_faixas_usa_a_regra_geral(ctx, cluster, config, pod_port, liberada, fechada):
    """Com a porta do Pod, que é a que a política vê; sem `podPort`, é a do endereço."""
    destino = {k: v for k, v in {**DESTINO, "podPort": pod_port}.items() if v is not None}
    config(API_GATEWAY_INTERNAL_DESTINATIONS=json.dumps([destino]),
           K8S_EGRESS_EXCEPT_CIDRS="169.254.0.0/16,10.0.0.0/8")
    _ligar(ctx, "http://litellm.ia.svc")
    _provisionar(ctx)
    [geral] = cluster.outside()
    assert geral["to"] == [{"ipBlock": {"cidr": "0.0.0.0/0", "except": ["169.254.0.0/16", "10.0.0.0/8"]}}]
    assert liberada in cluster.general_ports() and fechada not in cluster.general_ports()


def test_destino_http_fora_da_lista_nao_abre_porta(ctx, cluster, config):
    """O gateway recusa `http` não declarado: a porta aberta só serviria a quem o contornasse."""
    config(API_GATEWAY_INTERNAL_DESTINATIONS=json.dumps([{**DESTINO, **PODS, "port": 4000}]))
    _ligar(ctx, "http://litellm.ia.svc:4000", "litellm")
    _provisionar(ctx)
    assert {"to": [PAR_PODS], "ports": [{"protocol": "TCP", "port": 4000}]} in cluster.outside()
    config(API_GATEWAY_INTERNAL_DESTINATIONS="")
    provisioning.refresh_api_gateway(get_system(ctx.id))
    assert 4000 not in [p["port"] for r in cluster.outside() for p in r["ports"]]


def test_provisionar_com_sistema_velho_nao_reabre_portas(ctx, cluster, monkeypatch):
    monkeypatch.setattr(provisioning, "_provider_env", lambda provider: {})
    _ligar(ctx, "https://api.exemplo.com:8443")
    antigo = get_system(ctx.id)
    with session_scope() as s:
        s.get(System, ctx.id).internet_enabled = False
    provisioning.provision_system(antigo)
    assert cluster.outside() == []


def test_porta_padrao_https_mesmo_no_modo_restrito_sem_dominios(ctx, cluster):
    with session_scope() as s:
        s.get(System, ctx.id).restricted_network = True
        s.execute(delete(AllowedDomain).where(AllowedDomain.system_id == ctx.id))
    _provisionar(ctx)
    assert cluster.general_ports() == []
    _ligar(ctx)
    provisioning.refresh_api_gateway(get_system(ctx.id))
    assert cluster.general_ports() == [443]


def test_destino_ininteligivel_nao_impede_a_politica(ctx, cluster, monkeypatch):
    _ligar(ctx, "https://api.exemplo.com:8443")
    boa = es._active_apis(ctx.id)
    ruim = SimpleNamespace(base_url="https://api.exemplo.com:porta")
    monkeypatch.setattr(es, "_active_apis", lambda sid: [ruim, *boa])
    kd._apply_network_policy(get_system(ctx.id), get_settings())
    assert 8443 in cluster.general_ports()


def test_internet_desligada_sem_portas_de_api(ctx, cluster, config):
    config(API_GATEWAY_INTERNAL_DESTINATIONS=json.dumps([{**DESTINO, **PODS}]))
    _ligar(ctx, "https://api.exemplo.com:8443")
    _ligar(ctx, "http://litellm.ia.svc", "litellm")
    with session_scope() as s:
        s.get(System, ctx.id).internet_enabled = False
    _provisionar(ctx)
    assert cluster.outside() == []


# --- ativação --------------------------------------------------------------------------------------

def test_ativar_no_kubernetes_e_aceito(ctx):
    _sid, gid = _ligar(ctx)  # passa por `_check_eligible`, com o driver de verdade
    assert es.list_system_secrets(ctx.id)[0]["active"] is True
    es.deactivate(get_system(ctx.id), gid, actor=ctx.owner)


def test_ativar_em_driver_sem_suporte_segue_recusado(ctx, monkeypatch):
    monkeypatch.setattr(kd.KubernetesProvisioningDriver, "supports_api_gateway", False)
    with pytest.raises(es.GatewayUnsupported):
        _ligar(ctx)
