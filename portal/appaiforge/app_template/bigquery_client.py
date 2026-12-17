"""Acesso da app gerada ao BigQuery (change bigquery-credential-out-of-app, D4/D5).

A app NÃO recebe a chave da Service Account. Para cada conexão BigQuery ativa ela recebe:

- `DATABASE_URL_<ALIAS>=bigquery://<project>/<dataset>?user_supplied_client=True`;
- `BIGQUERY_ENDPOINT_<ALIAS>=http://127.0.0.1:<porta>`, um gateway local da plataforma que
  repassa a API do BigQuery e põe a autorização da conexão em cada requisição.

Este módulo monta o cliente apontado para o gateway, sem credencial. Copie-o para a app e use
sempre ele:

    from portal_templates.bigquery_client import bigquery_client, bigquery_engine

    client = bigquery_client("dados")                 # google.cloud.bigquery.Client
    rows = client.query("SELECT id, nome FROM clientes LIMIT 10").result()

    engine = bigquery_engine("dados")                 # SQLAlchemy (sqlalchemy-bigquery)
    with engine.connect() as conn:
        conn.execute(sqlalchemy.text("SELECT 1"))

Tabelas sem projeto/dataset no SQL resolvem para o dataset da conexão. A Storage Read API
(gRPC) não passa pelo gateway: o engine já a desliga, e `to_dataframe()`/`to_arrow()` precisam de
`create_bqstorage_client=False`.

Dependências no venv da app: `uv add google-cloud-bigquery sqlalchemy-bigquery`.
"""

from __future__ import annotations

import os
import re
from urllib.parse import unquote, urlparse


class BigQueryNotConfigured(RuntimeError):
    """A conexão não está ativa neste sistema (faltam as variáveis de ambiente)."""


def _env_key(alias: str) -> str:
    return re.sub(r"[^A-Z0-9]", "_", alias.upper())


def _settings(alias: str) -> tuple[str, str, str, str]:
    key = _env_key(alias)
    url = os.environ.get(f"DATABASE_URL_{key}", "")
    endpoint = os.environ.get(f"BIGQUERY_ENDPOINT_{key}", "")
    if not url.startswith("bigquery://") or not endpoint:
        raise BigQueryNotConfigured(
            f"a conexão BigQuery '{alias}' não está ativa neste sistema: faltam DATABASE_URL_{key} e "
            f"BIGQUERY_ENDPOINT_{key}. Peça ao dono do sistema para ativá-la no portal."
        )
    parsed = urlparse(url)
    return url, endpoint, unquote(parsed.netloc), parsed.path.lstrip("/")


def bigquery_client(alias: str):
    """`google.cloud.bigquery.Client` da conexão `alias`, falando com o gateway local."""
    from google.api_core.client_options import ClientOptions
    from google.auth.credentials import AnonymousCredentials
    from google.cloud import bigquery

    _url, endpoint, project, dataset = _settings(alias)
    job_config = bigquery.QueryJobConfig(default_dataset=f"{project}.{dataset}") if dataset else None
    return bigquery.Client(
        project=project,
        credentials=AnonymousCredentials(),
        client_options=ClientOptions(api_endpoint=endpoint),
        default_query_job_config=job_config,
    )


def bigquery_engine(alias: str, **kwargs):
    """Engine SQLAlchemy (`sqlalchemy-bigquery`) da conexão `alias`, sobre `bigquery_client`."""
    import sqlalchemy

    url, _endpoint, _project, _dataset = _settings(alias)
    connect_args = {"client": bigquery_client(alias), "prefer_bqstorage_client": False,
                    **kwargs.pop("connect_args", {})}
    return sqlalchemy.create_engine(url, connect_args=connect_args, **kwargs)
