"""Gateway HTTP do BigQuery (change bigquery-credential-out-of-app, tasks 1.1/1.2) — upstream falso,
sem rede: a app fala com o gateway pelo ASGITransport do httpx e o gateway fala com um
MockTransport."""

import asyncio
import base64
import datetime
import json
import socket

import httpx
import pytest

import bq_gateway

PROJECT = "meu-proj"


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


class FakeCreds:
    def __init__(self, token="tok-1", expires_in=3600):
        self.token = token
        self.expiry = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) + datetime.timedelta(seconds=expires_in)
        self.refreshes = 0

    def refresh(self, request):
        import time

        time.sleep(0.05)  # dá tempo de a outra requisição chegar enquanto renova
        self.refreshes += 1
        self.token = f"tok-renovado-{self.refreshes}"
        self.expiry = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) + datetime.timedelta(hours=1)


class _Stream(httpx.AsyncByteStream):
    """Corpo em streaming, como chega da rede (o `content=` do httpx já vem lido)."""

    def __init__(self, data: bytes, chunk: int = 4096):
        self._data, self._chunk = data, chunk

    async def __aiter__(self):
        for i in range(0, len(self._data), self._chunk):
            yield self._data[i:i + self._chunk]


def _resp(status, data: bytes, headers=None):
    headers = {"content-type": "application/json", "content-length": str(len(data)), **(headers or {})}
    return httpx.Response(status, headers=headers, stream=_Stream(data))


def _gateway(handler, creds=None, anonymous=False):
    upstream = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    source = None if anonymous else bq_gateway.TokenSource(creds or FakeCreds(), request_factory=lambda: None)
    return bq_gateway.Gateway(PROJECT, source, upstream="https://bq.upstream", client=upstream, name="vendas")


def _app_client(gw):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=gw), base_url="http://127.0.0.1:15401")


def _recorder():
    seen = []

    def handler(request: httpx.Request):
        seen.append(request)
        data = json.dumps({"kind": "bigquery#queryResponse", "eco": request.content.decode()}).encode()
        return _resp(200, data, {"x-upstream": "1"})

    return seen, handler


@pytest.mark.parametrize("method,path", [
    ("POST", f"/bigquery/v2/projects/{PROJECT}/queries"),
    ("POST", f"/bigquery/v2/projects/{PROJECT}/jobs"),
    ("GET", f"/bigquery/v2/projects/{PROJECT}/queries/job-1?pageToken=abc&location=US"),
    ("GET", f"/bigquery/v2/projects/{PROJECT}/datasets/vendas/tables"),
    ("POST", f"/upload/bigquery/v2/projects/{PROJECT}/jobs?uploadType=multipart"),
])
def test_repassa_api_do_projeto_com_token_da_service_account(method, path):
    seen, handler = _recorder()
    gw = _gateway(handler)

    async def go():
        async with _app_client(gw) as c:
            return await c.request(method, path, content=b'{"query": "SELECT 1"}' if method == "POST" else None,
                                   headers={"Authorization": "Bearer da-app", "Content-Type": "application/json"})

    resp = _run(go())
    assert resp.status_code == 200
    assert resp.headers["x-upstream"] == "1"
    assert len(seen) == 1
    req = seen[0]
    assert str(req.url) == "https://bq.upstream" + path
    assert req.headers["authorization"] == "Bearer tok-1"  # o da app foi descartado
    assert req.headers["content-type"] == "application/json"
    if method == "POST":
        assert req.content == b'{"query": "SELECT 1"}'
        assert resp.json()["eco"] == '{"query": "SELECT 1"}'


@pytest.mark.parametrize("path,motivo", [
    ("/bigquery/v2/projects/outro-projeto/queries", "só alcança o projeto meu-proj"),
    ("/storage/v1/b", "só repassa a API REST do BigQuery"),
    ("/bigquery/v2/projects/meu-proj%2F..%2Foutro-projeto/queries", "caminho inválido"),
    ("/bigquery/v2/projects//meu-proj/queries", "caminho inválido"),
    ("/bigquery/v2/projects/meu-proj-falso/queries", "só alcança o projeto meu-proj"),
    ("/", "só repassa a API REST do BigQuery"),
])
def test_recusa_fora_do_projeto_sem_chamar_o_upstream(path, motivo):
    seen, handler = _recorder()
    gw = _gateway(handler)

    async def go():
        async with _app_client(gw) as c:
            return await c.post(path, content=b"{}")

    resp = _run(go())
    assert resp.status_code == 403
    erro = resp.json()["error"]
    assert erro["code"] == 403 and motivo in erro["message"]
    assert seen == []


@pytest.mark.parametrize("path", [
    "/bigquery/v2/projects/meu-proj/../outro-projeto/queries",
    "/bigquery/v2/projects/meu-proj/./queries",
    "/bigquery/v2/projects/meu-proj%2F..%2Foutro-projeto/queries",
    "/bigquery/v2/projects/meu-proj\\..\\outro/queries",
])
def test_check_path_recusa_segmentos_de_navegacao(path):
    # o cliente httpx normaliza `..` antes de enviar; aqui o caminho chega cru, como de um socket
    assert bq_gateway.check_path(path, PROJECT) == "caminho inválido"


def test_check_path_aceita_projeto_e_upload():
    assert bq_gateway.check_path(f"/bigquery/v2/projects/{PROJECT}", PROJECT) is None
    assert bq_gateway.check_path(f"/upload/bigquery/v2/projects/{PROJECT}/jobs?x=1", PROJECT) is None


def test_resposta_grande_passa_integra():
    corpo = json.dumps({"rows": [{"f": [{"v": str(i)}]} for i in range(20000)], "pageToken": "p2"}).encode()

    def handler(request):
        return _resp(200, corpo)

    gw = _gateway(handler)

    async def go():
        async with _app_client(gw) as c:
            return await c.get(f"/bigquery/v2/projects/{PROJECT}/queries/j?pageToken=p1")

    resp = _run(go())
    assert resp.content == corpo


def test_token_vencendo_e_renovado_uma_vez_para_requisicoes_simultaneas():
    creds = FakeCreds(expires_in=60)  # dentro da margem de 5 min
    seen, handler = _recorder()
    gw = _gateway(handler, creds=creds)

    async def go():
        async with _app_client(gw) as c:
            url = f"/bigquery/v2/projects/{PROJECT}/queries"
            return await asyncio.gather(c.post(url, content=b"{}"), c.post(url, content=b"{}"))

    r1, r2 = _run(go())
    assert r1.status_code == r2.status_code == 200
    assert creds.refreshes == 1
    assert {r.headers["authorization"] for r in seen} == {"Bearer tok-renovado-1"}


def test_token_valido_nao_e_renovado():
    creds = FakeCreds(expires_in=3600)
    seen, handler = _recorder()
    gw = _gateway(handler, creds=creds)

    async def go():
        async with _app_client(gw) as c:
            return await c.get(f"/bigquery/v2/projects/{PROJECT}/datasets")

    _run(go())
    assert creds.refreshes == 0


def test_falha_ao_autorizar_vira_502_sem_chamar_o_upstream():
    class Quebrada(FakeCreds):
        def refresh(self, request):
            raise RuntimeError("invalid_grant")

    seen, handler = _recorder()
    gw = _gateway(handler, creds=Quebrada(token=None))

    async def go():
        async with _app_client(gw) as c:
            return await c.get(f"/bigquery/v2/projects/{PROJECT}/datasets")

    resp = _run(go())
    assert resp.status_code == 502
    assert seen == []


def test_modo_emulador_nao_envia_authorization():
    seen, handler = _recorder()
    gw = _gateway(handler, anonymous=True)

    async def go():
        async with _app_client(gw) as c:
            return await c.get(f"/bigquery/v2/projects/{PROJECT}/datasets", headers={"Authorization": "Bearer x"})

    _run(go())
    assert "authorization" not in seen[0].headers


def test_escopo_segue_o_modo():
    assert bq_gateway.scopes_for("read_only") == ["https://www.googleapis.com/auth/bigquery.readonly"]
    assert bq_gateway.scopes_for("read_write") == ["https://www.googleapis.com/auth/bigquery"]
    assert bq_gateway.scopes_for(None) == ["https://www.googleapis.com/auth/bigquery.readonly"]


def _dsn(info):
    b64 = base64.urlsafe_b64encode(json.dumps(info).encode()).decode()
    return f"bigquery://{PROJECT}/vendas?credentials_base64={b64}"


@pytest.mark.parametrize("mode,scope", [
    ("read_only", "https://www.googleapis.com/auth/bigquery.readonly"),
    ("read_write", "https://www.googleapis.com/auth/bigquery"),
])
def test_from_connection_pede_o_escopo_do_modo(monkeypatch, mode, scope):
    from google.oauth2 import service_account

    pedidos = []

    def fake_from_info(info, scopes):
        pedidos.append((info, scopes))
        return FakeCreds()

    monkeypatch.setattr(service_account.Credentials, "from_service_account_info", staticmethod(fake_from_info))
    info = {"type": "service_account", "client_email": "sa@meu-proj.iam.gserviceaccount.com"}
    gw = bq_gateway.from_connection({"name": "vendas", "dsn": _dsn(info), "mode": mode}, env={})
    assert pedidos == [(info, [scope])]
    assert gw.project == PROJECT
    assert gw._upstream == "https://bigquery.googleapis.com"
    assert gw._token_source is not None


def test_from_connection_com_emulador_e_anonimo():
    gw = bq_gateway.from_connection({"name": "vendas", "dsn": _dsn({}), "mode": "read_write"},
                                    env={"BIGQUERY_EMULATOR_HOST": "http://emulador:9050"})
    assert gw._upstream == "http://emulador:9050"
    assert gw._token_source is None


def test_serve_atende_por_socket_real():
    """O servidor de verdade (uvicorn) atende no loopback e repassa ao upstream."""
    seen, handler = _recorder()
    gw = _gateway(handler)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    async def go():
        task = asyncio.ensure_future(bq_gateway.serve("127.0.0.1", port, gw))
        try:
            async with httpx.AsyncClient() as c:
                for _ in range(50):
                    try:
                        return await c.post(f"http://127.0.0.1:{port}/bigquery/v2/projects/{PROJECT}/queries",
                                            content=b'{"query": "SELECT 1"}')
                    except httpx.ConnectError:
                        await asyncio.sleep(0.05)
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    resp = _run(go())
    assert resp.status_code == 200
    assert seen[0].headers["authorization"] == "Bearer tok-1"
