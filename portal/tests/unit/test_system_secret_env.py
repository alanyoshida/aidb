"""Credenciais no env dos sistemas: Secret no Kubernetes, e só o necessário na app gerada."""

import os

from kubernetes import client as k8s
from kubernetes.client.rest import ApiException

from afsupervisor.supervisor import Supervisor
from appaiforge import provisioning
from appaiforge.drivers import kubernetes_driver as kd


def _container(name, env):
    return k8s.V1Container(name=name, env=[k8s.V1EnvVar(name=k, value=v) for k, v in env.items()])


def test_credenciais_do_pod_viram_referencia_a_secret():
    agent = _container("agent", {"APP_IDENTITY_SECRET": "s1", "MEU_PROVEDOR": "s2", "APP_PORT": "8080", "HTTP_PROXY": ""})
    dbgate = _container("dbgate", {"APPAIFORGE_DB_CONNECTIONS": "[s3]", "SYSTEM_ID": "x",
                                   "APPAIFORGE_DB_GATE_PROXY_SERVICE_TOKEN": "s4"})
    data = kd._externalize_secrets([agent, dbgate, k8s.V1Container(name="git")], "sys-env", "MEU_PROVEDOR")
    assert data == {"agent.APP_IDENTITY_SECRET": "s1", "agent.MEU_PROVEDOR": "s2",
                    "dbgate.APPAIFORGE_DB_CONNECTIONS": "[s3]",
                    "dbgate.APPAIFORGE_DB_GATE_PROXY_SERVICE_TOKEN": "s4"}
    spec = str(k8s.ApiClient().sanitize_for_serialization([agent, dbgate]))
    assert not any(secret in spec for secret in ("s1", "s2", "[s3]", "s4"))
    assert "8080" in spec and "'key': 'agent.MEU_PROVEDOR'" in spec


def test_secret_e_substituido_sem_leitura_e_criado_quando_falta():
    calls = []

    class Api:
        def replace_namespaced_secret(self, name, namespace, body):
            calls.append("replace")
            raise ApiException(status=404)

        def create_namespaced_secret(self, namespace, body):
            calls.append(("create", body.metadata.name, body.string_data))

    kd._upsert_secret(Api(), "ns", "sys-env", {"a": "b"})
    assert calls == ["replace", ("create", "sys-env", {"a": "b"})]


def test_portas_negadas_a_app_sao_as_do_agente_e_do_mcp():
    manifest = [{"agent_port": 15400, "app_port": 15401, "mcp_port": 15450}, {"app_port": 15403, "mcp_port": 15451}]
    assert provisioning._app_denied_ports(manifest) == "15400,15450,15451"
    assert provisioning._app_denied_ports([]) == ""


def _supervisor(monkeypatch, tmp_path, profile, mode="sandboxed"):
    supervisor = Supervisor.__new__(Supervisor)
    supervisor.agent_profile, supervisor.execution_mode, supervisor.app_dir = profile, mode, str(tmp_path)
    monkeypatch.setattr(os, "environ", {
        "APP_IDENTITY_SECRET": "i", "ANTHROPIC_API_KEY": "k", "DATABASE_URL_ERP": "d", "PATH": "/bin",
        "AIDB_HARNESS_TOKEN_SHA256": "h", "AIDB_EXECUTION_MODE": mode, "AIDB_APP_DENIED_PORTS": "15400,15450"})
    return supervisor


def test_app_nao_herda_a_credencial_do_provedor_nem_as_variaveis_internas(monkeypatch, tmp_path):
    supervisor = _supervisor(monkeypatch, tmp_path, {"credential_env": "ANTHROPIC_API_KEY"})
    assert supervisor._app_env() == {"APP_IDENTITY_SECRET": "i", "DATABASE_URL_ERP": "d", "PATH": "/bin"}


def test_app_sobe_sem_alcancar_as_portas_do_agente(monkeypatch, tmp_path):
    supervisor = _supervisor(monkeypatch, tmp_path, {"harness_port": 4096, "harness_backend_port": 4097})
    assert supervisor.app_command()[4] == "4096,4097,15400,15450"
    so_implantacao = _supervisor(monkeypatch, tmp_path, None)
    assert so_implantacao.app_command()[4] == "15400,15450"
    assert "afsupervisor.appconfine" not in _supervisor(monkeypatch, tmp_path, None, "reduced").app_command()
