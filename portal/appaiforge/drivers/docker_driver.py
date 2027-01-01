"""Driver de provisionamento Docker — extraído de `provisioning.py` sem alterar nenhum
comportamento (change `add-kubernetes-driver`, task 1.2). Toda a lógica que fala direto com o SDK
do Docker vive aqui; `provisioning.py` mantém só a orquestração agnóstica de driver (env, config,
manifesto de conexões, nomes de sidecar) e delega a criação/remoção/reconciliação da unidade de
execução a esta classe via `get_driver()`.

Chamadas de volta a `provisioning.py` passam pelo módulo (`_p.<nome>`), não por import direto —
assim o monkeypatch de testes em `appaiforge.provisioning._docker` (e de outras funções que a
suíte já substitui há tempos) continua funcionando sem mudança nenhuma de teste."""

import json
import logging
import os
import time

import docker

from ..installation import INSTALLATION_LABEL, installation_id, owner_description
from ..models import ExecutionMode, System
from .base import (
    INFERENCE_DIRECT, ComputeUnitNotFound, ComputeUnitOwnedElsewhere, app_exec_command, files_tar, inference_route,
)

log = logging.getLogger(__name__)

_INFERENCE_LABEL = "appaiforge.inference"

# uid/gid do usuário não-root da imagem base (ADR 0018) — deve casar com o
# `useradd --uid 1000 --gid agent` de base-image/Dockerfile. Só se aplica a
# sistemas em ExecutionMode.reduced; o modo legacy sobe como root explícito.
AGENT_UID = 1000
AGENT_GID = 1000


def _docker() -> docker.DockerClient:
    from .. import provisioning as _p

    return _p._docker()


class DockerProvisioningDriver:
    """Comportamento idêntico ao que `provisioning.py` tinha antes desta extração."""

    def ensure_ready(self) -> None:
        from .. import provisioning as _p

        client = _docker()
        name = _p.get_settings().docker_network
        try:
            client.networks.get(name)
        except docker.errors.NotFound:
            client.networks.create(name, driver="bridge")

    def provision(self, system: System, *, env: dict[str, str], manifest: list[dict]) -> str:
        from .. import provisioning as _p
        from ..agent_profiles import get_profile

        settings = _p.get_settings()
        profile = get_profile(system.agent_profile)
        client = _docker()
        container_name = _p.system_container_name(system.slug)
        # nunca remover nem reaproveitar container de outro dono (add-production-portal-install, D2)
        for name in (
            container_name, _p.dbgate_sidecar_name(system.slug), _p.httpsproxy_sidecar_name(system.slug),
            _p.apigateway_sidecar_name(system.slug),
        ):
            _ensure_ours(client, name, system.id)
        # os sidecars dependem do netns do sistema (`network_mode: container:<id>`,
        # D1) — remover primeiro evita um sidecar órfão apontando pra um
        # container que já não existe mais (achado ao recriar via reconciliação)
        _remove_container_if_exists(client, _p.dbgate_sidecar_name(system.slug))
        _remove_container_if_exists(client, _p.httpsproxy_sidecar_name(system.slug))
        _remove_container_if_exists(client, _p.apigateway_sidecar_name(system.slug))
        # container antigo com mesma identidade é substituído
        _remove_container_if_exists(client, container_name)

        host_dir = os.path.join(settings.host_workspaces_dir, system.slug)
        portal_dir = os.path.join(settings.workspaces_dir, system.slug)
        os.makedirs(portal_dir, exist_ok=True)
        if system.execution_mode in (ExecutionMode.reduced, ExecutionMode.sandboxed):
            # dono do usuário do agente (ADR 0018): sem isto, o workspace criado
            # pelo portal (root) não seria gravável pelo container não-root, que
            # tanto reduced quanto sandboxed usam. Sistemas legacy não passam por
            # aqui — workspace existente intacto.
            os.chown(portal_dir, AGENT_UID, AGENT_GID)

        host_config_slug = os.path.join(settings.host_config_dir, system.slug)

        limits = {
            "nano_cpus": int(settings.container_cpus * 1e9),
            "mem_limit": f"{settings.container_mem_mb}m",
            "pids_limit": settings.container_pids_limit,
        }
        storage_opt = {"size": f"{settings.container_disk_gb}g"}

        kwargs = {
            # Imagem do agente vem do perfil (etapa 7 do roadmap já previa "uma
            # imagem por agente"); settings.base_image continua sendo a imagem
            # dos sidecars da própria plataforma (dbgate/httpsproxy), que não
            # são o agente e não variam por perfil.
            "image": profile["image"],
            "name": container_name,
            "hostname": container_name,
            "network": settings.docker_network,
            "environment": env,
            "volumes": {
                host_dir: {"bind": "/workspace", "mode": "rw"},
                host_config_slug: {"bind": profile["config_mount_path"], "mode": "ro"},
            },
            "labels": {
                "appaiforge.system_id": system.id,
                "appaiforge.slug": system.slug,
                "appaiforge.managed": "true",
                INSTALLATION_LABEL: installation_id(),
                _INFERENCE_LABEL: inference_route(system, settings),
            },
            "restart_policy": {"Name": "unless-stopped"},
            **limits,
            **_execution_identity(system.execution_mode),
        }
        try:
            container = client.containers.run(detach=True, **kwargs, storage_opt=storage_opt)
        except docker.errors.APIError as exc:
            if "storage-opt" in str(exc) or "size" in str(exc):
                # driver de arquivos do host não suporta quota de disco — segue sem ela
                log.warning("limite de disco não suportado pelo storage driver; container sem quota: %s", exc)
                container = client.containers.run(detach=True, **kwargs)
                _p.set_status_message(system.id, "ativo sem quota de disco (driver do host não suporta storage-opt)")
            else:
                raise

        self._provision_dbgate_sidecar(system, container.id, manifest)
        self._provision_httpsproxy_sidecar(system, container.id)
        self._provision_apigateway_sidecar(system, container.id)
        return container.id

    def remove(self, system: System) -> None:
        from .. import provisioning as _p

        client = _docker()
        for name in (
            _p.dbgate_sidecar_name(system.slug),
            _p.httpsproxy_sidecar_name(system.slug),
            _p.apigateway_sidecar_name(system.slug),
            _p.system_container_name(system.slug),
        ):
            try:
                _ensure_ours(client, name, system.id)
                client.containers.get(name).remove(force=True)
            except docker.errors.NotFound:
                pass
            except ComputeUnitOwnedElsewhere as exc:
                log.warning("remoção de %s: %s; container mantido", system.slug, exc)

    def reconcile_one(self, system_id: str, slug: str) -> None:
        from .. import provisioning as _p
        from ..services.systems import get_system

        client = _docker()
        name = _p.system_container_name(slug)
        try:
            system_container = client.containers.get(name)
        except docker.errors.NotFound:
            raise ComputeUnitNotFound(slug) from None
        owner = owner_description(system_container.labels, system_id, installation_id())
        if owner is not None:
            raise ComputeUnitOwnedElsewhere(name, owner)
        system = get_system(system_id)
        route = system_container.labels.get(_INFERENCE_LABEL, INFERENCE_DIRECT)
        if system is not None and route != inference_route(system, _p.get_settings()):
            log.warning("reconciliação: acesso ao LLM de %s mudou; recriando o container", slug)
            raise ComputeUnitNotFound(slug)
        # presente mas parado (`docker stop`, morto pelo daemon): com `unless-stopped` o Docker
        # não religa sozinho — religa o mesmo container, sem recriar (change
        # reconcile-restart-stopped-container, D1). O estado do sistema fica com o monitor de saúde.
        system_restarted = system_container.status in _STOPPED_STATES
        if system_restarted:
            log.warning("reconciliação: container de %s parado (%s); religando", slug, system_container.status)
            system_container.start()
        self._reconcile_dbgate_sidecar(system_id, slug, system_container.id, system_restarted)
        self._reconcile_httpsproxy_sidecar(system_id, slug, system_container.id, system_restarted)
        self._reconcile_apigateway_sidecar(system_id, slug, system_container.id, system_restarted)

    def refresh_https_allowlist(self, system: System) -> None:
        self._provision_httpsproxy_sidecar(system, system.container_id)

    # gateway de saída para segredos externos (change gateway-de-segredos-externos, D2/D6)
    supports_api_gateway = True

    def refresh_api_gateway(self, system: System) -> None:
        from .. import provisioning as _p
        from ..services.external_secrets import has_active_apis

        system_container_id = system.container_id
        if has_active_apis(system.id):
            client = _docker()
            # o id gravado pode ser de um container já trocado: o sidecar criado nele nunca iniciaria
            system_container_id = _own_container(client, _p.system_container_name(system.slug), system.id).id
            name = _p.apigateway_sidecar_name(system.slug)
            try:
                sidecar = _own_container(client, name, system.id)
            except docker.errors.NotFound:
                pass
            else:
                if _apigateway_is_current(sidecar, system.id, system_container_id):
                    return
                # Alguém pediu uma mudança (revogar, por exemplo), e o do modelo antigo não consulta o
                # portal: seguiria atendendo com o que tem no ambiente, inclusive durante o download da
                # imagem. Sem ele as chamadas param; se a imagem faltar, a reconciliação cria o novo
                # quando ela aparecer.
                if _APIGW_KEY_LABEL not in sidecar.labels:
                    if _remove_container_if_exists(client, name):
                        log.warning("gateway de saída antigo de %s removido: não recebe a mudança pedida", system.slug)
                    else:
                        log.error("gateway de saída antigo de %s não pôde ser removido e segue sem a mudança pedida",
                                  system.slug)
            if not _gateway_image_ready(client, system.slug, pull=True):
                return
        self._provision_apigateway_sidecar(system, system_container_id)

    def fetch_gateway_image(self) -> None:
        try:
            _find_gateway_image(_docker(), pull=True)
        except Exception as exc:  # noqa: BLE001 - sem a imagem, a passada segue com os gateways que existem
            log.warning("imagem do gateway de saída indisponível: %s", exc)

    def publish(self, system: System) -> None:
        from .. import edge

        edge.publish_app_docker(system)

    def unpublish(self, slug: str) -> None:
        from .. import edge

        edge.unpublish_app_docker(slug)

    def healthcheck_url(self, system: System) -> str:
        from .. import provisioning as _p

        return f"http://{_p.system_container_name(system.slug)}:{_p.get_settings().app_port}/"

    def is_healthy(self, slug: str) -> bool:
        """Qualquer resposta HTTP (<500) significa app viva — o gate de identidade responde 403
        sem token, e isso é app no ar, não app caída (mesmo critério de antes desta extração)."""
        import httpx

        from .. import provisioning as _p

        url = f"http://{_p.system_container_name(slug)}:{_p.get_settings().app_port}/"
        try:
            resp = httpx.get(url, timeout=5)
            return resp.status_code < 500
        except httpx.HTTPError:
            return False

    def exec_in_app(
        self, system: System, command: list[str], *, env: dict[str, str] | None = None, timeout: int = 600
    ) -> tuple[int, str, str]:
        """`exec_run` no container do sistema com o usuário do próprio container (o da app) —
        herda o ambiente dele, inclusive o proxy de saída (change add-deploy-only-system, D5)."""
        from .. import provisioning as _p

        container = _own_container(_docker(), _p.system_container_name(system.slug), system.id)
        user = container.attrs.get("Config", {}).get("User") or "root"
        result = container.exec_run(app_exec_command(command, env, timeout), user=user, demux=True)
        out, err = result.output if result.output else (None, None)
        return result.exit_code, (out or b"").decode(errors="replace"), (err or b"").decode(errors="replace")

    def write_app_files(self, system: System, directory: str, files: dict[str, bytes]) -> None:
        from .. import provisioning as _p

        container = _own_container(_docker(), _p.system_container_name(system.slug), system.id)
        code, _, err = self.exec_in_app(system, ["mkdir", "-p", directory], timeout=30)
        if code != 0:
            raise RuntimeError(f"não foi possível criar {directory} no container: {err.strip()}")
        if not container.put_archive(directory, files_tar(files, AGENT_UID, AGENT_GID)):
            raise RuntimeError(f"não foi possível gravar arquivos em {directory} no container")

    # -- sidecars (D1 do design agent-network-perimeter / db-proxy-gate-data-plane) --

    def _provision_dbgate_sidecar(self, system: System, system_container_id: str, manifest: list[dict]) -> None:
        """Sidecar de gate de banco: container próprio, `network_mode: container:<id>` do
        sistema — enxerga o mesmo loopback, mas tem ciclo de vida independente e é o único a
        guardar as credenciais reais das conexões e serve o MCP de banco do agente. Sem conexão de banco
        ativa, não sobe nenhum."""
        from .. import provisioning as _p

        client = _docker()
        name = _p.dbgate_sidecar_name(system.slug)
        _ensure_ours(client, name, system.id)
        _remove_container_if_exists(client, name)
        if not manifest:
            return

        settings = _p.get_settings()
        env = {
            "SYSTEM_ID": system.id,
            "APPAIFORGE_DB_CONNECTIONS": json.dumps(manifest),
            "APPAIFORGE_PORTAL_INTERNAL_URL": settings.portal_internal_url,
            "APPAIFORGE_DB_GATE_PROXY_SERVICE_TOKEN": settings.db_gate_proxy_service_token,
            "APPAIFORGE_DB_GATE_MODE": settings.db_gate_mode,
            **_p.dbgate_test_env(),
        }
        client.containers.run(
            detach=True,
            image=settings.base_image,
            name=name,
            command=["python", "/opt/dbproxy/sidecar.py"],
            network_mode=f"container:{system_container_id}",
            environment=env,
            labels={
                "appaiforge.system_id": system.id,
                "appaiforge.slug": system.slug,
                "appaiforge.managed": "true",
                INSTALLATION_LABEL: installation_id(),
                "appaiforge.role": "dbgate-sidecar",
            },
            restart_policy={"Name": "unless-stopped"},
        )

    def _provision_httpsproxy_sidecar(self, system: System, system_container_id: str) -> None:
        """Proxy HTTP(S) de saída: container próprio, `network_mode: container:<id>` do sistema
        — mesmo padrão do sidecar de gate de banco. Ao contrário dele, sobe sempre."""
        from .. import provisioning as _p
        from ..services.network_policy import final_https_allowlist

        client = _docker()
        name = _p.httpsproxy_sidecar_name(system.slug)
        _ensure_ours(client, name, system.id)
        _remove_container_if_exists(client, name)

        settings = _p.get_settings()
        allow = final_https_allowlist(system)
        env = {
            "LISTEN_PORT": str(_p.HTTPS_PROXY_PORT),
            "ALLOWED_HOSTS": json.dumps(allow),
        }
        client.containers.run(
            detach=True,
            image=settings.base_image,
            name=name,
            command=["python", "/opt/httpproxy/sidecar.py"],
            network_mode=f"container:{system_container_id}",
            environment=env,
            labels={
                "appaiforge.system_id": system.id,
                "appaiforge.slug": system.slug,
                "appaiforge.managed": "true",
                INSTALLATION_LABEL: installation_id(),
                "appaiforge.role": "httpsproxy-sidecar",
            },
            restart_policy={"Name": "unless-stopped"},
        )

    def _provision_apigateway_sidecar(self, system: System, system_container_id: str) -> None:
        """Gateway de saída: container próprio, `network_mode: container:<id>` do sistema (mesmo padrão
        dos outros sidecars). O ambiente dele traz só a chave com que busca as credenciais no portal;
        os rótulos, a impressão digital dela e o resumo do restante do ambiente e da imagem. Sem API
        externa ativa, só remove o que houver."""
        from .. import api_gateway_key
        from .. import provisioning as _p
        from ..services.external_secrets import has_active_apis

        client = _docker()
        name = _p.apigateway_sidecar_name(system.slug)
        _ensure_ours(client, name, system.id)
        if not has_active_apis(system.id):
            if not _remove_container_if_exists(client, name):
                log.error("gateway de saída de %s, sem API ativa, não pôde ser removido; a reconciliação tenta de novo",
                          system.slug)
            return
        # Girar invalida na hora a chave do sidecar em execução. Vem antes da remoção para que, se
        # falhar, ele continue atendendo; quem troca um em execução confere antes a imagem
        # (`_gateway_image_ready`), salvo o do modelo antigo, que `refresh_api_gateway` já removeu.
        # Se a criação falhar depois do giro, o que sobrar (nada, ou um container com rótulo não
        # vigente ou parado) é consertado pela reconciliação seguinte.
        key = api_gateway_key.rotate(system.id)
        env = _p.api_gateway_sidecar_env(system, key)
        config = {k: v for k, v in env.items() if k != "APPAIFORGE_API_GATEWAY_KEY"}
        _remove_container_if_exists(client, name)
        client.containers.run(
            detach=True,
            image=_p.get_settings().base_image,
            name=name,
            command=["python", "/opt/apigateway/sidecar.py"],
            network_mode=f"container:{system_container_id}",
            environment=env,
            labels={
                "appaiforge.system_id": system.id,
                "appaiforge.slug": system.slug,
                "appaiforge.managed": "true",
                INSTALLATION_LABEL: installation_id(),
                "appaiforge.role": "apigateway-sidecar",
                _APIGW_KEY_LABEL: api_gateway_key.fingerprint(key),
                _APIGW_CONFIG_LABEL: _p.api_gateway_config_fingerprint(config),
            },
            restart_policy={"Name": "unless-stopped"},
        )

    def _reconcile_apigateway_sidecar(
        self, system_id: str, slug: str, system_container_id: str, system_restarted: bool = False
    ) -> None:
        """Mesmo racional do `_reconcile_dbgate_sidecar`: só existe com API externa ativa. O não
        vigente (`_apigateway_is_current`) também é recriado. Sem API ativa, o que
        sobrou (a remoção ao revogar falhou, por exemplo) é removido."""
        from .. import provisioning as _p
        from ..services.external_secrets import has_active_apis

        active = has_active_apis(system_id)
        client = _docker()
        try:
            sidecar = client.containers.get(_p.apigateway_sidecar_name(slug))
        except docker.errors.NotFound:
            if not active:
                return
            sidecar, reason = None, "ausente"
        else:
            if owner_description(sidecar.labels, system_id, installation_id()) is not None:
                return
            if not active:
                _remove_leftover_apigateway(sidecar, slug)
                return
            if _apigateway_is_current(sidecar, system_id, system_container_id):
                _revive_sidecar(sidecar, system_id, slug, system_restarted)
                return
            reason = "não vigente"
        if not _gateway_image_ready(client, slug, pull=False):
            if sidecar is not None and _shares_network(sidecar, system_container_id):
                _revive_sidecar(sidecar, system_id, slug, system_restarted)
            return
        log.warning("reconciliação: sidecar do gateway de saída %s para %s; recriando", reason, slug)
        from ..services.systems import get_system

        system = get_system(system_id)
        if system is not None:
            self._provision_apigateway_sidecar(system, system_container_id)

    def _reconcile_dbgate_sidecar(
        self, system_id: str, slug: str, system_container_id: str, system_restarted: bool = False
    ) -> None:
        """Sistema presente, mas o sidecar sumiu sozinho (removido manualmente, OOM-killed sem
        restart etc.) — recria só ele, sem derrubar sessões do agente nem o container do sistema.
        Sidecar presente: religado se parado, ou reiniciado se o sistema acabou de ser religado
        (`_revive_sidecar`)."""
        from .. import provisioning as _p

        manifest = _p.db_connections_manifest(system_id)
        if not manifest:
            return
        client = _docker()
        try:
            sidecar = client.containers.get(_p.dbgate_sidecar_name(slug))
        except docker.errors.NotFound:
            pass
        else:
            _revive_sidecar(sidecar, system_id, slug, system_restarted)
            return
        log.warning("reconciliação: sidecar de gate de banco ausente para %s; recriando", slug)
        from ..services.systems import get_system

        system = get_system(system_id)
        if system is not None:
            self._provision_dbgate_sidecar(system, system_container_id, manifest)

    def _reconcile_httpsproxy_sidecar(
        self, system_id: str, slug: str, system_container_id: str, system_restarted: bool = False
    ) -> None:
        """Mesmo racional do `_reconcile_dbgate_sidecar`, pro proxy HTTP(S) de saída — esse sobe
        sempre (nunca condicional a manifesto)."""
        from .. import provisioning as _p

        client = _docker()
        try:
            sidecar = client.containers.get(_p.httpsproxy_sidecar_name(slug))
        except docker.errors.NotFound:
            pass
        else:
            _revive_sidecar(sidecar, system_id, slug, system_restarted)
            return
        log.warning("reconciliação: sidecar do proxy HTTP(S) ausente para %s; recriando", slug)
        from ..services.systems import get_system

        system = get_system(system_id)
        if system is not None:
            self._provision_httpsproxy_sidecar(system, system_container_id)


# Estados em que o container existe mas não está rodando e aceita `start` (D1). `restarting`
# e `paused` ficam como estão; `dead` não aceita `start` e também fica como está: o monitor de
# saúde segue mostrando a app fora do ar.
_STOPPED_STATES = ("created", "exited")


# Rótulos do gateway de saída (change gateway-credencial-sob-demanda, D3): a impressão digital da
# chave e o resumo do restante do ambiente e da imagem (D8).
_APIGW_KEY_LABEL = "appaiforge.apigw-key"
_APIGW_CONFIG_LABEL = "appaiforge.apigw-config"


def _shares_network(sidecar, system_container_id: str) -> bool:
    return sidecar.attrs["HostConfig"]["NetworkMode"] == f"container:{system_container_id}"


# Referência -> (quando, erro) da última falha ao baixar: uma passada da reconciliação não repete a
# tentativa a cada sistema.
_failed_pulls: dict[str, tuple[float, str]] = {}
_PULL_RETRY_SECONDS = 60


def _find_gateway_image(client: docker.DockerClient, *, pull: bool) -> None:
    """Procura a imagem do gateway no host e, com `pull`, a baixa se faltar; sem ela, levanta. Depois
    de uma falha ao baixar, espera `_PULL_RETRY_SECONDS` para tentar de novo."""
    from .. import provisioning as _p

    image = _p.get_settings().base_image
    try:
        client.images.get(image)
        return
    except docker.errors.ImageNotFound:
        pass
    failed_at, error = _failed_pulls.get(image, (None, "não está no host"))
    if not pull or (failed_at is not None and time.monotonic() - failed_at < _PULL_RETRY_SECONDS):
        raise RuntimeError(error)
    try:
        client.images.pull(image)
    except Exception as exc:
        _failed_pulls[image] = (time.monotonic(), str(exc))
        raise
    _failed_pulls.pop(image, None)


def _gateway_image_ready(client: docker.DockerClient, slug: str, *, pull: bool) -> bool:
    """A imagem do gateway está no host ou, com `pull`, pôde ser baixada. Conferida antes de girar a
    chave e remover o gateway em execução (menos o do modelo antigo, que `refresh_api_gateway` remove
    antes). A reconciliação não baixa aqui, com a trava do sistema: `fetch_gateway_image` já tentou."""
    from .. import provisioning as _p

    try:
        _find_gateway_image(client, pull=pull)
    except Exception as exc:  # noqa: BLE001 - não pode impedir o resto da reconciliação do sistema
        log.warning("gateway de saída de %s à espera da imagem %s, indisponível: %s", slug,
                    _p.get_settings().base_image, exc)
        return False
    return True


def _apigateway_is_current(sidecar, system_id: str, system_container_id: str) -> bool:
    """O sidecar está na rede do container atual do sistema, foi criado com a configuração e a
    imagem atuais do portal e com uma chave que ele ainda aceita. Sem os rótulos, é do modelo antigo,
    que recebia o valor dos segredos no ambiente."""
    from .. import api_gateway_key
    from .. import provisioning as _p

    env = dict(item.partition("=")[::2] for item in sidecar.attrs.get("Config", {}).get("Env") or [])
    config = _p.api_gateway_sidecar_config(system_id, current_ca=env.get("GATEWAY_EXTRA_CA_PEM", ""))
    return (
        _shares_network(sidecar, system_container_id)
        and sidecar.labels.get(_APIGW_CONFIG_LABEL) == _p.api_gateway_config_fingerprint(config)
        and sidecar.labels.get(_APIGW_KEY_LABEL) in api_gateway_key.accepted_fingerprints(system_id)
    )


def _remove_leftover_apigateway(sidecar, slug: str) -> None:
    """Uma falha só vai para o log: a próxima passada da reconciliação tenta de novo."""
    try:
        sidecar.remove(force=True)
    except docker.errors.NotFound:
        pass
    except Exception as exc:  # noqa: BLE001 - não pode impedir o resto da reconciliação do sistema
        log.warning("reconciliação: gateway de saída de %s, sem API ativa, não pôde ser removido: %s", slug, exc)
    else:
        log.warning("reconciliação: gateway de saída de %s removido: nenhuma API ativa", slug)


def _revive_sidecar(sidecar, system_id: str, slug: str, system_restarted: bool) -> None:
    """Sidecar presente (D2 de reconcile-restart-stopped-container). Ele usa a rede do container
    do sistema (`network_mode: container:<id>`): se o sistema acabou de ser religado, o sidecar
    que ficou rodando está preso à rede antiga, então é reiniciado (`restart` também liga um
    parado); com o sistema rodando, só o sidecar parado é religado. Sidecar de outro dono
    não é tocado."""
    if owner_description(sidecar.labels, system_id, installation_id()) is not None:
        return
    if system_restarted:
        log.warning("reconciliação: reiniciando %s depois de religar o sistema %s", sidecar.name, slug)
        sidecar.restart()
    elif sidecar.status in _STOPPED_STATES:
        log.warning("reconciliação: sidecar %s parado (%s); religando", sidecar.name, sidecar.status)
        sidecar.start()


def _own_container(client: docker.DockerClient, name: str, system_id: str):
    """Container `name`, só se for deste portal para `system_id` (D2); senão
    `ComputeUnitOwnedElsewhere`. `docker.errors.NotFound` passa adiante."""
    container = client.containers.get(name)
    owner = owner_description(container.labels, system_id, installation_id())
    if owner is not None:
        raise ComputeUnitOwnedElsewhere(name, owner)
    return container


def _ensure_ours(client: docker.DockerClient, name: str, system_id: str) -> None:
    """Sem container com esse nome, ou com um deste portal para o sistema: segue. Com um de
    outro dono: `ComputeUnitOwnedElsewhere`, antes de qualquer remoção (D2)."""
    try:
        _own_container(client, name, system_id)
    except docker.errors.NotFound:
        pass


def _remove_container_if_exists(client: docker.DockerClient, name: str) -> bool:
    """Remoção retry-ável (corridas entre provisionamento, refresh de conexões e reconciliação —
    mesmo padrão do container do sistema). Devolve False se o container continua lá."""
    for _ in range(5):
        try:
            client.containers.get(name).remove(force=True)
            return True
        except docker.errors.NotFound:
            return True
        except docker.errors.APIError:
            time.sleep(1)
    return False


def _execution_identity(mode: ExecutionMode) -> dict:
    """kwargs de identidade de execução do container (ADR 0018, spec container-lifecycle).

    reduced e sandboxed: usuário não-root da imagem, sem capabilities, sem escalada de
    privilégio — sandboxed ganha a camada adicional de seccomp/Landlock dentro do container,
    instalada pelo supervisor (etapa 2, capability agent-sandbox), mas a identidade no
    `docker.containers.run()` é a mesma. legacy: `user="root"` explícito."""
    if mode in (ExecutionMode.reduced, ExecutionMode.sandboxed):
        return {
            "user": f"{AGENT_UID}:{AGENT_GID}",
            "cap_drop": ["ALL"],
            "security_opt": ["no-new-privileges"],
        }
    return {"user": "root"}
