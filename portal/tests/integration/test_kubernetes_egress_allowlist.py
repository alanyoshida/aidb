"""Integração com um cluster real da troca de destinos do proxy de saída sem recriar o Pod (change
proxy-sem-recriar-pod). Requer o cluster de `test_kubernetes_driver`, saída para `pypi.org` e a imagem
base deste código no nó (`APPAIFORGE_BASE_IMAGE`; padrão: a da versão do portal)."""

import time

import pytest
from tests.integration import test_kubernetes_driver as base
from tests.integration.test_kubernetes_driver import k8s_env, system  # noqa: F401

pytestmark = base.pytestmark

NAMESPACE = "appaiforge-test"
PRAZO = 15  # segundos para uma troca valer; medido: poucos segundos


def _pelo_proxy(system, url: str) -> bool:  # noqa: F811
    """A conexão passa pelo proxy? O destino responde qualquer coisa; recusado, o curl falha no CONNECT."""
    from appaiforge.drivers.kubernetes_driver import _exec

    code, _out, _err = _exec(system, "agent", [
        "curl", "-s", "-o", "/dev/null", "--max-time", "8", "-x", "http://127.0.0.1:15500", url], timeout=20)
    return code == 0


def _esperar(system, url: str, permitido: bool) -> float:  # noqa: F811
    inicio = time.monotonic()
    while _pelo_proxy(system, url) is not permitido:
        if time.monotonic() - inicio > PRAZO:
            pytest.fail(f"{url} {'não passou' if permitido else 'seguiu passando'} depois de {PRAZO} s")
        time.sleep(0.5)
    return round(time.monotonic() - inicio, 1)


def _identidade(nome: str) -> tuple:
    pod = base._k8s_api().read_namespaced_pod(nome, NAMESPACE)
    return pod.metadata.uid, sorted((c.name, c.container_id, c.restart_count) for c in pod.status.container_statuses)


def test_trocas_de_rede_valem_em_segundos_no_mesmo_pod(system, monkeypatch, record_property):  # noqa: F811
    from tests.conftest import admin_user

    from appaiforge import provisioning
    from appaiforge.services import network_policy as np
    from appaiforge.services.systems import get_system

    monkeypatch.setattr(np, "_refresh_sidecar_async",
                        lambda sid: provisioning.refresh_https_allowlist(get_system(sid)))
    admin = admin_user()
    provisioning.provision_system(system)
    atual = get_system(system.id)
    nome = provisioning.system_container_name(system.slug)
    base._wait_pod_running(nome, timeout_s=90)
    antes = _identidade(nome)
    pypi, npm = "https://pypi.org/simple/", "https://registry.npmjs.org/"
    tempos = {}

    _esperar(atual, pypi, True)
    assert _pelo_proxy(atual, npm) and not _pelo_proxy(atual, "https://example.com/")

    np.set_internet_enabled(system.id, False, actor=admin)
    tempos["desligar a internet"] = _esperar(atual, pypi, False)
    np.set_internet_enabled(system.id, True, actor=admin)
    tempos["religar a internet"] = _esperar(atual, pypi, True)

    np.set_restricted_network(system.id, True, actor=admin)
    np.add_allowed_domain(system.id, "example.com", actor=admin)
    tempos["incluir um domínio"] = _esperar(atual, "https://example.com/", True)
    dominio = next(d for d in np.list_allowed_domains(system.id) if d["domain"] == "registry.npmjs.org")
    np.remove_allowed_domain(system.id, dominio["id"], actor=admin)
    tempos["tirar um domínio"] = _esperar(atual, npm, False)
    assert _pelo_proxy(atual, pypi)

    provisioning.reconcile()
    assert _identidade(nome) == antes, "o Pod ou um container foi recriado"
    record_property("segundos", str(tempos))
    print("segundos até valer:", tempos)
