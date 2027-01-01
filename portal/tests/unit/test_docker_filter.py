"""Filtro do docker.sock, exercitado com o cliente Docker de verdade contra um daemon falso."""

import asyncio
import json
import threading

import docker
import pytest

from appaiforge import docker_filter as df

EXEC_ID = "e" * 64


class _Daemon:
    """Fala o bastante da API do Docker num socket unix e guarda o que recebeu."""

    def __init__(self):
        self.seen: list[tuple[str, str, bytes]] = []

    async def handle(self, reader, writer):
        head = (await reader.readuntil(b"\r\n\r\n")).decode()
        method, target, _ = head.split("\r\n")[0].split(" ")
        length = next((int(x.split(":")[1]) for x in head.split("\r\n") if x.lower().startswith("content-length")), 0)
        body = await reader.readexactly(length)
        self.seen.append((method, target, body))
        path = target.split("?")[0]
        path = path[path.index("/", 1):] if path.startswith("/v1") else path
        status, payload = 200, {}
        if path == "/version":
            payload = {"ApiVersion": "1.44"}
        elif path.startswith("/containers/sumiu"):
            status, payload = 404, {"message": "No such container"}
        elif path.endswith("/json") and path.startswith("/containers/"):
            name = path.split("/")[2]
            labels = {} if name == "alheio" else {"appaiforge.managed": "true"}
            payload = {"Id": name, "Name": f"/{name}", "Config": {"Labels": labels, "Tty": False}, "State": {"Status": "running"}}
            if name == "json":
                payload = []
        elif path == "/containers/create":
            status, payload = 201, {"Id": "novo", "Warnings": []}
        elif path.endswith("/exec"):
            status, payload = 201, {"Id": EXEC_ID}
        elif path.endswith("/start") and "/exec/" in path:
            out = b"saida"
            writer.write(b"HTTP/1.1 101 UPGRADED\r\nContent-Type: application/vnd.docker.raw-stream\r\n"
                         b"Connection: Upgrade\r\nUpgrade: tcp\r\n\r\n"
                         + b"\x01\0\0\0" + len(out).to_bytes(4, "big") + out)
            await writer.drain()
            writer.close()
            return
        elif path == f"/exec/{EXEC_ID}/json":
            payload = {"ExitCode": 3}
        data = json.dumps(payload).encode()
        writer.write(f"HTTP/1.1 {status} X\r\nContent-Type: application/json\r\nContent-Length: {len(data)}\r\n"
                     "Connection: close\r\n\r\n".encode() + data)
        await writer.drain()
        writer.close()


@pytest.fixture
def stack(tmp_path, monkeypatch):
    monkeypatch.setattr(df, "SOCKET", str(tmp_path / "d.sock"))
    roots = [tmp_path / "ws", tmp_path / "cfg"]
    for root in roots:
        (root / "erp").mkdir(parents=True)
    policy = df.Policy("net", [str(r) for r in roots], ["appaiforge/"])
    daemon, ready, loop = _Daemon(), threading.Event(), asyncio.new_event_loop()
    port = []

    async def start():
        await asyncio.start_unix_server(daemon.handle, df.SOCKET)
        server = await asyncio.start_server(lambda r, w: df.handle(policy, r, w), "127.0.0.1", 0, limit=df.MAX_HEAD)
        port.append(server.sockets[0].getsockname()[1])
        ready.set()

    loop.create_task(start())
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    assert ready.wait(5)
    client = docker.DockerClient(base_url=f"tcp://127.0.0.1:{port[0]}", version="1.44", timeout=5)
    yield client, daemon, tmp_path
    client.close()
    loop.call_soon_threadsafe(loop.stop)
    thread.join(5)


def _kwargs(tmp, **extra):
    return {
        "image": "appaiforge/base:1", "name": "appaiforge-sys-erp", "hostname": "appaiforge-sys-erp", "network": "net",
        "environment": {"A": "b"}, "labels": {"appaiforge.managed": "true"}, "user": "1000:1000",
        "volumes": {f"{tmp}/ws/erp": {"bind": "/workspace", "mode": "rw"},
                    f"{tmp}/cfg/erp": {"bind": "/config", "mode": "ro"}},
        "restart_policy": {"Name": "unless-stopped"}, "nano_cpus": 10**9, "mem_limit": "512m", "pids_limit": 100,
        "cap_drop": ["ALL"], "security_opt": ["no-new-privileges"], "storage_opt": {"size": "5g"}, "detach": True,
        **extra,
    }


def test_o_que_o_driver_pede_passa_inteiro(stack):
    client, daemon, tmp = stack
    client.containers.run(**_kwargs(tmp))
    body = json.loads(next(b for m, t, b in daemon.seen if "/containers/create" in t))
    host = body["HostConfig"]
    assert body["Env"] == ["A=b"] and body["User"] == "1000:1000" and body["Image"] == "appaiforge/base:1"
    assert host["Memory"] == 512 * 2**20 and host["PidsLimit"] == 100 and host["NanoCpus"] == 10**9
    assert host["CapDrop"] == ["ALL"] and host["SecurityOpt"] == ["no-new-privileges"]
    assert sorted(host["Binds"]) == [f"{tmp}/cfg/erp:/config:ro", f"{tmp}/ws/erp:/workspace:rw"]
    # sidecar: sem rede própria, no namespace do container do sistema
    client.containers.run(image="appaiforge/base:1", name="appaiforge-sys-erp-dbgate", command=["python", "x"],
                          network_mode="container:sistema", labels={"appaiforge.managed": "true"}, detach=True)
    container = client.containers.get("sistema")
    container.restart()
    container.stop()
    container.remove(force=True)
    assert container.put_archive("/tmp", b"tar" * 100000)
    assert daemon.seen[-1][2] == b"tar" * 100000
    assert client.containers.list(all=True, filters={"label": "appaiforge.managed=true"}) == []
    assert client.networks.get("net") is not None
    # o driver confere a imagem do gateway de saída, e a baixa se faltar, antes de trocar o container
    client.images.get("appaiforge/base:1")
    client.images.pull("appaiforge/base:2")
    assert any(m == "POST" and "/images/create" in t for m, t, _ in daemon.seen)


def test_exec_devolve_saida_e_codigo(stack):
    client, _, _ = stack
    result = client.containers.get("sistema").exec_run(["ls"], user="1000", demux=True)
    assert result.exit_code == 3 and result.output == (b"saida", None)


def test_container_que_nao_existe_continua_dando_404(stack):
    with pytest.raises(docker.errors.NotFound):
        stack[0].containers.get("sumiu")


@pytest.mark.parametrize("extra", [
    {"privileged": True}, {"cap_add": ["SYS_ADMIN"]}, {"pid_mode": "host"}, {"ipc_mode": "host"},
    {"userns_mode": "host"}, {"devices": ["/dev/sda:/dev/sda"]}, {"security_opt": ["seccomp=unconfined"]},
    {"image": "alpine"}, {"image": "appaiforge/../alpine"}, {"labels": {}}, {"name": "outro"},
    {"volumes": {"/": {"bind": "/h", "mode": "rw"}}}, {"volumes": {"/var/run/docker.sock": {"bind": "/s", "mode": "rw"}}},
    {"volumes_from": ["alheio"]}, {"mounts": [docker.types.Mount("/h", "/", type="bind")]},
    {"network": None, "network_mode": "host"}, {"network": "outra"},
    {"network": None, "network_mode": "container:alheio"}, {"entrypoint": ["sh"]}, {"sysctls": {"a": "1"}},
])
def test_criacao_perigosa_e_recusada(stack, extra):
    client, daemon, tmp = stack
    kwargs = {k: v for k, v in _kwargs(tmp, **extra).items() if v is not None}
    with pytest.raises(docker.errors.APIError) as err:
        client.containers.create(**{k: v for k, v in kwargs.items() if k != "detach"})
    assert err.value.status_code == 403
    assert not [t for _, t, _ in daemon.seen if "/containers/create" in t]


def test_montagem_so_da_pasta_do_sistema(stack):
    _, _, tmp = stack
    policy = df.Policy("net", [f"{tmp}/ws"], ["appaiforge/"])
    policy.bind(f"{tmp}/ws/erp:/workspace:rw")
    policy.bind(f"{tmp}/ws/ainda-nao-existe:/workspace:rw")
    (tmp / "ws" / "link").symlink_to("/")
    for source in (f"{tmp}/ws", f"{tmp}/ws/..", f"{tmp}/ws/../ws/erp", f"{tmp}/ws/erp/sub", f"{tmp}/ws/link", "vol"):
        with pytest.raises(df.Denied):
            policy.bind(f"{source}:/workspace:rw")


def test_campo_com_outra_caixa_ou_repetido_nao_passa():
    policy = df.Policy("net", [], ["appaiforge/"])
    base = {"Image": "appaiforge/base:1", "Labels": {df.LABEL: "true"}, "HostConfig": {"NetworkMode": "net"}}
    assert policy.create(base) == (base, None)
    with pytest.raises(df.Denied):
        policy.create({**base, "hostconfig": {"Privileged": True}})
    with pytest.raises(df.Denied):
        policy.create({**base, "HostConfig": {"NetworkMode": "net", "privileged": True}})


@pytest.mark.parametrize("call", [
    lambda c: c.containers.get("alheio"), lambda c: c.api.remove_container("alheio"),
    lambda c: c.api.exec_create("alheio", "id"), lambda c: c.api.exec_create("sistema", "id", privileged=True),
    lambda c: c.containers.list(all=True), lambda c: c.info(), lambda c: c.volumes.list(),
    lambda c: c.networks.get("outra"), lambda c: c.networks.create("outra"), lambda c: c.images.list(),
    lambda c: c.images.pull("alpine", tag="3"), lambda c: c.api.logs("sistema"),
    lambda c: c.api._result(c.api._get(c.api.base_url + "/v1.44/containers/sistema%2F..%2Falheio/json"), True),
])
def test_o_resto_da_api_e_recusado(stack, call):
    client, daemon, _ = stack
    with pytest.raises(docker.errors.APIError) as err:
        call(client)
    assert err.value.status_code == 403
