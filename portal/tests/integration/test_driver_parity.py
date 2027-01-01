"""Paridade observável entre os drivers de provisionamento (change `add-kubernetes-driver`,
requirement "Paridade observável entre drivers de provisionamento", capability
`container-driver-kubernetes`): o mesmo cenário, exercitado só através da interface comum
(`provisioning.py` + `get_driver()`), produz o mesmo resultado observável nos dois drivers —
sem nenhuma chamada direta ao SDK do Docker ou ao client do Kubernetes neste arquivo."""

import os

import pytest
from tests.conftest import admin_user
from tests.integration.test_api_gateway import _esperar_refresh

pytestmark = [pytest.mark.integration]

DRIVERS = ["docker"]
try:
    from kubernetes import config as k8s_config

    k8s_config.load_kube_config(context="kind-appaiforge-dev")
    DRIVERS.append("kubernetes")
except Exception:
    pass


def _setup_env(driver: str, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("APPAIFORGE_WORKSPACES_DIR", str(tmp_path / "workspaces"))
    monkeypatch.setenv("APPAIFORGE_HOST_WORKSPACES_DIR", str(tmp_path / "workspaces"))
    monkeypatch.setenv("APPAIFORGE_DYNAMIC_CONFIG_DIR", str(tmp_path / "dynamic"))
    monkeypatch.setenv("APPAIFORGE_CONFIGS_DIR", str(tmp_path / "configs"))
    monkeypatch.setenv("APPAIFORGE_HOST_CONFIG_DIR", str(tmp_path / "configs"))
    monkeypatch.setenv("APPAIFORGE_PROVISIONING_DRIVER", driver)
    if driver == "kubernetes":
        monkeypatch.setenv("APPAIFORGE_K8S_NAMESPACE", "appaiforge-test")
    from appaiforge.config import get_settings

    get_settings.cache_clear()


def _cleanup(driver: str, system) -> None:
    from appaiforge.provisioning import stop_and_remove, unpublish_app

    unpublish_app(system.slug)
    stop_and_remove(system)
    if driver == "kubernetes":
        # Service e objetos de rota não são tocados por `stop_and_remove` (ver
        # DockerProvisioningDriver.remove e KubernetesProvisioningDriver.remove) — `unpublish_app`
        # acima já cuida deles pelos dois drivers. Os PVCs (workspace e repositório) também não são
        # tocados por `remove()` — deliberado em produção (preserva o workspace ao arquivar), mas este
        # é um teste descartável: sem limpar aqui, cada rodada acumula PVCs órfãos no cluster.
        from tests.integration.conftest import remove_k8s_system

        from appaiforge.config import get_settings

        remove_k8s_system(system.slug, get_settings().k8s_namespace)


def _read_workspace_file(driver: str, system, rel_path: str) -> str:
    """Lê um arquivo do workspace REAL do sistema — só esta função conhece a diferença entre
    drivers (bind mount local do driver Docker vs. exec dentro do Pod do driver Kubernetes); o
    resto do teste fica agnóstico de driver, como o resto deste arquivo (change
    `fix-k8s-workspace-materialize-delete`)."""
    if driver == "kubernetes":
        import subprocess

        from appaiforge.edge import system_container_name

        result = subprocess.run(
            [
                "kubectl", "--context", "kind-appaiforge-dev", "-n", "appaiforge-test",
                "exec", system_container_name(system.slug), "-c", "agent", "--",
                "cat", f"/workspace/{rel_path}",
            ],
            capture_output=True, text=True, timeout=30,
        )
        assert result.returncode == 0, f"stdout={result.stdout!r} stderr={result.stderr!r}"
        return result.stdout

    from appaiforge.config import get_settings

    with open(os.path.join(get_settings().workspaces_dir, system.slug, rel_path)) as f:
        return f.read()


def _workspace_storage_exists(driver: str, system) -> bool:
    """Existência do armazenamento REAL do workspace (PVC no driver Kubernetes, diretório local
    no driver Docker) — não do caminho local `workspaces_dir`, que sob o driver Kubernetes nunca
    foi o workspace de verdade (achado da change `fix-k8s-workspace-materialize-delete`)."""
    if driver == "kubernetes":
        from kubernetes import client as k8s
        from kubernetes.client.rest import ApiException

        from appaiforge.config import get_settings
        from appaiforge.drivers.kubernetes_driver import _workspace_pvc_name

        try:
            k8s.CoreV1Api().read_namespaced_persistent_volume_claim(
                _workspace_pvc_name(system.slug), get_settings().k8s_namespace
            )
            return True
        except ApiException as exc:
            if exc.status == 404:
                return False
            raise

    from appaiforge.config import get_settings

    return os.path.isdir(os.path.join(get_settings().workspaces_dir, system.slug))


@pytest.mark.parametrize("driver", DRIVERS)
def test_paridade_materialize_e_exclusao_definitiva(driver, tmp_path, monkeypatch, clean_db):
    """Change `fix-k8s-workspace-materialize-delete`: antes desta change, sob o driver
    Kubernetes, `materialize()` escrevia num diretório local inerte — AGENTS.md nunca chegava ao
    agente — e `delete_system()` nunca removia a PVC real do workspace, deixando-a órfã no
    cluster. Mesmo roteiro, mesma asserção, que já passava no driver Docker (bind mount) e
    falhava silenciosamente no Kubernetes antes deste fix."""
    _setup_env(driver, tmp_path, monkeypatch)

    from appaiforge import auth, guidelines
    from appaiforge.models import UserType
    from appaiforge.provisioning import delete_system, provision_system
    from appaiforge.services import catalog
    from appaiforge.services.systems import create_system

    catalog.ensure_presets()
    editor = auth.create_user(f"parity-mat-{driver}@t.local", "pw", UserType.editor.value)
    system = create_system(editor, "ParidadeMat", f"parity-mat-{driver}-{os.urandom(3).hex()}")

    try:
        provision_system(system)

        # 1. guidelines chegam ao workspace REAL do sistema, nos dois drivers (materialize()
        # já espera a prontidão do container internamente sob o driver Kubernetes)
        guidelines.materialize(system)
        assert _read_workspace_file(driver, system, "AGENTS.md") == guidelines._agents_md(system)
        assert _workspace_storage_exists(driver, system)

        # 2. exclusão definitiva remove o armazenamento real do workspace, nos dois drivers
        delete_system(system, admin_user())
        assert not _workspace_storage_exists(driver, system)
    finally:
        _cleanup(driver, system)


@pytest.mark.parametrize("driver", DRIVERS)
def test_paridade_provisionar_publicar_e_reconciliar(driver, tmp_path, monkeypatch, clean_db):
    """Mesmo roteiro, mesma asserção, driver trocado só pela configuração: provisiona, publica,
    confirma reconciliação depois de remover a unidade de execução — tudo via `provisioning.py`,
    nunca via SDK específico de driver."""
    _setup_env(driver, tmp_path, monkeypatch)

    from appaiforge import auth
    from appaiforge.drivers import get_driver
    from appaiforge.models import SystemStatus, UserType
    from appaiforge.provisioning import provision_system, reconcile
    from appaiforge.services import catalog
    from appaiforge.services.systems import create_system, set_status
    from appaiforge.edge import publish_app

    catalog.ensure_presets()
    editor = auth.create_user(f"parity-{driver}@t.local", "pw", UserType.editor.value)
    system = create_system(editor, "Paridade", f"parity-{driver}-{os.urandom(3).hex()}")

    try:
        # 1. provisionar: o id devolvido não é vazio, qualquer que seja o driver
        container_id = provision_system(system)
        assert container_id

        # 2. publicar: não levanta erro nenhum nos dois drivers
        publish_app(system)

        # 3. reconciliação encontra a unidade presente sem recriar nada
        set_status(system.id, SystemStatus.active, "")
        driver_obj = get_driver()
        driver_obj.reconcile_one(system.id, system.slug)  # não levanta ComputeUnitNotFound

        # 4. unidade removida por fora -> reconcile() detecta e recria, nos dois drivers
        driver_obj.remove(system)
        reconcile()
        driver_obj.reconcile_one(system.id, system.slug)  # existe de novo, não levanta
    finally:
        _cleanup(driver, system)


def _write_workspace_file(driver: str, system, rel_path: str, content: str, mode: str = "644") -> None:
    """Escreve no workspace como o AGENTE escreveria — par de `_read_workspace_file`."""
    if driver == "kubernetes":
        import subprocess

        from appaiforge.edge import system_container_name

        script = f'mkdir -p "$(dirname /workspace/{rel_path})" && cat > /workspace/{rel_path} && chmod {mode} /workspace/{rel_path}'
        result = subprocess.run(
            ["kubectl", "--context", "kind-appaiforge-dev", "-n", "appaiforge-test", "exec", "-i",
             system_container_name(system.slug), "-c", "agent", "--", "sh", "-c", script],
            input=content, capture_output=True, text=True, timeout=30,
        )
        assert result.returncode == 0, f"stdout={result.stdout!r} stderr={result.stderr!r}"
        return
    from appaiforge.config import get_settings

    path = os.path.join(get_settings().workspaces_dir, system.slug, rel_path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(content)
    os.chmod(path, int(mode, 8))


@pytest.mark.parametrize("driver", DRIVERS)
def test_paridade_checkpoint_hook_plantado_e_restauracao(driver, tmp_path, monkeypatch, clean_db):
    """Change `isolate-workspace-repository` (requirement "Mesmo comportamento nos dois drivers de
    provisionamento"): checkpoint, hook plantado no workspace e restauração que preserva o
    histórico, com o mesmo resultado observável nos dois drivers."""
    _setup_env(driver, tmp_path, monkeypatch)
    monkeypatch.setenv("APPAIFORGE_GITDIRS_DIR", str(tmp_path / "gitdirs"))
    from appaiforge.config import get_settings

    get_settings.cache_clear()

    from appaiforge import auth, checkpoints
    from appaiforge.models import UserType
    from appaiforge.provisioning import delete_system, provision_system
    from appaiforge.services import catalog
    from appaiforge.services.systems import create_system

    catalog.ensure_presets()
    editor = auth.create_user(f"parity-git-{driver}@t.local", "pw", UserType.editor.value)
    system = create_system(editor, "ParidadeGit", f"parity-git-{driver}-{os.urandom(3).hex()}")
    marker = "/tmp/aidb-parity-hook" if driver == "kubernetes" else str(tmp_path / "aidb-parity-hook")

    try:
        provision_system(system)
        if driver == "kubernetes":
            from appaiforge.drivers.kubernetes_driver import _wait_for_agent_container_started
            from appaiforge.edge import system_container_name

            _wait_for_agent_container_started(system_container_name(system.slug), "appaiforge-test", timeout=120)

        _write_workspace_file(driver, system, "app.txt", "v1\n")
        v1 = checkpoints.record_checkpoint(system, None, "v1", editor)
        _write_workspace_file(driver, system, ".git/hooks/pre-commit", f"#!/bin/sh\ntouch {marker}\n", "755")
        _write_workspace_file(driver, system, "app.txt", "v2\n")
        v2 = checkpoints.record_checkpoint(system, None, "v2", editor)
        assert v1 is not None and v2 is not None

        restored = checkpoints.rollback(system, v1.git_sha, editor)
        assert restored is not None and restored.origin == "restore"
        assert _read_workspace_file(driver, system, "app.txt") == "v1\n"
        again = checkpoints.rollback(system, v2.git_sha, editor)
        assert again is not None
        assert _read_workspace_file(driver, system, "app.txt") == "v2\n"
        assert [c["origin"] for c in checkpoints.list_checkpoints(system)] == ["restore", "restore", "run", "run"]

        # o hook plantado não executou em nenhum dos quatro commits
        if driver == "kubernetes":
            for container in ("agent", "git"):
                import subprocess

                from appaiforge.edge import system_container_name

                result = subprocess.run(
                    ["kubectl", "--context", "kind-appaiforge-dev", "-n", "appaiforge-test", "exec",
                     system_container_name(system.slug), "-c", container, "--", "test", "-e", marker],
                    capture_output=True, text=True, timeout=30,
                )
                assert result.returncode != 0, f"hook executou no container {container}"
        else:
            assert not os.path.exists(marker)
        delete_system(system, admin_user())
    finally:
        _cleanup(driver, system)


def _porta_de_saida_liberada(system, port: int) -> bool:
    """Só no Kubernetes: a política de rede do sistema, como está no cluster, libera a porta."""
    from kubernetes import client as k8s

    from appaiforge.config import get_settings
    from appaiforge.edge import system_container_name

    policy = k8s.NetworkingV1Api().read_namespaced_network_policy(
        system_container_name(system.slug), get_settings().k8s_namespace)
    return port in [p.port for rule in policy.spec.egress for p in rule.ports or []]


@pytest.mark.parametrize("driver", DRIVERS)
def test_paridade_gateway_de_saida(driver, tmp_path, monkeypatch, clean_db):
    """Change `gateway-no-kubernetes`: com uma API externa ativa, a app alcança o gateway no endereço
    local, e revogar a tira da configuração do gateway sem recriar a unidade de execução, nos dois
    drivers. O efeito visível da última revogação é de cada um: no Docker o gateway sai; no Kubernetes ele
    fica, e a porta do destino fecha. O portal não responde neste teste, então o gateway recusa a
    chamada; o caminho completo está em `test_api_gateway.py` e
    `test_kubernetes_api_gateway.py`."""
    import time

    _setup_env(driver, tmp_path, monkeypatch)
    monkeypatch.setenv("APPAIFORGE_PORTAL_INTERNAL_URL", "http://127.0.0.1:9")
    from appaiforge.config import get_settings

    get_settings.cache_clear()

    from appaiforge import auth
    from appaiforge.drivers import get_driver
    from appaiforge.models import UserType
    from appaiforge.provisioning import provision_system, refresh_api_gateway
    from appaiforge.services import catalog
    from appaiforge.services import external_secrets as es
    from appaiforge.services.gateway_delivery import config_for
    from appaiforge.services.systems import create_system, get_system

    catalog.ensure_presets()
    admin = auth.create_user(f"parity-gw-{driver}@t.local", "pw", UserType.admin.value)
    system = create_system(admin, "ParidadeGw", f"parity-gw-{driver}-{os.urandom(3).hex()}")
    monkeypatch.setattr(es, "_refresh_systems", lambda ids: None)  # o sistema é criado uma vez, abaixo
    secret_id = es.create_secret("Eco", "https://api.exemplo.com:8443", "Authorization", "valor-ficticio",
                                 actor=admin)["id"]
    grant_id = es.grant_secret(secret_id, system.id, 30, "eco", actor=admin)["grant_id"]
    es.activate(system, grant_id, actor=admin)

    def chamar() -> str:
        script = ('code=$(curl -s -o /dev/null --noproxy "*" -w "%{http_code}" "$EXTERNAL_API_ECO/x"); echo "$code"')
        return get_driver().exec_in_app(system, ["sh", "-c", script])[1].strip()

    try:
        container_id = provision_system(system)
        driver_obj = get_driver()
        assert driver_obj.supports_api_gateway
        deadline = time.time() + 120
        while (status := chamar()) != "503":
            assert time.time() < deadline, f"o gateway não respondeu a tempo: {status!r}"
            time.sleep(1)
        driver_obj.reconcile_one(system.id, system.slug)  # nada diverge: não levanta ComputeUnitNotFound
        assert [r["alias"] for r in config_for(system.id)["routes"]] == ["eco"]
        assert driver == "docker" or _porta_de_saida_liberada(system, 8443)

        es.revoke_grant(grant_id, actor=admin)
        refresh_api_gateway(get_system(system.id))
        driver_obj.reconcile_one(system.id, system.slug)
        assert get_system(system.id).container_id == container_id
        assert driver_obj.exec_in_app(system, ["true"])[0] == 0
        assert config_for(system.id)["routes"] == []
        if driver == "docker":
            assert chamar() == "000"  # ninguém mais escuta na porta do gateway
        else:
            assert chamar() == "503" and not _porta_de_saida_liberada(system, 8443)
    finally:
        try:
            _esperar_refresh()  # o que revogar dispara em segundo plano não pode recriar nada depois da limpeza
        finally:
            _cleanup(driver, system)
