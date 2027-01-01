"""Driver de provisionamento Kubernetes (change `add-kubernetes-driver`, etapa 8 do roadmap de
confinamento; capability `container-driver-kubernetes`). Validado primeiro num cluster `kind`
local — ver `openspec/changes/add-kubernetes-driver/README.md`.

Um Pod por sistema, com o agente e os containers auxiliares (`dbgate`, `httpsproxy`, `git` e, com
API externa ativa, `apigateway`) compartilhando o network namespace do Pod por construção — sem a
dependência de ordem que o driver Docker tem hoje (`network_mode: container:<id>` exige o container
principal existir primeiro). Workspace via PVC (persiste entre recriações do Pod); arquivos de
config via ConfigMap — não PVC: um PVC do `local-path-provisioner` fica no filesystem do NÓ do
cluster, inacessível ao portal (que roda fora do cluster) para escrita direta, ao contrário do bind
mount do driver Docker (design.md, D3, achado durante esta implementação). D3 resolveu isso para
config (ConfigMap via API) mas deixou a escrita no workspace sem resolução — fechado pela change
`fix-k8s-workspace-materialize-delete`: `write_workspace_files()` escreve no workspace via exec
dentro do container do agente (mesmo mecanismo que `checkpoints._git_via_exec` já usava só para
git), e `delete_workspace_pvc()` remove a PVC na exclusão definitiva do sistema."""

import hashlib
import io
import json
import logging
import os
import re
import shlex
import tarfile
import time

from kubernetes import client as k8s
from kubernetes import config as k8s_config
from kubernetes.client.rest import ApiException

_TRAEFIK_GROUP = "traefik.io"
_TRAEFIK_VERSION = "v1alpha1"
_GATEWAY_GROUP = "gateway.networking.k8s.io"
_GATEWAY_VERSION = "v1"

# Modos de roteamento de /apps/<slug> (change gateway-api-traefik-subchart, D0). Transitório: o
# "ingressroute" sai numa change seguinte, junto da limpeza cruzada de `_route_objects_to_delete`.
ROUTING_MODES = ("ingressroute", "gateway")


class UnknownRoutingMode(ValueError):
    """`k8s_routing_mode` fora de `ROUTING_MODES`, ou modo gateway sem o Gateway configurado."""

from ..models import ExecutionMode, System
from .base import ComputeUnitNotFound, WorkspaceWriteError

log = logging.getLogger(__name__)

AGENT_UID = 1000
AGENT_GID = 1000

# Container auxiliar de git e onde o PVC do repositório é montado nele (change
# `isolate-workspace-repository`). O repositório fica num subdiretório: a raiz de um PVC pode
# trazer `lost+found`.
GIT_CONTAINER = "git"
GITDIR_MOUNT = "/gitdir"
GIT_DIR = "/gitdir/repo"
GITDIR_PVC_GB = 1

# Gateway de saída para APIs externas (change gateway-no-kubernetes, D1 e D2). As anotações do Pod
# trazem só a impressão digital da chave e o resumo da configuração, como os rótulos no driver Docker.
API_GATEWAY_CONTAINER = "apigateway"
_APIGW_KEY_ANNOTATION = "appaiforge.apigw-key"
_APIGW_CONFIG_ANNOTATION = "appaiforge.apigw-config"

# Lista de destinos do proxy de saída: um ConfigMap montado só no container dele, que a relê com o
# proxy no ar (change proxy-sem-recriar-pod). O ambiente de um container não muda sem recriar o Pod.
HTTPS_PROXY_CONTAINER = "httpsproxy"
_ALLOWLIST_MOUNT = "/etc/httpsproxy"
_ALLOWLIST_KEY = "allowed-hosts.json"
_ALLOWLIST_ANNOTATION = "appaiforge.egress-allowlist"

# Por onde o agente do Pod chega ao LLM: a credencial e o endereço vão no ambiente e na configuração
# dele, que só mudam recriando o Pod (change broker-no-chart)
_INFERENCE_ANNOTATION = "appaiforge.inference"

_auth_mode_logged = False


def _load_kube_config() -> None:
    """Autentica com a API do cluster uma vez por chamada (mesmo padrão de `_docker()` no driver
    Docker: nada de cliente cacheado em variável de módulo, pra não guardar configuração obsoleta
    entre testes). Tenta a identidade do próprio Pod primeiro (`ServiceAccount`, quando o portal
    roda dentro do cluster — change `deploy-portal-in-cluster`); cai pro kubeconfig com `context`
    explícito só se isso falhar, preservando sem nenhuma mudança o fluxo de teste manual de fora
    do cluster (host, `k8s_kubeconfig_context`) já validado na etapa anterior.

    Nunca o `current-context` implícito do kubeconfig — achado real durante a etapa anterior: o
    `current-context` deste host mudou entre dois passos manuais sem nenhuma ação deste driver, o
    que faria qualquer chamada sem contexto explícito falar com o cluster errado silenciosamente."""
    global _auth_mode_logged
    from .. import provisioning as _p

    try:
        k8s_config.load_incluster_config()
        mode = "in-cluster (ServiceAccount do Pod)"
    except k8s_config.ConfigException:
        k8s_config.load_kube_config(context=_p.get_settings().k8s_kubeconfig_context)
        mode = "kubeconfig (contexto explícito)"
    if not _auth_mode_logged:
        log.info("driver Kubernetes autenticado via %s", mode)
        _auth_mode_logged = True


def _api() -> k8s.CoreV1Api:
    _load_kube_config()
    return k8s.CoreV1Api()


class KubernetesProvisioningDriver:
    def ensure_ready(self) -> None:
        from .. import provisioning as _p

        _routing_mode(_p.get_settings())  # modo inválido impede o portal de subir (D0)
        api = _api()
        name = _p.get_settings().k8s_namespace
        try:
            api.read_namespace(name)
        except ApiException as exc:
            if exc.status == 404:
                api.create_namespace(k8s.V1Namespace(metadata=k8s.V1ObjectMeta(name=name)))
            elif exc.status == 403:
                # Sem a ClusterRole de namespaces (chart com rbac.clusterScoped=false), o
                # namespace é criado por quem instala e o portal não consegue nem lê-lo. Segue:
                # se ele não existir, a criação dos recursos do sistema falha com o motivo.
                log.info("sem permissão para ler o namespace %s; assumindo que já existe", name)
            else:
                raise

    def provision(self, system: System, *, env: dict[str, str], manifest: list[dict]) -> str:
        from .. import api_gateway_key
        from .. import provisioning as _p
        from ..agent_profiles import get_profile
        from ..services.external_secrets import has_active_apis

        settings = _p.get_settings()
        profile = get_profile(system.agent_profile)
        namespace = settings.k8s_namespace
        name = _p.system_container_name(system.slug)
        api = _api()

        # Antes de apagar o Pod: sem permissão para gravar a lista, o sistema que está no ar continua.
        allowlist = _upsert_allowlist(api, namespace, system)
        _delete_pod_if_exists(api, namespace, name)
        # Antes do Pod novo: ele nunca roda sem a política de rede dele (change
        # isolate-system-pod-network, D1).
        _apply_network_policy(system, settings)
        _ensure_workspace_pvc(api, namespace, system.slug, settings.container_disk_gb)
        _ensure_gitdir_pvc(api, namespace, system.slug)
        _upsert_config_map(api, namespace, system.slug, settings.configs_dir)

        containers = [_agent_container(system, profile, env, settings)]
        if manifest:
            containers.append(_dbgate_container(system, manifest, settings))
        containers.append(_httpsproxy_container(settings))
        containers.append(_git_container(system, settings))
        annotations = {_ALLOWLIST_ANNOTATION: allowlist, _INFERENCE_ANNOTATION: _inference_route(system, settings)}
        if has_active_apis(system.id):
            # O Pod antigo já foi apagado: girar não tira a chave de um gateway em execução. Se a
            # criação falhar daqui em diante, a reconciliação recria o Pod com outra chave.
            key = api_gateway_key.rotate(system.id)
            gateway = _apigateway_container(system, key, settings)
            containers.append(gateway)
            config = {e.name: e.value for e in gateway.env if e.name != "APPAIFORGE_API_GATEWAY_KEY"}
            annotations |= {
                _APIGW_KEY_ANNOTATION: api_gateway_key.fingerprint(key),
                _APIGW_CONFIG_ANNOTATION: _p.api_gateway_config_fingerprint(config),
            }
        # antes do Pod, que o referencia
        _upsert_secret(api, namespace, _secret_name(system.slug),
                       _externalize_secrets(containers, _secret_name(system.slug), _credential_env_name(system, profile)))

        pod = k8s.V1Pod(
            metadata=k8s.V1ObjectMeta(
                name=name,
                labels={
                    "appaiforge.system_id": system.id,
                    "appaiforge.slug": system.slug,
                    "appaiforge.managed": "true",
                },
                annotations=annotations,
            ),
            spec=k8s.V1PodSpec(
                restart_policy="Always",
                # nada no Pod de um sistema fala com a API do cluster: sem token montado, um
                # agente ou app comprometido não tem credencial para tentar
                automount_service_account_token=False,
                image_pull_secrets=_image_pull_secrets(settings),
                security_context=_pod_security_context(system.execution_mode),
                containers=containers,
                volumes=[
                    k8s.V1Volume(
                        name="workspace",
                        persistent_volume_claim=k8s.V1PersistentVolumeClaimVolumeSource(
                            claim_name=_workspace_pvc_name(system.slug)
                        ),
                    ),
                    k8s.V1Volume(
                        name="config",
                        config_map=k8s.V1ConfigMapVolumeSource(name=_config_map_name(system.slug)),
                    ),
                    # montado SÓ no container `httpsproxy`
                    k8s.V1Volume(
                        name="allowlist",
                        config_map=k8s.V1ConfigMapVolumeSource(name=_allowlist_name(system.slug)),
                    ),
                    # repositório git do sistema, montado SÓ no container `git` (change
                    # `isolate-workspace-repository`, design D2)
                    k8s.V1Volume(
                        name="gitdir",
                        persistent_volume_claim=k8s.V1PersistentVolumeClaimVolumeSource(
                            claim_name=_gitdir_pvc_name(system.slug)
                        ),
                    ),
                ],
            ),
        )
        created = api.create_namespaced_pod(namespace, pod)
        return created.metadata.uid

    def remove(self, system: System) -> None:
        from .. import provisioning as _p

        settings = _p.get_settings()
        namespace = settings.k8s_namespace
        name = _p.system_container_name(system.slug)
        api = _api()
        _delete_pod_if_exists(api, namespace, name)
        for config_map in (_config_map_name(system.slug), _allowlist_name(system.slug)):
            try:
                api.delete_namespaced_config_map(config_map, namespace)
            except ApiException as exc:
                if exc.status != 404:
                    raise
        try:
            api.delete_namespaced_secret(_secret_name(system.slug), namespace)
        except ApiException as exc:
            if exc.status != 404:
                raise
        _delete_network_policy(namespace, name)  # depois do Pod, que nunca fica sem ela
        # o PVC do workspace NÃO é removido aqui — mesma semântica do driver Docker, que
        # preserva o bind mount do workspace ao parar/remover o container (spec
        # container-lifecycle, "Arquivamento preserva workspace"). Exclusão definitiva do
        # workspace é responsabilidade de `delete_system`, agnóstica de driver.

    def reconcile_one(self, system_id: str, slug: str) -> None:
        from .. import provisioning as _p

        settings = _p.get_settings()
        namespace = settings.k8s_namespace
        name = _p.system_container_name(slug)
        api = _api()
        try:
            pod = api.read_namespaced_pod(name, namespace)
        except ApiException as exc:
            if exc.status == 404:
                raise ComputeUnitNotFound(slug) from None
            raise
        # Pod criado antes do container auxiliar `git` (change `isolate-workspace-repository`):
        # recriado pela reconciliação, como se estivesse ausente — o workspace e o histórico
        # ficam nos PVCs e sobrevivem à recriação.
        if GIT_CONTAINER not in {c.name for c in (pod.spec.containers or [])}:
            raise ComputeUnitNotFound(slug)
        # Imagens e Secrets de pull vêm da configuração do portal, mas o spec de um Pod é imutável:
        # um Pod de antes de uma troca (registro privado, imagem nova) segue com o spec velho até
        # ser recriado. Mesmo caminho do container `git` ausente: a reconciliação recria.
        drift = _spec_drift(pod, system_id, settings)
        if drift:
            log.warning("Pod %s diverge da configuração (%s); recriado pela reconciliação", name, drift)
            raise ComputeUnitNotFound(slug)
        # A política de rede é reaplicada a cada passada (change isolate-system-pod-network, D1):
        # cobre o Pod criado antes dela existir, a política apagada ou editada por fora e a
        # mudança de conexões de banco, de APIs externas ou de configuração, sem recriar o Pod.
        from ..services.systems import get_system

        system = get_system(system_id)
        if system is not None:
            _apply_network_policy(system, settings)
            # idem para a lista do proxy: cobre a troca que falhou e a mudança do broker ou do
            # endereço do provedor de LLM
            _publish_allowlist(api, pod, system, settings)
        # Os sidecars vivem no MESMO Pod que o container do agente — não há "sidecar sumiu mas o
        # Pod continua" como existe no driver Docker (containers independentes). Se o Pod existe,
        # os containers dele existem; divergência de container individual dentro do Pod (ex.: um
        # deles em CrashLoopBackOff) é responsabilidade do kubelet via `restartPolicy`, não desta
        # reconciliação.

    # gateway de saída para segredos externos (change gateway-no-kubernetes)
    supports_api_gateway = True

    def refresh_api_gateway(self, system: System) -> None:
        """Só reaplica a política de rede, também sem API ativa (D4): a porta do destino pode ter
        mudado ou precisar fechar. O gateway busca o resto no portal, e a falta dele no Pod é
        divergência, que a reconciliação resolve."""
        from .. import provisioning as _p
        from ..services.systems import get_system

        settings = _p.get_settings()
        try:
            _api().read_namespaced_pod(_p.system_container_name(system.slug), settings.k8s_namespace)
        except ApiException as exc:
            if exc.status == 404:
                return
            raise
        # relido: quem esperou a trava pode trazer um sistema de antes de a internet ser desligada
        current = get_system(system.id)
        if current is not None:
            _apply_network_policy(current, settings)

    def fetch_gateway_image(self) -> None:
        """Nada a buscar: o kubelet baixa a imagem ao criar o Pod."""

    def refresh_https_allowlist(self, system: System) -> None:
        """Atualiza a lista de destinos do proxy de saída e a política de rede, sem recriar o Pod
        (change proxy-sem-recriar-pod). Um Pod de antes disso, com a lista no ambiente, é recriado."""
        from .. import provisioning as _p
        from ..services.systems import get_system

        settings = _p.get_settings()
        name = _p.system_container_name(system.slug)
        api = _api()
        try:
            pod = api.read_namespaced_pod(name, settings.k8s_namespace)
        except ApiException as exc:
            if exc.status == 404:
                return  # a reconciliação cria o Pod já com a lista atual
            raise
        # relido: quem esperou a trava pode trazer um sistema de antes de a internet ser desligada
        current = get_system(system.id)
        if current is None:
            return
        if not _reads_allowlist_file(pod):
            _p.provision_system(current)
            return
        # a política antes: ao desligar a internet, ela já fecha as portas enquanto a lista não chega
        _apply_network_policy(current, settings)
        _publish_allowlist(api, pod, current, settings)

    def publish(self, system: System) -> None:
        """Garante o Service e a rota de `/apps/{slug}` no modo de roteamento configurado
        (change gateway-api-traefik-subchart): no modo `ingressroute`, Middlewares (forwardAuth +
        stripPrefix) + IngressRoute, equivalentes ao `apps-<slug>.yml` que o driver Docker escreve
        pro file provider do Traefik; no modo `gateway`, o Middleware de forwardAuth + um
        HTTPRoute da Gateway API. Depois apaga os objetos de rota do OUTRO modo (D6): como a
        reconciliação (`provisioning.reconcile`, que roda logo depois da subida) chama `publish`
        para todo sistema não arquivado, trocar o modo migra as rotas nos dois sentidos sem
        recriar Pods. Os objetos são
        substituídos no lugar, sem apagar antes (D5), para nenhuma republicação abrir janela sem
        rota.

        O `Service` também expõe `harness_port` (change `deploy-portal-in-cluster`) — o portal,
        rodando dentro do cluster, alcança o harness do agente pelo DNS deste mesmo `Service`
        (`name`, igual ao hostname que `_harness_url` já monta). Tipo `ClusterIP` (padrão, sem
        `type=`) não é roteável de fora do cluster — só a porta da app é publicada no
        `IngressRoute` abaixo, então a requirement "harness inacessível de fora do cluster"
        continua valendo sem nenhuma mudança adicional. Sistema só implantação não tem agente:
        o `Service` dele não publica porta de harness (change authenticate-agent-harness-api, D6).
        Para os demais a porta fica, é por ela que o portal fala com o agente, e quem a alcança
        sem o token do sistema recebe 401."""
        from .. import provisioning as _p
        from ..agent_profiles import get_profile

        settings = _p.get_settings()
        namespace = settings.k8s_namespace
        name = _p.system_container_name(system.slug)
        slug = system.slug
        ports = [k8s.V1ServicePort(name="app", port=settings.app_port, target_port=settings.app_port)]
        if getattr(system, "kind", "agent") != "deploy_only":
            harness_port = get_profile(system.agent_profile)["harness_port"]
            ports.append(k8s.V1ServicePort(name="harness", port=harness_port, target_port=harness_port))
        api = _api()

        service = k8s.V1Service(
            metadata=k8s.V1ObjectMeta(name=name),
            spec=k8s.V1ServiceSpec(
                selector={"appaiforge.slug": slug},
                ports=ports,
            ),
        )
        try:
            api.replace_namespaced_service(name, namespace, service)
        except ApiException as exc:
            if exc.status == 404:
                api.create_namespaced_service(namespace, service)
            else:
                raise

        mode = _routing_mode(settings)
        custom = _custom_api()
        if mode == "gateway":
            objects = gateway_route_objects(
                namespace, name, slug, settings.app_port,
                gateway_name=settings.k8s_gateway_name,
                gateway_namespace=settings.k8s_gateway_namespace,
                hostname=settings.k8s_route_hostname,
            )
        else:
            objects = app_route_objects(namespace, name, slug, settings.app_port)
        for plural, obj in objects:
            _upsert_custom(custom, namespace, plural, obj["metadata"]["name"], obj)
        for group, version, plural, object_name in _other_mode_objects(mode, name):
            _delete_custom(custom, namespace, group, version, plural, object_name)

    def unpublish(self, slug: str) -> None:
        from .. import provisioning as _p

        settings = _p.get_settings()
        namespace = settings.k8s_namespace
        name = _p.system_container_name(slug)
        api = _api()
        try:
            api.delete_namespaced_service(name, namespace)
        except ApiException as exc:
            if exc.status != 404:
                raise

        # objetos de rota dos dois modos (D6), qualquer que seja o modo ativo
        custom = _custom_api()
        for group, version, plural, object_name in _all_route_objects(name):
            _delete_custom(custom, namespace, group, version, plural, object_name)

    def healthcheck_url(self, system: System) -> str:
        from .. import provisioning as _p

        settings = _p.get_settings()
        name = _p.system_container_name(system.slug)
        return f"http://{name}.{settings.k8s_namespace}.svc.cluster.local:{settings.app_port}/"

    def exec_in_app(
        self, system: System, command: list[str], *, env: dict[str, str] | None = None, timeout: int = 600
    ) -> tuple[int, str, str]:
        """`exec` no container `agent` do Pod — num sistema só implantação ele roda só a app,
        com a identidade e o ambiente dela (change add-deploy-only-system, D5)."""
        from .base import app_exec_command

        return _exec(system, "agent", app_exec_command(command, env, timeout), timeout=timeout + 30)

    def write_app_files(self, system: System, directory: str, files: dict[str, bytes]) -> None:
        from .base import files_tar

        data = files_tar(files)
        code, _, err = _exec(
            system, "agent",
            ["sh", "-c", 'mkdir -p "$1" && head -c "$2" | tar -x -C "$1"', "sh", directory, str(len(data))],
            stdin=data,
        )
        if code != 0:
            raise WorkspaceWriteError(f"não foi possível gravar arquivos em {directory} no container: {err.strip()}")

    def is_healthy(self, slug: str) -> bool:
        """Lê o resultado da `readinessProbe` do container `agent` via API, em vez de sondar
        HTTP a partir do portal — a rede do Pod só é alcançável de dentro do cluster, e o portal
        roda fora dele por design (k8s_kubeconfig_context). O kubelet, que roda no nó, já faz
        exatamente essa sonda HTTP por dentro; o portal só lê o veredito."""
        from .. import provisioning as _p

        settings = _p.get_settings()
        namespace = settings.k8s_namespace
        name = _p.system_container_name(slug)
        api = _api()
        try:
            pod = api.read_namespaced_pod(name, namespace)
        except ApiException as exc:
            if exc.status == 404:
                return False
            raise
        if pod.status.phase != "Running":
            return False
        # O teste roda agora, no container, em vez de ler o veredito da readinessProbe: o
        # Kubernetes só marca "não pronto" depois de ~30s de falhas, e a checagem da implantação
        # leria o estado de antes da troca de versão.
        from types import SimpleNamespace

        try:
            code, _out, _err = _exec(SimpleNamespace(slug=slug), "agent",
                                     _health_check_command(settings.app_port), timeout=15)
        except Exception:  # noqa: BLE001 - container reiniciando, exec recusado: não está saudável
            return False
        return code == 0


# ---------------------------------------------------------------------------------------------
# Política de rede por sistema (change isolate-system-pod-network). Um Pod de sistema roda código
# gerado por LLM e um agente exposto a prompt injection: sem política, ele fala com qualquer
# endereço do cluster e da internet, em TCP e em UDP.
# ---------------------------------------------------------------------------------------------

_NAMESPACE_NAME_LABEL = "kubernetes.io/metadata.name"


def _csv(value: str) -> list[str]:
    return [item.strip() for item in (value or "").split(",") if item.strip()]


def _labels(value: str) -> dict[str, str]:
    """`chave=valor,chave=valor` -> dict; entradas sem `=` são ignoradas."""
    return dict(item.split("=", 1) for item in _csv(value) if "=" in item)


def _pod_peer(namespace: str, labels: dict[str, str]) -> dict:
    """Pods com `labels` no namespace dado; namespace vazio = em qualquer namespace."""
    selector = {"matchLabels": {_NAMESPACE_NAME_LABEL: namespace}} if namespace else {}
    return {"namespaceSelector": selector, "podSelector": {"matchLabels": labels}}


def _peers(namespace: str, labels: dict[str, str], cidrs: list[str]) -> list[dict]:
    peers = [_pod_peer(namespace, labels)] if labels else []
    return peers + [{"ipBlock": {"cidr": cidr}} for cidr in cidrs]


def _tcp(port: int) -> dict:
    return {"protocol": "TCP", "port": port}


def system_network_policy(
    namespace: str, name: str, slug: str, *, app_port: int, harness_port: int,
    egress_tcp_ports: list[int], settings, internal_peers: list[tuple[list[dict], int]] = (),
) -> dict:
    """NetworkPolicy do Pod de um sistema: nega toda entrada e toda saída, menos (D2 a D4):

    - entrada: o controlador de entrada (Traefik) só na porta da app; o portal na porta da app e
      na do harness;
    - saída: DNS (UDP e TCP 53) só para o DNS do cluster; o portal, só TCP; e TCP, nas portas que
      o sistema usa (`egress_tcp_ports`), para fora das faixas em `k8s_egress_except_cidrs`;
    - saída para cada destino interno de API externa (`internal_peers`: pares e porta), numa regra
      própria, em que essas faixas não valem: foi quem instala que declarou os Pods e as faixas
      (change gateway-no-kubernetes, D8).

    Nenhuma regra de saída libera UDP além do DNS. Um par (portal, controlador de entrada) sem
    rótulos configurados não gera regra: fica negado."""
    ingress: list[dict] = []
    controller = _peers(settings.k8s_ingress_namespace, _labels(settings.k8s_ingress_pod_labels),
                        _csv(settings.k8s_ingress_cidrs))
    if controller:
        ingress.append({"from": controller, "ports": [_tcp(app_port)]})
    portal_labels = _labels(settings.k8s_portal_pod_labels)
    portal = [_pod_peer(settings.k8s_portal_namespace, portal_labels)] if portal_labels else []
    if portal:
        ingress.append({"from": portal, "ports": [_tcp(port) for port in sorted({app_port, harness_port})]})

    egress: list[dict] = []
    dns = _peers(settings.k8s_dns_namespace, _labels(settings.k8s_dns_pod_labels),
                 _csv(settings.k8s_dns_cidrs))
    if dns:
        egress.append({"to": dns, "ports": [{"protocol": "UDP", "port": 53}, _tcp(53)]})
    if portal:
        egress.append({"to": portal, "ports": [{"protocol": "TCP"}]})
    if egress_tcp_ports:
        block: dict = {"cidr": "0.0.0.0/0"}
        blocked = _csv(settings.k8s_egress_except_cidrs)
        if blocked:
            block["except"] = blocked
        egress.append({"to": [{"ipBlock": block}], "ports": [_tcp(port) for port in sorted(set(egress_tcp_ports))]})
    egress.extend({"to": peers, "ports": [_tcp(port)]} for peers, port in internal_peers)

    return {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "NetworkPolicy",
        "metadata": {
            "name": name,
            "namespace": namespace,
            "labels": {"appaiforge.slug": slug, "appaiforge.managed": "true"},
        },
        "spec": {
            "podSelector": {"matchLabels": {"appaiforge.slug": slug}},
            "policyTypes": ["Ingress", "Egress"],
            "ingress": ingress,
            "egress": egress,
        },
    }


def _egress_tcp_ports(system: System, settings) -> list[int]:
    """Portas TCP de saída que o Pod do sistema usa (D4), fora as das APIs externas
    (`_api_egress`): as dos destinos do proxy HTTP(S) de saída (nenhuma com a internet desligada), a
    de cada banco ativo (443 no BigQuery, que é HTTPS) e a do broker de inferência quando ligado, salvo se
    ele tem regra própria (`_broker_peers`). Sem segredo: só host e porta do catálogo."""
    from .. import provisioning as _p
    from ..services.connections import active_connections
    from ..services.network_policy import final_https_allowlist

    destinations = set(final_https_allowlist(system))
    own_rule = bool(_broker_peers(system, settings))
    if own_rule:
        destinations.discard(_p._broker_destination())
    ports = {int(port) for _host, port in destinations}
    for conn in active_connections(system.id):
        port = 443 if conn.kind == "bigquery" else conn.port
        if port:
            ports.add(int(port))
    if _uses_broker(system, settings) and not own_rule:
        ports.add(_p._broker_connect_port())
    return sorted(ports)


def _broker_peers(system: System, settings) -> list[tuple[list[dict], int]]:
    """Regra de saída só para os Pods do broker, quando ele roda no cluster (change broker-no-chart):
    vale mesmo com as faixas do cluster em `k8s_egress_except_cidrs`, e não abre a porta dele para
    outros destinos."""
    from .. import provisioning as _p

    labels = _labels(settings.k8s_broker_pod_labels)
    if not labels or not _uses_broker(system, settings):
        return []
    return [([_pod_peer(settings.k8s_broker_namespace, labels)], _p._broker_connect_port())]


def _api_egress(system: System) -> tuple[list[int], list[tuple[list[dict], int]]]:
    """O que as APIs externas ativas precisam na política: portas da regra geral de saída e, para cada
    destino interno declarado com Pods ou faixas, os pares e a porta da regra própria (change
    gateway-no-kubernetes, D8). Nada com a internet desligada: o gateway recusa as chamadas."""
    from urllib.parse import urlsplit

    from ..internal_destinations import DEFAULT_PORTS, match
    from ..services.external_secrets import _active_apis

    ports: list[int] = []
    internal_peers: list[tuple[list[dict], int]] = []
    if not system.internet_enabled:
        return ports, internal_peers
    for api in _active_apis(system.id):
        dest = match(api.base_url)
        if dest is not None and (dest.pod_labels or dest.cidrs):
            rule = (_peers(dest.namespace, dest.pod_labels, list(dest.cidrs)), dest.pod_port)
            if rule not in internal_peers:
                internal_peers.append(rule)
        elif dest is not None:
            ports.append(dest.pod_port)  # a política vê a porta do Pod, não a do Service
        else:
            try:
                parts = urlsplit(api.base_url)
                port = parts.port or DEFAULT_PORTS["https"]
            except ValueError:  # destino ininteligível: o gateway recusa só essa API
                continue
            if parts.scheme == "https":  # `http` fora da lista o gateway sempre recusa
                ports.append(port)
    return ports, internal_peers


def _networking_api() -> k8s.NetworkingV1Api:
    _load_kube_config()
    return k8s.NetworkingV1Api()


def _apply_network_policy(system: System, settings) -> None:
    """Cria ou substitui no lugar a NetworkPolicy do sistema. Com `k8s_network_policy_enabled`
    desligado, apaga a que existir: o desligamento vale também para os sistemas já criados."""
    from .. import provisioning as _p
    from ..agent_profiles import get_profile

    namespace = settings.k8s_namespace
    name = _p.system_container_name(system.slug)
    if not settings.k8s_network_policy_enabled:
        _delete_network_policy(namespace, name)
        return
    api_ports, internal_peers = _api_egress(system)
    body = system_network_policy(
        namespace, name, system.slug,
        app_port=settings.app_port,
        harness_port=get_profile(system.agent_profile)["harness_port"],
        egress_tcp_ports=[*_egress_tcp_ports(system, settings), *api_ports],
        settings=settings,
        internal_peers=[*internal_peers, *_broker_peers(system, settings)],
    )
    api = _networking_api()
    try:
        api.replace_namespaced_network_policy(name, namespace, body)
    except ApiException as exc:
        if exc.status != 404:
            raise
        api.create_namespaced_network_policy(namespace, body)


def _delete_network_policy(namespace: str, name: str) -> None:
    try:
        _networking_api().delete_namespaced_network_policy(name, namespace)
    except ApiException as exc:
        if exc.status != 404:
            raise


def _routing_mode(settings) -> str:
    """Modo de roteamento configurado, validado (D0). O modo gateway exige o Gateway das rotas,
    que o chart sempre passa ao portal."""
    mode = settings.k8s_routing_mode
    if mode not in ROUTING_MODES:
        raise UnknownRoutingMode(
            f"modo de roteamento '{mode}' desconhecido: use {' ou '.join(ROUTING_MODES)}"
        )
    if mode == "gateway" and not (settings.k8s_gateway_name and settings.k8s_gateway_namespace):
        raise UnknownRoutingMode(
            "modo de roteamento 'gateway' exige APPAIFORGE_K8S_GATEWAY_NAME e "
            "APPAIFORGE_K8S_GATEWAY_NAMESPACE (o Gateway ao qual as rotas dos sistemas se ligam)"
        )
    return mode


def _auth_middleware(namespace: str, name: str, slug: str) -> dict:
    """Middleware de forwardAuth de `/apps/{slug}`, o mesmo nos dois modos de roteamento: chama
    o portal pelo endereço interno (Service) e repassa a identidade que ele emite."""
    from ..edge import EDGE_AUTH_RESPONSE_HEADERS, edge_auth_address

    return {
        "apiVersion": f"{_TRAEFIK_GROUP}/{_TRAEFIK_VERSION}",
        "kind": "Middleware",
        "metadata": {"name": f"{name}-auth", "namespace": namespace},
        "spec": {"forwardAuth": {
            "address": edge_auth_address(slug),
            "authResponseHeaders": list(EDGE_AUTH_RESPONSE_HEADERS),
        }},
    }


def _headers_middleware(namespace: str, name: str) -> dict:
    """Middleware dos cabeçalhos de segurança da app, o mesmo nos dois modos de roteamento."""
    from ..edge import APP_SECURITY_HEADERS

    return {
        "apiVersion": f"{_TRAEFIK_GROUP}/{_TRAEFIK_VERSION}",
        "kind": "Middleware",
        "metadata": {"name": f"{name}-headers", "namespace": namespace},
        "spec": {"headers": dict(APP_SECURITY_HEADERS)},
    }


def app_route_objects(namespace: str, name: str, slug: str, app_port: int) -> list[tuple[str, dict]]:
    """Modo `ingressroute`: Middlewares (forwardAuth + stripPrefix) e IngressRoute de
    `/apps/{slug}` — equivalentes ao `apps-<slug>.yml` do driver Docker (`edge.app_route_config`).
    O forwardAuth vem ANTES do strip (change add-oidc-sso, D8)."""
    from ..edge import app_route_rule

    api_version = f"{_TRAEFIK_GROUP}/{_TRAEFIK_VERSION}"
    auth_mw = _auth_middleware(namespace, name, slug)
    strip_mw = {
        "apiVersion": api_version,
        "kind": "Middleware",
        "metadata": {"name": f"{name}-strip", "namespace": namespace},
        "spec": {"stripPrefix": {"prefixes": [f"/apps/{slug}"]}},
    }
    ingressroute = {
        "apiVersion": api_version,
        "kind": "IngressRoute",
        "metadata": {"name": name, "namespace": namespace},
        "spec": {
            "entryPoints": ["web"],
            "routes": [
                {
                    "match": app_route_rule(slug),
                    "kind": "Rule",
                    "priority": 100,
                    "middlewares": [{"name": f"{name}-headers"}, {"name": f"{name}-auth"}, {"name": f"{name}-strip"}],
                    "services": [{"name": name, "port": app_port}],
                }
            ],
        },
    }
    return [("middlewares", auth_mw), ("middlewares", strip_mw),
            ("middlewares", _headers_middleware(namespace, name)), ("ingressroutes", ingressroute)]


def gateway_route_objects(
    namespace: str, name: str, slug: str, app_port: int, *,
    gateway_name: str, gateway_namespace: str, hostname: str = "",
) -> list[tuple[str, dict]]:
    """Modo `gateway` (change gateway-api-traefik-subchart, D1): o Middleware de forwardAuth e
    um HTTPRoute de `/apps/{slug}` ligado ao Gateway da instalação. Filtros nesta ordem — o
    Traefik a respeita (spike S1): o forwardAuth vê o caminho original (`X-Forwarded-Uri`, para
    voltar à app depois do login) e só então o `URLRewrite` tira o prefixo, no lugar do
    stripPrefix. Com `hostname` (o host da rota do portal), a rota leva o mesmo host, para não
    ser capturada pela rota "/" do portal pela precedência de hostname da Gateway API (D2)."""
    auth_mw = _auth_middleware(namespace, name, slug)
    spec: dict = {
        "parentRefs": [{"name": gateway_name, "namespace": gateway_namespace}],
        "rules": [
            {
                "matches": [{"path": {"type": "PathPrefix", "value": f"/apps/{slug}"}}],
                "filters": [
                    {
                        "type": "ExtensionRef",
                        "extensionRef": {"group": _TRAEFIK_GROUP, "kind": "Middleware", "name": f"{name}-headers"},
                    },
                    {
                        "type": "ExtensionRef",
                        "extensionRef": {"group": _TRAEFIK_GROUP, "kind": "Middleware", "name": f"{name}-auth"},
                    },
                    {
                        "type": "URLRewrite",
                        "urlRewrite": {"path": {"type": "ReplacePrefixMatch", "replacePrefixMatch": "/"}},
                    },
                ],
                "backendRefs": [{"name": name, "port": app_port}],
            }
        ],
    }
    if hostname:
        spec["hostnames"] = [hostname]
    httproute = {
        "apiVersion": f"{_GATEWAY_GROUP}/{_GATEWAY_VERSION}",
        "kind": "HTTPRoute",
        "metadata": {"name": name, "namespace": namespace},
        "spec": spec,
    }
    return [("middlewares", auth_mw), ("middlewares", _headers_middleware(namespace, name)),
            ("httproutes", httproute)]


def _all_route_objects(name: str) -> list[tuple[str, str, str, str]]:
    """(grupo, versão, plural, nome) de todos os objetos de rota de um sistema, nos dois modos."""
    return [
        (_TRAEFIK_GROUP, _TRAEFIK_VERSION, "ingressroutes", name),
        (_TRAEFIK_GROUP, _TRAEFIK_VERSION, "middlewares", f"{name}-strip"),
        (_TRAEFIK_GROUP, _TRAEFIK_VERSION, "middlewares", f"{name}-auth"),
        (_TRAEFIK_GROUP, _TRAEFIK_VERSION, "middlewares", f"{name}-headers"),
        (_GATEWAY_GROUP, _GATEWAY_VERSION, "httproutes", name),
    ]


def _other_mode_objects(mode: str, name: str) -> list[tuple[str, str, str, str]]:
    """Objetos de rota que só o OUTRO modo usa — apagados por `publish` (D6). O Middleware de
    forwardAuth é dos dois modos e nunca entra aqui."""
    if mode == "gateway":
        return [
            (_TRAEFIK_GROUP, _TRAEFIK_VERSION, "ingressroutes", name),
            (_TRAEFIK_GROUP, _TRAEFIK_VERSION, "middlewares", f"{name}-strip"),
        ]
    return [(_GATEWAY_GROUP, _GATEWAY_VERSION, "httproutes", name)]


def _custom_api() -> k8s.CustomObjectsApi:
    _load_kube_config()
    return k8s.CustomObjectsApi()


def _upsert_custom(custom: k8s.CustomObjectsApi, namespace: str, plural: str, name: str, body: dict) -> None:
    """Cria ou substitui no lugar um objeto de CRD (Middleware/IngressRoute do Traefik ou
    HTTPRoute da Gateway API; grupo e versão vêm do `apiVersion` do corpo). Lê o objeto atual
    para substituir com o `resourceVersion` dele, e cria se não existir — sem apagar antes (D5):
    a rota de um sistema no ar é republicada a cada boot e a cada provisionamento, e apagar e
    recriar abria, em cada uma dessas vezes, uma janela em que a rota não existia."""
    from kubernetes.client.rest import ApiException

    group, version = body["apiVersion"].split("/", 1)
    try:
        current = custom.get_namespaced_custom_object(group, version, namespace, plural, name)
    except ApiException as exc:
        if exc.status != 404:
            raise
        custom.create_namespaced_custom_object(group, version, namespace, plural, body)
        return
    replacement = {**body, "metadata": {**body["metadata"],
                                        "resourceVersion": current["metadata"]["resourceVersion"]}}
    custom.replace_namespaced_custom_object(group, version, namespace, plural, name, replacement)


def _delete_custom(custom: k8s.CustomObjectsApi, namespace: str, group: str, version: str,
                   plural: str, name: str) -> None:
    """Apaga um objeto de CRD, tratando a ausência (404) como sucesso. Num cluster sem os CRDs
    da Gateway API, o plural `httproutes` também responde 404, e a limpeza segue."""
    try:
        custom.delete_namespaced_custom_object(group, version, namespace, plural, name)
    except ApiException as exc:
        if exc.status != 404:
            raise


def _workspace_pvc_name(slug: str) -> str:
    from .. import provisioning as _p

    return f"{_p.system_container_name(slug)}-workspace"


def _gitdir_pvc_name(slug: str) -> str:
    from .. import provisioning as _p

    return f"{_p.system_container_name(slug)}-gitdir"


def delete_gitdir_pvc(slug: str, *, timeout: float = 60.0, interval: float = 1.0) -> None:
    """Remove o PVC do repositório git do sistema — só na exclusão definitiva, como o do
    workspace (change `isolate-workspace-repository`)."""
    _delete_pvc_and_wait(_gitdir_pvc_name(slug), timeout=timeout, interval=interval)


def delete_workspace_pvc(slug: str, *, timeout: float = 60.0, interval: float = 1.0) -> None:
    """Remove a PVC do workspace do sistema — chamado só por `provisioning.delete_system`
    (exclusão definitiva, agnóstica de driver; change `fix-k8s-workspace-materialize-delete`).
    `remove()` desta classe (arquivamento/parada) deliberadamente NÃO chama isto, pra preservar o
    workspace entre reprovisionamentos (docstring de `_ensure_workspace_pvc`). 404 é sucesso
    (idempotente), mesmo padrão já usado para o Service e as CRDs do Traefik em `unpublish()`."""
    _delete_pvc_and_wait(_workspace_pvc_name(slug), timeout=timeout, interval=interval)


def _delete_pvc_and_wait(name: str, *, timeout: float, interval: float) -> None:
    from .. import provisioning as _p

    namespace = _p.get_settings().k8s_namespace
    api = _api()
    try:
        api.delete_namespaced_persistent_volume_claim(name, namespace)
    except ApiException as exc:
        if exc.status != 404:
            raise
        return
    # A exclusão é assíncrona: o PVC fica com deletionTimestamp + finalizer `pvc-protection` até o
    # Pod que o montava terminar (alguns segundos, medido no kind). Espera sumir para que "exclusão
    # definitiva" tenha o mesmo significado do driver Docker (rmtree síncrono) quando retorna.
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            api.read_namespaced_persistent_volume_claim(name, namespace)
        except ApiException as exc:
            if exc.status == 404:
                return
            raise
        time.sleep(interval)
    raise TimeoutError(f"PVC {namespace}/{name} ainda existe {timeout:.0f}s depois da exclusão")


def _wait_for_agent_container_started(pod_name: str, namespace: str, *, timeout: float = 30.0, interval: float = 1.0) -> None:
    """Aguarda o container `agent` existir e ter iniciado, antes de um exec nele — condição mais
    fraca e mais rápida que `is_healthy()` (que exige a readinessProbe), porque aqui só precisamos
    de um processo pra exec'utar um shell dentro, não da app já respondendo; exigir a readiness
    probe arriscaria um deadlock, já que ela pode depender de arquivos que só chegam via este
    mesmo mecanismo (change `fix-k8s-workspace-materialize-delete`). Levanta `WorkspaceWriteError`
    no timeout em vez de bloquear indefinidamente."""
    api = _api()
    deadline = time.monotonic() + timeout
    while True:
        try:
            pod = api.read_namespaced_pod(pod_name, namespace)
        except ApiException as exc:
            if exc.status != 404:
                raise
            pod = None
        if pod is not None:
            statuses = pod.status.container_statuses or []
            agent_status = next((cs for cs in statuses if cs.name == "agent"), None)
            if agent_status is not None and agent_status.started:
                return
            if agent_status is None and pod.status.phase == "Running":
                return
        if time.monotonic() >= deadline:
            raise WorkspaceWriteError(
                f"container 'agent' do Pod {pod_name!r} não iniciou em {timeout}s para exec"
            )
        time.sleep(interval)


def write_workspace_files(system: System, files: dict[str, bytes]) -> None:
    """Escreve `files` (caminho relativo a `/workspace` -> conteúdo) no workspace REAL do
    sistema via exec na API do Kubernetes — generaliza `checkpoints._git_via_exec` (mesmo
    mecanismo, usado lá só para git) para qualquer escrita de arquivo, achado real durante
    `deploy-portal-in-cluster`: `materialize()` não tinha nenhum caminho local válido sob este
    driver (a PVC só é visível de dentro do Pod). Empacota `files` num tar em memória e extrai
    com um só exec (`tar -xf -`), criando subdiretórios (ex.: `portal_templates/`) e gravando
    todos os arquivos numa chamada em vez de uma por arquivo — mesma técnica que `kubectl cp`
    usa. `write_stdin` aceita `bytes` diretamente (frame binário do WebSocket, sem round-trip por
    texto/UTF-8), então o conteúdo do tar não precisa de base64."""
    from kubernetes.stream import stream

    from .. import provisioning as _p
    from ..edge import system_container_name

    settings = _p.get_settings()
    namespace = settings.k8s_namespace
    pod_name = system_container_name(system.slug)
    _wait_for_agent_container_started(pod_name, namespace)

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for rel_path, content in files.items():
            info = tarfile.TarInfo(name=rel_path)
            info.size = len(content)
            info.mtime = int(time.time())
            tar.addfile(info, io.BytesIO(content))

    resp = stream(
        _api().connect_get_namespaced_pod_exec,
        pod_name,
        namespace,
        container="agent",
        command=["tar", "-xf", "-", "-C", "/workspace"],
        stderr=True,
        stdin=True,
        stdout=True,
        tty=False,
        _preload_content=False,
    )
    resp.write_stdin(buffer.getvalue())
    resp.run_forever(timeout=60)
    stderr = (resp.read_stderr() or "").strip()
    returncode = resp.returncode
    if returncode not in (0, None):
        raise WorkspaceWriteError(f"tar -xf - -C /workspace: {stderr}")


def _config_map_name(slug: str) -> str:
    from .. import provisioning as _p

    return f"{_p.system_container_name(slug)}-config"


def _allowlist_name(slug: str) -> str:
    from .. import provisioning as _p

    return f"{_p.system_container_name(slug)}-egress"


def _upsert_allowlist(api: k8s.CoreV1Api, namespace: str, system: System) -> str:
    """Grava a lista de destinos do proxy de saída e devolve o resumo dela. Substitui no lugar, sem
    apagar antes: o kubelet pode estar lendo o ConfigMap."""
    from ..services.network_policy import final_https_allowlist

    content = json.dumps(sorted(set(final_https_allowlist(system))))
    name = _allowlist_name(system.slug)
    body = k8s.V1ConfigMap(
        metadata=k8s.V1ObjectMeta(name=name, labels={"appaiforge.managed": "true"}),
        data={_ALLOWLIST_KEY: content},
    )
    try:
        api.replace_namespaced_config_map(name, namespace, body)
    except ApiException as exc:
        if exc.status != 404:
            raise
        api.create_namespaced_config_map(namespace, body)
    return hashlib.sha256(content.encode()).hexdigest()[:16]


def _publish_allowlist(api: k8s.CoreV1Api, pod, system: System, settings) -> None:
    """Leva a lista atual ao proxy de um Pod em execução. Mudar a anotação faz o kubelet conferir o
    Pod, e com ele o ConfigMap, na hora; sem isso, a lista nova levaria até mais de um minuto."""
    digest = _upsert_allowlist(api, settings.k8s_namespace, system)
    if (pod.metadata.annotations or {}).get(_ALLOWLIST_ANNOTATION) != digest:
        api.patch_namespaced_pod(pod.metadata.name, settings.k8s_namespace,
                                 {"metadata": {"annotations": {_ALLOWLIST_ANNOTATION: digest}}})


_INFERENCE_DIRECT = "provedor"


def _uses_broker(system: System, settings) -> bool:
    return settings.inference_broker_enabled and getattr(system, "kind", "agent") != "deploy_only"


def _inference_route(system: System, settings) -> str:
    """Endereço do broker de inferência, ou "provedor" quando o agente fala direto com ele."""
    return settings.inference_broker_url if _uses_broker(system, settings) else _INFERENCE_DIRECT


def _reads_allowlist_file(pod) -> bool:
    proxy = next((c for c in pod.spec.containers or [] if c.name == HTTPS_PROXY_CONTAINER), None)
    return proxy is not None and any(m.mount_path == _ALLOWLIST_MOUNT for m in proxy.volume_mounts or [])


def _delete_pod_if_exists(api: k8s.CoreV1Api, namespace: str, name: str) -> None:
    try:
        api.delete_namespaced_pod(name, namespace, grace_period_seconds=0)
    except ApiException as exc:
        if exc.status != 404:
            raise


def _ensure_workspace_pvc(api: k8s.CoreV1Api, namespace: str, slug: str, disk_gb: int) -> None:
    """Cria o PVC do workspace só se ainda não existir — nunca recriado em cada provision(), pra
    não perder o conteúdo do workspace entre reprovisionamentos (equivalente ao bind mount do
    host persistir entre `docker.containers.run()` sucessivos no driver Docker)."""
    name = _workspace_pvc_name(slug)
    try:
        api.read_namespaced_persistent_volume_claim(name, namespace)
        return
    except ApiException as exc:
        if exc.status != 404:
            raise
    pvc = k8s.V1PersistentVolumeClaim(
        metadata=k8s.V1ObjectMeta(name=name),
        spec=k8s.V1PersistentVolumeClaimSpec(
            access_modes=["ReadWriteOnce"],
            resources=k8s.V1VolumeResourceRequirements(requests={"storage": f"{disk_gb}Gi"}),
        ),
    )
    api.create_namespaced_persistent_volume_claim(namespace, pvc)


def _ensure_gitdir_pvc(api: k8s.CoreV1Api, namespace: str, slug: str) -> None:
    """PVC do repositório git do sistema, criado uma vez e nunca recriado (mesma regra do PVC do
    workspace). Pequeno: guarda só o histórico do código gerado."""
    name = _gitdir_pvc_name(slug)
    try:
        api.read_namespaced_persistent_volume_claim(name, namespace)
        return
    except ApiException as exc:
        if exc.status != 404:
            raise
    pvc = k8s.V1PersistentVolumeClaim(
        metadata=k8s.V1ObjectMeta(name=name),
        spec=k8s.V1PersistentVolumeClaimSpec(
            access_modes=["ReadWriteOnce"],
            resources=k8s.V1VolumeResourceRequirements(requests={"storage": f"{GITDIR_PVC_GB}Gi"}),
        ),
    )
    api.create_namespaced_persistent_volume_claim(namespace, pvc)


def _upsert_config_map(api: k8s.CoreV1Api, namespace: str, slug: str, configs_dir: str) -> None:
    """Lê os arquivos que `provisioning.py` já escreveu em `configs_dir/<slug>` (config_writer +
    write_agent_profile, agnósticos de driver) e os publica como ConfigMap — substitui o papel do
    bind mount `ro` do driver Docker, sem exigir filesystem compartilhado com o cluster."""
    name = _config_map_name(slug)
    source_dir = os.path.join(configs_dir, slug)
    data: dict[str, str] = {}
    if os.path.isdir(source_dir):
        for filename in os.listdir(source_dir):
            path = os.path.join(source_dir, filename)
            if os.path.isfile(path):
                with open(path) as f:
                    data[filename] = f.read()
    try:
        api.delete_namespaced_config_map(name, namespace)
    except ApiException as exc:
        if exc.status != 404:
            raise
    config_map = k8s.V1ConfigMap(metadata=k8s.V1ObjectMeta(name=name), data=data)
    api.create_namespaced_config_map(namespace, config_map)


def _pod_security_context(mode: ExecutionMode) -> k8s.V1PodSecurityContext | None:
    """Equivalente ao `user=uid:gid` do driver Docker — `fsGroup` substitui o `os.chown` manual
    do workspace: o kubelet ajusta o grupo do volume montado para o Pod, sem o portal precisar
    tocar o filesystem do PVC (que, ao contrário do bind mount, não é alcançável por ele)."""
    if mode in (ExecutionMode.reduced, ExecutionMode.sandboxed):
        return k8s.V1PodSecurityContext(run_as_user=AGENT_UID, run_as_group=AGENT_GID, fs_group=AGENT_GID)
    return None  # legacy: root, igual ao driver Docker


_SENSITIVE_ENV = re.compile(r"SECRET|TOKEN|PASSWORD|_KEY$|^APPAIFORGE_DB_CONNECTIONS$")


def _secret_name(slug: str) -> str:
    from .. import provisioning as _p

    return f"{_p.system_container_name(slug)}-env"


def _credential_env_name(system: System, profile: dict) -> str:
    from ..agent_profiles import resolve_credential_env

    return resolve_credential_env(profile, system.provider) if system.provider else ""


def _externalize_secrets(containers: list[k8s.V1Container], secret_name: str, credential_env: str) -> dict[str, str]:
    """Troca, no env dos containers, o valor de cada variável sensível por uma referência ao Secret
    do sistema, e devolve o conteúdo dele. Assim a credencial do banco, a do provedor de LLM e o
    segredo de identidade não aparecem para quem só tem permissão de ler Pods."""
    data: dict[str, str] = {}
    for container in containers:
        for var in container.env or []:
            if not var.value or not (var.name == credential_env or _SENSITIVE_ENV.search(var.name)):
                continue
            key = f"{container.name}.{var.name}"
            data[key] = var.value
            var.value = None
            var.value_from = k8s.V1EnvVarSource(
                secret_key_ref=k8s.V1SecretKeySelector(name=secret_name, key=key))
    return data


def _upsert_secret(api: k8s.CoreV1Api, namespace: str, name: str, data: dict[str, str]) -> None:
    """Substitui sem ler antes: o portal não precisa de permissão para ler Secrets."""
    body = k8s.V1Secret(
        metadata=k8s.V1ObjectMeta(name=name, labels={"appaiforge.managed": "true"}),
        type="Opaque", string_data=data,
    )
    try:
        api.replace_namespaced_secret(name, namespace, body)
    except ApiException as exc:
        if exc.status != 404:
            raise
        api.create_namespaced_secret(namespace, body)


def _container_security_context(mode: ExecutionMode) -> k8s.V1SecurityContext | None:
    """Equivalente a `cap_drop`/`no-new-privileges` do driver Docker."""
    if mode in (ExecutionMode.reduced, ExecutionMode.sandboxed):
        return k8s.V1SecurityContext(
            capabilities=k8s.V1Capabilities(drop=["ALL"]),
            allow_privilege_escalation=False,
        )
    return None


def _resource_requirements(settings) -> k8s.V1ResourceRequirements:
    """Mapeia os limites padrão (cpu/memória/disco) pro Pod — `pids_limit` fica de fora: sem
    equivalente de 1ª classe por container no Kubernetes (limitação conhecida, design.md D5;
    capability container-driver-kubernetes, requirement "Limites de recursos mapeados para o
    Pod")."""
    limits = {
        "cpu": str(settings.container_cpus),
        "memory": f"{settings.container_mem_mb}Mi",
        "ephemeral-storage": f"{settings.container_disk_gb}Gi",
    }
    return k8s.V1ResourceRequirements(limits=limits)


def _agent_container(system: System, profile: dict, env: dict[str, str], settings) -> k8s.V1Container:
    probe = _health_probe(settings.app_port)
    return k8s.V1Container(
        name="agent",
        image=profile["image"],
        env=[k8s.V1EnvVar(name=k, value=v) for k, v in env.items()],
        resources=_resource_requirements(settings),
        security_context=_container_security_context(system.execution_mode),
        readiness_probe=probe,
        # Sem livenessProbe: com a app quebrada ela reiniciaria o container inteiro, agente
        # incluído, no meio de uma execução. O supervisor (processo principal do container) já
        # reinicia só a app, como no driver Docker.
        volume_mounts=[
            k8s.V1VolumeMount(name="workspace", mount_path="/workspace"),
            k8s.V1VolumeMount(name="config", mount_path=profile["config_mount_path"], read_only=True),
        ],
    )


def _git_container(system: System, settings) -> k8s.V1Container:
    """Container auxiliar onde o portal executa git (change `isolate-workspace-repository`,
    design D2): monta o workspace (árvore de trabalho) e o PVC do repositório, que o container
    `agent` NÃO monta. Fica ocioso; só executa o que o portal pede por exec. Mesma identidade e
    mesmas restrições do container do agente, para os arquivos escritos continuarem dele."""
    return k8s.V1Container(
        name=GIT_CONTAINER,
        image=settings.base_image,
        command=["sleep", "infinity"],
        working_dir="/workspace",
        security_context=_container_security_context(system.execution_mode),
        resources=k8s.V1ResourceRequirements(limits={"cpu": "500m", "memory": "256Mi"}),
        volume_mounts=[
            k8s.V1VolumeMount(name="workspace", mount_path="/workspace"),
            k8s.V1VolumeMount(name="gitdir", mount_path=GITDIR_MOUNT),
        ],
    )


def _spec_drift(pod, system_id: str, settings) -> str:
    """O que no Pod difere do que a configuração atual geraria (imagens, Secrets de pull e, com API
    externa ativa, o gateway de saída); "" quando nada difere ou o sistema não existe mais. Só
    confere: não gira a chave, não grava no banco e não lê Secrets."""
    from ..agent_profiles import get_profile
    from ..services.external_secrets import has_active_apis
    from ..services.systems import get_system

    system = get_system(system_id)
    if system is None:
        return ""
    want = sorted(r.name for r in (_image_pull_secrets(settings) or []))
    have = sorted(r.name for r in (pod.spec.image_pull_secrets or []))
    if want != have:
        return f"imagePullSecrets {have} -> {want}"
    uses_apis = has_active_apis(system_id)
    # Gateway que sobrou sem API ativa não conta (change gateway-no-kubernetes, D3): recriar o Pod
    # reiniciaria o agente para tirar um container que já recusa tudo.
    images = {c.name: c.image for c in (pod.spec.containers or [])
              if uses_apis or c.name != API_GATEWAY_CONTAINER}
    expected = {"agent": get_profile(system.agent_profile)["image"]}
    expected.update({name: settings.base_image for name in images if name != "agent"})
    for name, image in expected.items():
        if images.get(name) != image:
            return f"imagem do container {name}: {images.get(name)} -> {image}"
    if not _reads_allowlist_file(pod):
        return "proxy de saída com a lista de destinos no ambiente"
    route = (pod.metadata.annotations or {}).get(_INFERENCE_ANNOTATION, _INFERENCE_DIRECT)
    if route != _inference_route(system, settings):
        return f"acesso ao LLM: {route} -> {_inference_route(system, settings)}"
    return _apigateway_drift(pod, system_id) if uses_apis else ""


def _apigateway_drift(pod, system_id: str) -> str:
    """O que falta ao gateway de saída do Pod para atender às APIs ativas; "" se está vigente."""
    from .. import api_gateway_key
    from .. import provisioning as _p

    gateway = next((c for c in pod.spec.containers if c.name == API_GATEWAY_CONTAINER), None)
    if gateway is None:
        return "gateway de saída ausente"
    annotations = pod.metadata.annotations or {}
    if annotations.get(_APIGW_KEY_ANNOTATION) not in api_gateway_key.accepted_fingerprints(system_id):
        return "chave do gateway de saída não vigente"
    current_ca = next((e.value for e in gateway.env or [] if e.name == "GATEWAY_EXTRA_CA_PEM"), None) or ""
    config = _p.api_gateway_sidecar_config(system_id, current_ca=current_ca)
    if annotations.get(_APIGW_CONFIG_ANNOTATION) != _p.api_gateway_config_fingerprint(config):
        return "configuração do gateway de saída mudou"
    return ""


def _image_pull_secrets(settings) -> list[k8s.V1LocalObjectReference] | None:
    """Secrets de pull dos Pods de sistema (registro privado), de `k8s_image_pull_secrets`."""
    names = [n.strip() for n in (settings.k8s_image_pull_secrets or "").split(",") if n.strip()]
    return [k8s.V1LocalObjectReference(name=n) for n in names] or None


def _health_check_command(app_port: int) -> list[str]:
    """Resposta HTTP <500 na porta da app. Com a porta fechada, o curl imprime "000" e sai com
    erro: antes, um `|| echo 000` somava outro "000" ("000000"), que passava no teste e deixava
    a app morta como pronta (achado no piloto de produção)."""
    check = (
        f'code=$(curl -s -o /dev/null -w "%{{http_code}}" http://127.0.0.1:{app_port}/ 2>/dev/null); '
        '[ "${code:-0}" -ge 100 ] && [ "$code" -lt 500 ]'
    )
    return ["sh", "-c", check]


def _health_probe(app_port: int) -> k8s.V1Probe:
    """Mesmo critério que `health_monitor` usava por HTTP direto do portal (driver Docker):
    qualquer resposta <500 no `app_port` conta como vivo — o gate de identidade responde 403 sem
    token, e isso é app no ar, não app caída. Via `exec`+curl (não `httpGet`) porque o critério
    nativo do kubelet pra `httpGet` só aceita 200–399; perderíamos esse "<500" e quebraria a
    paridade observável com o driver Docker (`test_driver_parity.py`)."""
    return k8s.V1Probe(
        _exec=k8s.V1ExecAction(command=_health_check_command(app_port)),
        initial_delay_seconds=10,
        period_seconds=10,
        failure_threshold=3,
    )


def _dbgate_container(system: System, manifest: list[dict], settings) -> k8s.V1Container:
    from .. import provisioning as _p

    env = {
        "SYSTEM_ID": system.id,
        "APPAIFORGE_DB_CONNECTIONS": json.dumps(manifest),
        "APPAIFORGE_PORTAL_INTERNAL_URL": settings.portal_internal_url,
        "APPAIFORGE_DB_GATE_PROXY_SERVICE_TOKEN": settings.db_gate_proxy_service_token,
        "APPAIFORGE_DB_GATE_MODE": settings.db_gate_mode,
        **_p.dbgate_test_env(),
    }
    return k8s.V1Container(
        name="dbgate",
        image=settings.base_image,
        command=["python", "/opt/dbproxy/sidecar.py"],
        env=[k8s.V1EnvVar(name=k, value=v) for k, v in env.items()],
    )


def _httpsproxy_container(settings) -> k8s.V1Container:
    from .. import provisioning as _p

    env = {
        "LISTEN_PORT": str(_p.HTTPS_PROXY_PORT),
        "ALLOWED_HOSTS_FILE": f"{_ALLOWLIST_MOUNT}/{_ALLOWLIST_KEY}",
    }
    return k8s.V1Container(
        name=HTTPS_PROXY_CONTAINER,
        image=settings.base_image,
        command=["python", "/opt/httpproxy/sidecar.py"],
        env=[k8s.V1EnvVar(name=k, value=v) for k, v in env.items()],
        # o diretório, e não `sub_path`: com ele o kubelet não atualiza o arquivo
        volume_mounts=[k8s.V1VolumeMount(name="allowlist", mount_path=_ALLOWLIST_MOUNT, read_only=True)],
    )


def _apigateway_container(system: System, key: str, settings) -> k8s.V1Container:
    """Gateway de saída: recebe só a chave com que busca as rotas e as credenciais no portal
    (`_externalize_secrets` a leva ao Secret). Sem volumes e sem sonda de prontidão."""
    from .. import provisioning as _p

    return k8s.V1Container(
        name=API_GATEWAY_CONTAINER,
        image=settings.base_image,
        command=["python", "/opt/apigateway/sidecar.py"],
        env=[k8s.V1EnvVar(name=k, value=v) for k, v in _p.api_gateway_sidecar_env(system, key).items()],
        security_context=_container_security_context(system.execution_mode),
        resources=k8s.V1ResourceRequirements(limits={"cpu": "500m", "memory": "256Mi"}),
    )


# ---------------------------------------------------------------------------------------------
# Backend git (change `isolate-workspace-repository`, design D2): todo git do portal roda por
# exec no container auxiliar `git` do pod — nunca no container `agent` —, contra o repositório
# no PVC próprio, com o mesmo ambiente limpo e as mesmas opções do backend Docker.
# ---------------------------------------------------------------------------------------------

# Copia, como dado, só os arquivos de objeto do `.git` antigo do workspace (design D4): `find`
# sem seguir links simbólicos, só arquivos regulares em `xx/` hexadecimais e `pack/pack-*`;
# `objects/info/alternates` e o resto do `.git` antigo nunca são lidos.
_IMPORT_LEGACY_OBJECTS = r"""
old=/workspace/.git; src=/workspace/.git/objects; dst="$1/objects"
[ -d "$old" ] && [ ! -L "$old" ] && [ -d "$src" ] && [ ! -L "$src" ] || exit 0
cd "$src" || exit 0
find . -mindepth 2 -maxdepth 2 -type f | while IFS= read -r f; do
  d=${f%/*}; n=${f##*/}
  case "$d" in
    ./pack) case "$n" in pack-*.pack|pack-*.idx|pack-*.rev) ;; *) continue ;; esac ;;
    ./[0-9a-f][0-9a-f]) case "$n" in *[!0-9a-f]*) continue ;; esac ;;
    *) continue ;;
  esac
  [ -e "$dst/$f" ] && continue
  mkdir -p "$dst/$d" && cp "$f" "$dst/$f" && chmod 444 "$dst/$f"
done
exit 0
"""


def _exec(system: System, container: str, command: list[str], *, timeout: int = 60,
          stdin: bytes | None = None) -> tuple[int, str, str]:
    """Executa `command` num container do pod do sistema e devolve (código, stdout, stderr).
    Pod sem o container pedido (criado antes dele existir) vira `WorkspaceWriteError` com
    mensagem clara, em vez de cair em outro container."""
    from kubernetes.stream import stream

    from .. import provisioning as _p

    namespace = _p.get_settings().k8s_namespace
    pod_name = _p.system_container_name(system.slug)
    try:
        pod = _api().read_namespaced_pod(pod_name, namespace)
    except ApiException as exc:
        if exc.status == 404:
            raise WorkspaceWriteError(f"Pod {pod_name!r} não existe") from None
        raise
    if container not in {c.name for c in (pod.spec.containers or [])}:
        raise WorkspaceWriteError(
            f"Pod {pod_name!r} não tem o container {container!r}; aguarde a reconciliação recriá-lo"
        )
    _wait_for_container_started(pod_name, namespace, container)
    resp = stream(
        _api().connect_get_namespaced_pod_exec,
        pod_name,
        namespace,
        container=container,
        command=command,
        stderr=True,
        stdin=stdin is not None,
        stdout=True,
        tty=False,
        _preload_content=False,
    )
    if stdin is not None:
        # O cliente não sinaliza fim de entrada de forma portável: quem lê consome exatamente
        # len(stdin) bytes (ex.: `head -c`), nunca espera pelo fim do fluxo.
        resp.write_stdin(stdin)
    resp.run_forever(timeout=timeout)
    stdout = resp.read_stdout() or ""
    stderr = resp.read_stderr() or ""
    returncode = resp.returncode
    return (0 if returncode is None else returncode), stdout, stderr


def _wait_for_container_started(pod_name: str, namespace: str, container: str, *, timeout: float = 60.0) -> None:
    api = _api()
    deadline = time.monotonic() + timeout
    while True:
        pod = api.read_namespaced_pod(pod_name, namespace)
        status = next((cs for cs in (pod.status.container_statuses or []) if cs.name == container), None)
        if status is not None and status.started:
            return
        if time.monotonic() >= deadline:
            raise WorkspaceWriteError(f"container {container!r} do Pod {pod_name!r} não iniciou em {timeout}s")
        time.sleep(1)


class KubernetesGitBackend:
    """Implementação Kubernetes de `git_backend.GitBackend`."""

    def _git_command(self, args: tuple[str, ...], work_tree: bool) -> list[str]:
        from ..git_backend import SAFE_OPTIONS, git_env

        env = git_env(GIT_DIR, "/workspace" if work_tree else None)
        return ["env", "-i", *(f"{k}={v}" for k, v in env.items()), "git", *SAFE_OPTIONS, *args]

    def run(self, system: System, *args: str, work_tree: bool = True) -> str:
        from ..git_backend import GitError

        try:
            code, stdout, stderr = _exec(system, GIT_CONTAINER, self._git_command(args, work_tree))
        except WorkspaceWriteError as exc:
            raise GitError(str(exc)) from None
        if code != 0:
            raise GitError(f"git {' '.join(args[:2])}: {stderr.strip()}", code)
        return stdout.strip()

    def _sh(self, system: System, script: str, *argv: str) -> int:
        from ..git_backend import GitError

        try:
            code, _, stderr = _exec(system, GIT_CONTAINER, ["sh", "-c", script, "sh", *argv])
        except WorkspaceWriteError as exc:
            raise GitError(str(exc)) from None
        if code not in (0, 1):
            raise GitError(f"{script.strip().splitlines()[0]}: {stderr.strip()}")
        return code

    def is_initialized(self, system: System) -> bool:
        return self._sh(system, 'test -f "$1/HEAD"', GIT_DIR) == 0

    def create(self, system: System) -> None:
        self._sh(system, 'mkdir -p "$1" && chmod 700 "$1"', GIT_DIR)

    def import_legacy_objects(self, system: System) -> None:
        self._sh(system, _IMPORT_LEGACY_OBJECTS, GIT_DIR)

    def prepare_work_tree(self, system: System) -> None:
        """Nada a fazer: neste driver o git sempre rodou com o uid do agente (exec no pod), então
        o workspace não tem arquivos do root deixados pelo portal."""

    def export_bundle(self, system: System, revs: list[str]) -> bytes:
        """O canal de exec não é seguro para binário: o pacote volta em base64."""
        import base64
        import shlex

        from ..git_backend import GitError

        git = " ".join(shlex.quote(a) for a in self._git_command(("bundle", "create", "-", *revs), False))
        script = f"set -o pipefail 2>/dev/null; {git} | base64 -w0"
        try:
            code, stdout, stderr = _exec(system, GIT_CONTAINER, ["bash", "-c", script], timeout=120)
        except WorkspaceWriteError as exc:
            raise GitError(str(exc)) from None
        if code != 0:
            raise GitError(f"git bundle create: {stderr.strip()}")
        return base64.b64decode(stdout.strip())

    def import_bundle(self, system: System, data: bytes, refspec: str) -> None:
        import base64
        import shlex

        from ..git_backend import BUNDLE_FETCH_OPTIONS, GitError

        bundle = f"{GITDIR_MOUNT}/incoming-{os.getpid()}-{time.monotonic_ns()}.bundle"
        args = ("fetch", "-q", bundle, refspec)
        git = " ".join(shlex.quote(a) for a in self._git_command(args, False))
        # opções de fetch de pacote entram logo depois de "git" e das opções seguras
        git = git.replace(" git ", " git " + " ".join(shlex.quote(o) for o in BUNDLE_FETCH_OPTIONS) + " ", 1)
        encoded = base64.b64encode(data)
        script = (f"head -c {len(encoded)} | base64 -d > {bundle} && {git}; "
                  f"rc=$?; rm -f {bundle}; exit $rc")
        try:
            code, _, stderr = _exec(system, GIT_CONTAINER, ["sh", "-c", script], timeout=120,
                                    stdin=encoded)
        except WorkspaceWriteError as exc:
            raise GitError(str(exc)) from None
        if code != 0:
            raise GitError(f"git fetch (pacote): {stderr.strip()}")

    def add_exclude(self, system: System, pattern: str) -> None:
        self._sh(system, 'mkdir -p "$1/info" && (grep -qxF "$2" "$1/info/exclude" 2>/dev/null || echo "$2" >> "$1/info/exclude")',
                 GIT_DIR, pattern)

    def remove(self, system: System) -> None:
        delete_gitdir_pvc(system.slug)


def list_workspace_files(system: System, roots: list[str], ignored: set[str]) -> list[str]:
    """Arquivos sob `roots` (relativos a /workspace), lidos por exec no container `git` do Pod:
    sob este driver o workspace só existe no PVC, e a aba Editor do portal não tem caminho local
    (achado no piloto de produção). Pula os diretórios em `ignored` sem descer neles."""
    prune = " -o ".join(f"-name {shlex.quote(name)}" for name in sorted(ignored))
    script = (f"cd /workspace && find {' '.join(shlex.quote(r) for r in roots)} "
              f"\\( {prune} \\) -prune -o -type f -print 2>/dev/null; true")
    code, out, err = _exec(system, GIT_CONTAINER, ["sh", "-c", script], timeout=30)
    if code != 0:
        raise WorkspaceWriteError(f"não foi possível listar o workspace: {err.strip()}")
    return [line for line in out.splitlines() if line]


def read_workspace_file(system: System, path: str, base: str, max_bytes: int) -> bytes:
    """Até `max_bytes` de `path` (absoluto no Pod), recusando o que, resolvidos os links, cair
    fora de `base`. Volta em base64 para o conteúdo binário passar intacto pelo exec."""
    # Abre primeiro e confere depois, pelo descritor: entre resolver o caminho e ler, quem escreve
    # no workspace podia trocar um componente por um link para fora (pentest A-32).
    script = ('[ -f "$1" ] || exit 4; exec 3<"$1" || exit 4; p=$(readlink "/proc/$$/fd/3") || exit 4; '
              'case "$p" in "$2"/*) ;; *) exit 3;; esac; head -c "$3" <&3 | base64 -w0')
    code, out, err = _exec(system, GIT_CONTAINER, ["sh", "-c", script, "sh", path, base, str(max_bytes)],
                           timeout=30)
    if code == 3:
        raise ValueError(f"caminho fora do projeto: {path!r}")
    if code != 0:
        raise OSError(f"não foi possível ler {path}: {err.strip()}")
    import base64

    return base64.b64decode(out.strip() or b"")
