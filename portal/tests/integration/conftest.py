"""Fixtures compartilhadas dos testes de integração (Docker real)."""

import functools
import os
import socket
import threading
import time
from types import SimpleNamespace

import pytest


@pytest.fixture()
def docker_env(tmp_path, monkeypatch):
    """Ambiente de provisionamento isolado: workspaces e config dinâmica em tmp."""
    monkeypatch.setenv("APPAIFORGE_WORKSPACES_DIR", str(tmp_path / "workspaces"))
    monkeypatch.setenv("APPAIFORGE_HOST_WORKSPACES_DIR", str(tmp_path / "workspaces"))
    monkeypatch.setenv("APPAIFORGE_DYNAMIC_CONFIG_DIR", str(tmp_path / "dynamic"))
    # configs_dir/host_config_dir também precisam ser isolados: write_opencode_config
    # e write_agent_profile escrevem ali, e o default (/configs) não é gravável
    # fora do container do portal.
    monkeypatch.setenv("APPAIFORGE_CONFIGS_DIR", str(tmp_path / "configs"))
    monkeypatch.setenv("APPAIFORGE_HOST_CONFIG_DIR", str(tmp_path / "configs"))
    from appaiforge.config import get_settings

    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def remove_system_containers(slug: str) -> None:
    """Remove o container do sistema e seus sidecars (dbgate/httpsproxy), se existirem.

    Sem isto, cada teste de integração que chama `provision_system` deixa um
    container órfão no host ao terminar — já acumulou 166 containers numa
    sessão e travou a máquina do usuário. Sidecars primeiro (dependem do
    netns do container principal via `network_mode: container:<id>`), mesma
    ordem que `provisioning.provision_system` usa ao recriar."""
    import docker as docker_sdk

    from appaiforge.edge import system_container_name
    from appaiforge.provisioning import apigateway_sidecar_name, dbgate_sidecar_name, httpsproxy_sidecar_name

    client = docker_sdk.from_env()
    for name in (
        apigateway_sidecar_name(slug), httpsproxy_sidecar_name(slug), dbgate_sidecar_name(slug),
        system_container_name(slug),
    ):
        try:
            client.containers.get(name).remove(force=True)
        except docker_sdk.errors.NotFound:
            pass


def delete_all(deletions) -> None:
    """Chama cada exclusão, aceita o que já não existe (404) e vai até o fim mesmo se uma falhar: o erro
    sai depois, e o resto não fica para trás no cluster."""
    from kubernetes.client.rest import ApiException

    errors = []
    for delete in deletions:
        try:
            delete()
        except ApiException as exc:
            if exc.status != 404:
                errors.append(exc)
        except Exception as exc:  # noqa: BLE001 - cluster fora do ar no meio da limpeza
            errors.append(exc)
    if errors:
        raise ExceptionGroup("a limpeza do teste deixou objetos no cluster", errors)


def remove_k8s_system(slug: str, namespace: str) -> None:
    """Remove do cluster tudo o que o driver Kubernetes cria para um sistema de teste: Pod, ConfigMaps,
    Secret, política de rede, Service, os dois PVCs e as rotas dos dois modos. Só por nome exato."""
    from kubernetes import client as k8s

    from appaiforge.drivers.kubernetes_driver import (
        _all_route_objects, _allowlist_name, _config_map_name, _delete_custom, _gitdir_pvc_name, _secret_name,
        _workspace_pvc_name,
    )
    from appaiforge.edge import system_container_name

    api, name = k8s.CoreV1Api(), system_container_name(slug)
    delete_all([functools.partial(delete, resource_name) for delete, resource_name in (
        (lambda n: api.delete_namespaced_pod(n, namespace, grace_period_seconds=0), name),
        (lambda n: api.delete_namespaced_config_map(n, namespace), _config_map_name(slug)),
        (lambda n: api.delete_namespaced_config_map(n, namespace), _allowlist_name(slug)),
        (lambda n: api.delete_namespaced_secret(n, namespace), _secret_name(slug)),
        (lambda n: k8s.NetworkingV1Api().delete_namespaced_network_policy(n, namespace), name),
        (lambda n: api.delete_namespaced_service(n, namespace), name),
        (lambda n: api.delete_namespaced_persistent_volume_claim(n, namespace), _workspace_pvc_name(slug)),
        (lambda n: api.delete_namespaced_persistent_volume_claim(n, namespace), _gitdir_pvc_name(slug)),
    )] + [functools.partial(_delete_custom, k8s.CustomObjectsApi(), namespace, *route)
          for route in _all_route_objects(name)])


@pytest.fixture()
def system(docker_env, clean_db):
    from appaiforge import auth
    from appaiforge.models import UserType
    from appaiforge.services import catalog
    from appaiforge.services.systems import create_system

    # sem isto, system.provider ("glm" por padrão) não resolve provider_id/base_url
    # no catalog (tabela vazia após clean_db) — mesmo padrão dos fixtures unitários
    # (ver `editor` em test_llm_provisioning.py)
    catalog.ensure_presets()
    editor = auth.create_user("prov@t.local", "pw", UserType.editor.value)
    sys = create_system(editor, "Sistema Prov", f"prov-{os.urandom(3).hex()}")
    yield sys
    remove_system_containers(sys.slug)


def start_http_server(app):
    """Sobe `app` num HTTP real, em todas as interfaces do host; devolve (porta, `stop`)."""
    import uvicorn

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)

    def stop() -> None:
        server.should_exit = True
        thread.join(timeout=10)
        assert not thread.is_alive(), "o portal de teste não parou em 10s"

    thread.start()
    deadline = time.time() + 10
    while not server.started:
        assert thread.is_alive() and time.time() < deadline, "o portal de teste não subiu em 10s"
        time.sleep(0.05)
    return port, stop


@pytest.fixture()
def serve_portal(docker_env, monkeypatch):
    """Devolve `serve(app)`: sobe as rotas internas do portal que o teste precisa num HTTP real e
    aponta os sidecars para ele (`APPAIFORGE_PORTAL_INTERNAL_URL`), pelo IP do gateway da rede
    Docker: um container não alcança o `localhost` do processo do pytest. `serve` devolve
    `gateway` (esse IP, por onde também se chega ao Postgres de teste) e `stop()`, que derruba o servidor."""
    import docker as docker_sdk

    from appaiforge.config import get_settings
    from appaiforge.provisioning import ensure_network

    running = []

    def serve(app) -> SimpleNamespace:
        ensure_network()
        network = docker_sdk.from_env().networks.get(get_settings().docker_network)
        gateway = network.attrs["IPAM"]["Config"][0]["Gateway"]
        port, stop = start_http_server(app)
        running.append(stop)
        monkeypatch.setenv("APPAIFORGE_PORTAL_INTERNAL_URL", f"http://{gateway}:{port}")
        get_settings.cache_clear()
        return SimpleNamespace(gateway=gateway, stop=stop)

    yield serve
    for stop in running:
        stop()


@pytest.fixture()
def git_ssh_server(tmp_path):
    """Servidor git por SSH efêmero com um repositório bare vazio (change add-system-git-remote)."""
    from git_ssh_server import start_server

    server = start_server(str(tmp_path / "git-ssh"))
    try:
        yield server
    finally:
        server.container.remove(force=True)
