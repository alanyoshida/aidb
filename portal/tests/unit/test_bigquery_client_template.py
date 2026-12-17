"""Helper canônico de BigQuery da app (change bigquery-credential-out-of-app, task 3.1).

Um BigQuery falso em loopback faz o papel do gateway do sidecar: o cliente do helper fala com
ele sem credencial nenhuma, no projeto da conexão, com o dataset da conexão como padrão."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from appaiforge.app_template import bigquery_client as helper


class _FakeBigQuery(BaseHTTPRequestHandler):
    seen: list = []

    def log_message(self, *args):
        pass

    def _reply(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _record(self, body=b""):
        type(self).seen.append({"method": self.command, "path": self.path.split("?")[0],
                                "auth": self.headers.get("Authorization"), "body": body})

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self._record(body)
        req = json.loads(body or b"{}")
        if self.path.split("?")[0].endswith("/queries"):
            self._reply({"kind": "bigquery#queryResponse", "jobComplete": True, "totalRows": "1",
                         "schema": {"fields": [{"name": "um", "type": "INTEGER"}]},
                         "rows": [{"f": [{"v": "1"}]}],
                         "jobReference": {"projectId": "proj", "jobId": "j1", "location": "US"}})
        else:
            self._reply({"kind": "bigquery#job", "status": {"state": "DONE"},
                         "jobReference": {"projectId": "proj", "jobId": "j1", "location": "US"},
                         "configuration": req.get("configuration", {}), "statistics": {}})

    def do_GET(self):
        self._record()
        self._reply({"kind": "bigquery#getQueryResultsResponse", "jobComplete": True, "totalRows": "1",
                     "schema": {"fields": [{"name": "um", "type": "INTEGER"}]}, "rows": [{"f": [{"v": "1"}]}],
                     "jobReference": {"projectId": "proj", "jobId": "j1", "location": "US"}})


@pytest.fixture
def gateway(monkeypatch):
    _FakeBigQuery.seen = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeBigQuery)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("DATABASE_URL_DADOS_GCP", "bigquery://proj/vendas?user_supplied_client=True")
    monkeypatch.setenv("BIGQUERY_ENDPOINT_DADOS_GCP", f"http://127.0.0.1:{server.server_address[1]}")
    monkeypatch.delenv("BIGQUERY_EMULATOR_HOST", raising=False)
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    yield _FakeBigQuery.seen
    server.shutdown()


def test_cliente_consulta_pelo_gateway_sem_credencial(gateway):
    client = helper.bigquery_client("dados-gcp")
    rows = [tuple(r) for r in client.query("SELECT 1 AS um").result()]

    assert rows == [(1,)]
    assert gateway, "o cliente não chegou ao gateway"
    assert all(r["auth"] is None for r in gateway)
    assert all(r["path"].startswith("/bigquery/v2/projects/proj/") for r in gateway)
    posted = json.loads(next(r["body"] for r in gateway if r["method"] == "POST"))
    # tabelas sem projeto/dataset resolvem para o dataset da conexão
    query = posted.get("configuration", {}).get("query", posted)
    assert query["defaultDataset"] == {"projectId": "proj", "datasetId": "vendas"}


def test_conexao_inativa_da_erro_claro(monkeypatch):
    monkeypatch.delenv("DATABASE_URL_OUTRA", raising=False)
    monkeypatch.delenv("BIGQUERY_ENDPOINT_OUTRA", raising=False)
    with pytest.raises(helper.BigQueryNotConfigured, match="BIGQUERY_ENDPOINT_OUTRA"):
        helper.bigquery_client("outra")


def test_url_antiga_com_credencial_sem_endpoint_nao_e_aceita(monkeypatch):
    monkeypatch.setenv("DATABASE_URL_VELHA", "bigquery://p/d?credentials_base64=e30=")
    monkeypatch.delenv("BIGQUERY_ENDPOINT_VELHA", raising=False)
    with pytest.raises(helper.BigQueryNotConfigured):
        helper.bigquery_client("velha")
