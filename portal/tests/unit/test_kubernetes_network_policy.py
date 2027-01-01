"""NetworkPolicy por sistema no driver Kubernetes (change isolate-system-pod-network): o manifesto
gerado e quando o driver o aplica e apaga. Sem cluster: NetworkingV1Api falso, gravando as
chamadas."""

from types import SimpleNamespace

import pytest
from kubernetes.client.exceptions import ApiException

from appaiforge.config import get_settings
from appaiforge.drivers import kubernetes_driver as kd
from appaiforge.edge import system_container_name

CHART_ENV = {
    "K8S_NAMESPACE": "sis",
    "K8S_PORTAL_NAMESPACE": "aidb",
    "K8S_PORTAL_POD_LABELS": "app.kubernetes.io/component=portal,app.kubernetes.io/instance=aidb",
    "K8S_INGRESS_NAMESPACE": "aidb",
}
PORTAL_PEER = {
    "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "aidb"}},
    "podSelector": {"matchLabels": {"app.kubernetes.io/component": "portal", "app.kubernetes.io/instance": "aidb"}},
}
TRAEFIK_PEER = {
    "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "aidb"}},
    "podSelector": {"matchLabels": {"app.kubernetes.io/name": "traefik"}},
}
DNS_PEER = {
    "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "kube-system"}},
    "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}},
}


@pytest.fixture
def settings(monkeypatch):
    def apply(**env):
        for key, value in env.items():
            monkeypatch.setenv(f"APPAIFORGE_{key}", value)
        get_settings.cache_clear()
        return get_settings()

    get_settings.cache_clear()
    yield apply
    get_settings.cache_clear()


def _policy(settings, ports=(443, 5432), **env) -> dict:
    return kd.system_network_policy(
        "sis", "appaiforge-sys-vendas", "vendas", app_port=8080, harness_port=4096,
        egress_tcp_ports=list(ports), settings=settings(**{**CHART_ENV, **env}),
    )


def test_seleciona_so_o_pod_do_sistema_e_nega_entrada_e_saida(settings):
    policy = _policy(settings)
    assert policy["apiVersion"] == "networking.k8s.io/v1" and policy["kind"] == "NetworkPolicy"
    assert policy["metadata"]["name"] == "appaiforge-sys-vendas"
    assert policy["metadata"]["namespace"] == "sis"
    assert policy["spec"]["podSelector"] == {"matchLabels": {"appaiforge.slug": "vendas"}}
    assert policy["spec"]["policyTypes"] == ["Ingress", "Egress"]


def test_entrada_so_do_traefik_na_app_e_do_portal_na_app_e_no_harness(settings):
    ingress = _policy(settings)["spec"]["ingress"]
    assert ingress == [
        {"from": [TRAEFIK_PEER], "ports": [{"protocol": "TCP", "port": 8080}]},
        {"from": [PORTAL_PEER], "ports": [{"protocol": "TCP", "port": 4096}, {"protocol": "TCP", "port": 8080}]},
    ]


def test_nenhum_par_de_entrada_e_outro_sistema_ou_o_namespace_inteiro(settings):
    for rule in _policy(settings)["spec"]["ingress"]:
        for peer in rule["from"]:
            assert peer["podSelector"]["matchLabels"], "seletor vazio liberaria todo Pod do namespace"
            assert "appaiforge.managed" not in peer["podSelector"]["matchLabels"]


def test_saida_dns_portal_e_portas_tcp_do_sistema(settings):
    egress = _policy(settings, ports=(5432, 443, 443))["spec"]["egress"]
    assert egress == [
        {"to": [DNS_PEER], "ports": [{"protocol": "UDP", "port": 53}, {"protocol": "TCP", "port": 53}]},
        {"to": [PORTAL_PEER], "ports": [{"protocol": "TCP"}]},
        {"to": [{"ipBlock": {"cidr": "0.0.0.0/0", "except": ["169.254.0.0/16"]}}],
         "ports": [{"protocol": "TCP", "port": 443}, {"protocol": "TCP", "port": 5432}]},
    ]


def test_udp_so_para_o_dns_do_cluster(settings):
    """O confinamento do agente só cobre TCP; na rede do Pod, UDP sai só para o DNS do cluster."""
    udp = [(rule["to"], port) for rule in _policy(settings)["spec"]["egress"]
           for port in rule["ports"] if port["protocol"] != "TCP"]
    assert udp == [([DNS_PEER], {"protocol": "UDP", "port": 53})]
    for rule in _policy(settings)["spec"]["egress"]:
        assert all("protocol" in port for port in rule["ports"]), "porta sem protocolo liberaria além de TCP"
        assert rule["ports"], "regra sem portas liberaria todo protocolo"


def test_sem_porta_de_saida_nao_ha_regra_para_fora(settings):
    """Internet desligada e nenhum banco: só DNS e portal."""
    egress = _policy(settings, ports=())["spec"]["egress"]
    assert [list(rule["to"][0]) for rule in egress] == [
        ["namespaceSelector", "podSelector"], ["namespaceSelector", "podSelector"]]


def test_faixas_negadas_na_saida_vem_da_configuracao(settings):
    egress = _policy(settings, K8S_EGRESS_EXCEPT_CIDRS="169.254.0.0/16, 10.42.0.0/16")["spec"]["egress"]
    assert egress[-1]["to"] == [{"ipBlock": {"cidr": "0.0.0.0/0", "except": ["169.254.0.0/16", "10.42.0.0/16"]}}]
    egress = _policy(settings, K8S_EGRESS_EXCEPT_CIDRS="")["spec"]["egress"]
    assert egress[-1]["to"] == [{"ipBlock": {"cidr": "0.0.0.0/0"}}]


def test_portal_fora_do_cluster_nao_ganha_regra(settings):
    policy = _policy(settings, K8S_PORTAL_POD_LABELS="")
    assert policy["spec"]["ingress"] == [{"from": [TRAEFIK_PEER], "ports": [{"protocol": "TCP", "port": 8080}]}]
    assert len(policy["spec"]["egress"]) == 2  # DNS e portas do sistema


def test_controlador_com_hostnetwork_e_dns_local_do_no_entram_por_cidr(settings):
    policy = _policy(settings, K8S_INGRESS_CIDRS="10.0.0.0/24", K8S_DNS_CIDRS="169.254.20.10/32",
                     K8S_INGRESS_NAMESPACE="")
    any_namespace = {"namespaceSelector": {}, "podSelector": {"matchLabels": {"app.kubernetes.io/name": "traefik"}}}
    assert policy["spec"]["ingress"][0]["from"] == [any_namespace, {"ipBlock": {"cidr": "10.0.0.0/24"}}]
    assert policy["spec"]["egress"][0]["to"] == [DNS_PEER, {"ipBlock": {"cidr": "169.254.20.10/32"}}]


# --- portas de saída calculadas ---------------------------------------------------------------

def _system(**over):
    base = dict(id="s1", slug="vendas", agent_profile="opencode", kind="agent",
                internet_enabled=True, restricted_network=False)
    return SimpleNamespace(**{**base, **over})


def _wire_ports(monkeypatch, allow, connections):
    from appaiforge.services import connections as conn_service
    from appaiforge.services import external_secrets as es
    from appaiforge.services import network_policy as np_service

    monkeypatch.setattr(np_service, "final_https_allowlist", lambda system: allow)
    monkeypatch.setattr(conn_service, "active_connections", lambda system_id: connections)
    monkeypatch.setattr(es, "_active_apis", lambda system_id: [])


def test_portas_de_saida_do_proxy_e_dos_bancos(monkeypatch, settings):
    _wire_ports(monkeypatch, [("pypi.org", 443), ("litellm.exemplo.com", 8443)], [
        SimpleNamespace(kind="postgres", port=5432),
        SimpleNamespace(kind="mysql", port=3306),
        SimpleNamespace(kind="bigquery", port=None),
    ])
    assert kd._egress_tcp_ports(_system(), settings()) == [443, 3306, 5432, 8443]


def test_sem_internet_e_sem_banco_nenhuma_porta(monkeypatch, settings):
    _wire_ports(monkeypatch, [], [])
    assert kd._egress_tcp_ports(_system(internet_enabled=False), settings()) == []


def test_porta_do_broker_so_com_ele_ligado_e_sistema_com_agente(monkeypatch, settings):
    _wire_ports(monkeypatch, [], [])
    on = settings(INFERENCE_BROKER_ENABLED="true", INFERENCE_BROKER_URL="http://broker:4001")
    assert kd._egress_tcp_ports(_system(), on) == [4001]
    assert kd._egress_tcp_ports(_system(kind="deploy_only"), on) == []


BROKER_IN_CLUSTER = dict(
    INFERENCE_BROKER_ENABLED="true", INFERENCE_BROKER_URL="http://aidb-broker.aidb.svc.cluster.local:4001",
    K8S_BROKER_NAMESPACE="aidb", K8S_BROKER_POD_LABELS="app.kubernetes.io/component=inference-broker")


def test_broker_no_cluster_ganha_regra_so_para_os_pods_dele(monkeypatch, settings):
    """Change broker-no-chart: a porta dele não entra na regra geral, que alcança qualquer destino."""
    on = settings(**BROKER_IN_CLUSTER)
    broker = ("aidb-broker.aidb.svc.cluster.local", 4001)
    _wire_ports(monkeypatch, [("pypi.org", 443), broker], [])
    assert kd._egress_tcp_ports(_system(), on) == [443]
    assert kd._broker_peers(_system(), on) == [([{
        "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "aidb"}},
        "podSelector": {"matchLabels": {"app.kubernetes.io/component": "inference-broker"}}}], 4001)]
    assert kd._broker_peers(_system(kind="deploy_only"), on) == []
    # outro destino na mesma porta continua na regra geral
    _wire_ports(monkeypatch, [("outro.exemplo.com", 4001), broker], [])
    assert kd._egress_tcp_ports(_system(), on) == [4001]


def test_caminho_ate_o_llm_de_cada_sistema(settings):
    """É o que a reconciliação compara para recriar o Pod ao ligar, desligar ou mudar o broker."""
    on = settings(**BROKER_IN_CLUSTER)
    assert kd._inference_route(_system(), on) == BROKER_IN_CLUSTER["INFERENCE_BROKER_URL"]
    assert kd._inference_route(_system(kind="deploy_only"), on) == "provedor"
    assert kd._inference_route(_system(), settings(INFERENCE_BROKER_ENABLED="false")) == "provedor"


# --- aplicação pelo driver --------------------------------------------------------------------

class _Networking:
    def __init__(self, existing=()):
        self.objects = {name: {} for name in existing}
        self.calls: list[tuple] = []

    def replace_namespaced_network_policy(self, name, namespace, body):
        self.calls.append(("replace", namespace, name))
        if name not in self.objects:
            raise ApiException(status=404)
        self.objects[name] = body

    def create_namespaced_network_policy(self, namespace, body):
        self.calls.append(("create", namespace, body["metadata"]["name"]))
        self.objects[body["metadata"]["name"]] = body

    def delete_namespaced_network_policy(self, name, namespace):
        self.calls.append(("delete", namespace, name))
        if self.objects.pop(name, None) is None:
            raise ApiException(status=404)


NAME = system_container_name("vendas")


def _wire(monkeypatch, networking):
    monkeypatch.setattr(kd, "_networking_api", lambda: networking)
    _wire_ports(monkeypatch, [("pypi.org", 443)], [])


def test_cria_quando_nao_existe_e_substitui_no_lugar_quando_existe(monkeypatch, settings):
    networking = _Networking()
    _wire(monkeypatch, networking)
    kd._apply_network_policy(_system(), settings(**CHART_ENV))
    assert networking.calls == [("replace", "sis", NAME), ("create", "sis", NAME)]
    assert networking.objects[NAME]["spec"]["policyTypes"] == ["Ingress", "Egress"]

    networking.calls.clear()
    kd._apply_network_policy(_system(), settings(**CHART_ENV))
    assert networking.calls == [("replace", "sis", NAME)]  # sem apagar: nenhuma janela sem política


def test_desligada_apaga_a_politica_que_existir(monkeypatch, settings):
    networking = _Networking(existing=[NAME])
    _wire(monkeypatch, networking)
    off = settings(**CHART_ENV, K8S_NETWORK_POLICY_ENABLED="false")
    kd._apply_network_policy(_system(), off)
    kd._apply_network_policy(_system(), off)  # já apagada: 404 é sucesso
    assert networking.calls == [("delete", "sis", NAME), ("delete", "sis", NAME)]
    assert networking.objects == {}


def test_erro_da_api_ao_aplicar_nao_e_engolido(monkeypatch, settings):
    """Sem a permissão na Role, o provisionamento falha em vez de subir um Pod sem política."""
    class Forbidden(_Networking):
        def replace_namespaced_network_policy(self, name, namespace, body):
            raise ApiException(status=403)

    _wire(monkeypatch, Forbidden())
    with pytest.raises(ApiException):
        kd._apply_network_policy(_system(), settings(**CHART_ENV))


class _Core:
    """CoreV1Api falso, o bastante para provision/remove/reconcile_one."""

    def __init__(self, log):
        self.log = log

    def delete_namespaced_pod(self, name, namespace, **kwargs):
        self.log.append("pod:delete")

    def create_namespaced_pod(self, namespace, pod):
        self.log.append("pod:create")
        return SimpleNamespace(metadata=SimpleNamespace(uid="uid-1"))

    def read_namespaced_pod(self, name, namespace):
        return SimpleNamespace(spec=SimpleNamespace(containers=[SimpleNamespace(name="git", image="x")]))

    def delete_namespaced_config_map(self, name, namespace):
        raise ApiException(status=404)

    def delete_namespaced_secret(self, name, namespace):
        self.log.append("secret:delete")


def _wire_driver(monkeypatch, log):
    monkeypatch.setattr(kd, "_api", lambda: _Core(log))
    monkeypatch.setattr(kd, "_apply_network_policy", lambda system, settings: log.append("policy:apply"))
    monkeypatch.setattr(kd, "_delete_network_policy", lambda namespace, name: log.append("policy:delete"))


def test_provision_aplica_a_politica_antes_de_criar_o_pod(monkeypatch, settings):
    settings(**CHART_ENV)
    log: list[str] = []
    _wire_driver(monkeypatch, log)
    for helper in ("_ensure_workspace_pvc", "_ensure_gitdir_pvc", "_upsert_config_map"):
        monkeypatch.setattr(kd, helper, lambda *args, **kwargs: None)
    monkeypatch.setattr(kd, "_upsert_allowlist", lambda *args: "resumo")
    for helper in ("_agent_container", "_httpsproxy_container", "_git_container"):
        monkeypatch.setattr(kd, helper, lambda *args, **kwargs: None)
    monkeypatch.setattr(kd, "_credential_env_name", lambda system, profile: "")
    monkeypatch.setattr(kd, "_externalize_secrets", lambda *args: {})
    monkeypatch.setattr(kd, "_upsert_secret", lambda *args: log.append("secret:apply"))
    monkeypatch.setattr(kd.k8s, "V1PodSpec", lambda **kwargs: None)

    from appaiforge.models import ExecutionMode
    from appaiforge.services import external_secrets as es

    monkeypatch.setattr(es, "has_active_apis", lambda system_id: False)
    system = _system(execution_mode=ExecutionMode.sandboxed)
    assert kd.KubernetesProvisioningDriver().provision(system, env={}, manifest=[]) == "uid-1"
    assert log.index("policy:apply") < log.index("pod:create")
    assert log.index("secret:apply") < log.index("pod:create")  # o Pod referencia o Secret


def test_remove_apaga_a_politica_depois_do_pod(monkeypatch, settings):
    settings(**CHART_ENV)
    log: list[str] = []
    _wire_driver(monkeypatch, log)
    kd.KubernetesProvisioningDriver().remove(_system())
    assert log == ["pod:delete", "secret:delete", "policy:delete"]


def test_reconciliacao_reaplica_a_politica_sem_recriar_o_pod(monkeypatch, settings):
    from appaiforge.services import systems

    settings(**CHART_ENV)
    log: list[str] = []
    _wire_driver(monkeypatch, log)
    monkeypatch.setattr(kd, "_spec_drift", lambda pod, system_id, settings: "")
    monkeypatch.setattr(kd, "_publish_allowlist", lambda *args: log.append("allowlist"))
    monkeypatch.setattr(systems, "get_system", lambda system_id: _system())
    kd.KubernetesProvisioningDriver().reconcile_one("s1", "vendas")
    assert log == ["policy:apply", "allowlist"]
