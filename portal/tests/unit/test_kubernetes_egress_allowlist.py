"""Lista de destinos do proxy de saída no driver Kubernetes (change proxy-sem-recriar-pod): trocar a
lista, o modo restrito ou o acesso à internet não recria o Pod. Com banco de verdade e a API do
cluster simulada em memória."""

import json

import pytest
from kubernetes import client as k8s
from kubernetes.client.rest import ApiException
from tests.unit.test_kubernetes_api_gateway import POD, _drift, _provisionar, cluster, config, ctx  # noqa: F401

from appaiforge import provisioning
from appaiforge.drivers import ComputeUnitNotFound
from appaiforge.drivers import kubernetes_driver as kd
from appaiforge.services import network_policy as np
from appaiforge.services.systems import get_system

LISTA = f"{POD}-egress"


@pytest.fixture()
def no_ar(ctx, cluster, monkeypatch):  # noqa: F811
    """Pod criado e as trocas aplicadas na hora, sem thread."""
    monkeypatch.setattr(np, "_refresh_sidecar_async",
                        lambda sid: provisioning.refresh_https_allowlist(get_system(sid)))
    _provisionar(ctx)
    cluster.calls.clear()
    return ctx


def _lista(cluster) -> list:  # noqa: F811
    return json.loads(cluster.config_maps[LISTA]["allowed-hosts.json"])


def _anotacao(cluster) -> str:  # noqa: F811
    return cluster.pods[POD].metadata.annotations["appaiforge.egress-allowlist"]


def test_lista_montada_so_no_proxy_e_fora_do_ambiente(no_ar, cluster):  # noqa: F811
    containers = cluster.containers()
    for name, container in containers.items():
        montagens = [m.mount_path for m in container.volume_mounts or [] if m.name == "allowlist"]
        assert montagens == (["/etc/httpsproxy"] if name == "httpsproxy" else []), name
    proxy = containers["httpsproxy"]
    assert all(m.read_only and not m.sub_path for m in proxy.volume_mounts)
    env = {e.name: e.value for e in proxy.env}
    assert env["ALLOWED_HOSTS_FILE"] == "/etc/httpsproxy/allowed-hosts.json" and "ALLOWED_HOSTS" not in env
    assert ["pypi.org", 443] in _lista(cluster)
    assert _drift(no_ar, cluster) == ""


def test_trocas_de_rede_nao_recriam_o_pod(no_ar, cluster):  # noqa: F811
    pod = cluster.pods[POD]
    vistas = {_anotacao(cluster)}

    np.set_restricted_network(no_ar.id, True, actor=no_ar.admin)
    np.add_allowed_domain(no_ar.id, "api.exemplo.com", actor=no_ar.admin)
    assert ["api.exemplo.com", 443] in _lista(cluster)
    vistas.add(_anotacao(cluster))

    dominio = next(d for d in np.list_allowed_domains(no_ar.id) if d["domain"] == "api.exemplo.com")
    np.remove_allowed_domain(no_ar.id, dominio["id"], actor=no_ar.admin)
    assert ["api.exemplo.com", 443] not in _lista(cluster)

    cluster.calls.clear()
    np.set_internet_enabled(no_ar.id, False, actor=no_ar.admin)
    assert _lista(cluster) == [] and cluster.general_ports() == []
    assert cluster.calls == ["policy", "allowlist", "pod:patch"]  # a política fecha primeiro
    vistas.add(_anotacao(cluster))

    assert len(vistas) == 3 and cluster.pods[POD] is pod


def test_lista_igual_nao_mexe_no_pod(no_ar, cluster):  # noqa: F811
    provisioning.refresh_https_allowlist(get_system(no_ar.id))
    assert "pod:patch" not in cluster.calls


def test_usa_o_estado_atual_e_nao_o_de_quem_esperou(no_ar, cluster):  # noqa: F811
    antigo = get_system(no_ar.id)
    np.set_internet_enabled(no_ar.id, False, actor=no_ar.admin)
    provisioning.refresh_https_allowlist(antigo)
    assert _lista(cluster) == []


@pytest.mark.parametrize("falha", ["allowlist", "pod:patch"])
def test_reconciliacao_completa_a_troca_que_falhou(no_ar, cluster, falha):  # noqa: F811
    cluster.fail_once = falha
    with pytest.raises(ApiException):
        np.set_internet_enabled(no_ar.id, False, actor=no_ar.admin)
    antes = _anotacao(cluster)
    kd.KubernetesProvisioningDriver().reconcile_one(no_ar.id, "gw-x")
    assert _lista(cluster) == [] and _anotacao(cluster) != antes
    assert "pod:create" not in cluster.calls


def test_pod_antigo_e_recriado_uma_vez(no_ar, cluster, monkeypatch):  # noqa: F811
    proxy = cluster.containers()["httpsproxy"]
    proxy.volume_mounts = None
    proxy.env = [k8s.V1EnvVar(name="ALLOWED_HOSTS", value="[]")]
    assert "lista de destinos no ambiente" in _drift(no_ar, cluster)
    with pytest.raises(ComputeUnitNotFound):
        kd.KubernetesProvisioningDriver().reconcile_one(no_ar.id, "gw-x")
    recriados = []
    monkeypatch.setattr(provisioning, "provision_system", lambda system: recriados.append(system.id))
    np.set_internet_enabled(no_ar.id, False, actor=no_ar.admin)
    assert recriados == [no_ar.id]


def test_pod_ausente_nao_e_criado_pela_troca_e_remover_apaga_a_lista(no_ar, cluster):  # noqa: F811
    cluster.pods.clear()
    np.set_internet_enabled(no_ar.id, False, actor=no_ar.admin)
    assert cluster.pods == {}
    cluster.delete_namespaced_secret = lambda *args: None
    cluster.delete_namespaced_network_policy = lambda *args: None
    kd.KubernetesProvisioningDriver().remove(get_system(no_ar.id))
    assert LISTA not in cluster.config_maps


def test_sem_poder_gravar_a_lista_o_pod_no_ar_continua(no_ar, cluster, monkeypatch):  # noqa: F811
    """Role sem `update` em configmaps: recriar falha antes de apagar o Pod que funciona."""
    def negado(*args):
        raise ApiException(status=403)

    monkeypatch.setattr(kd, "_upsert_allowlist", negado)
    with pytest.raises(ApiException):
        _provisionar(no_ar)
    assert POD in cluster.pods
