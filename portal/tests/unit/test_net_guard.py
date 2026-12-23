"""Destinos recusados pelo teste de conexão e pela API do GitLab (pentest A-12 e A-33)."""

import pytest

from appaiforge import net_guard
from appaiforge.config import get_settings
from appaiforge.net_guard import DestinationBlocked, check_destination


@pytest.fixture()
def strict(monkeypatch):
    monkeypatch.setenv("APPAIFORGE_DESTINATION_ALLOW_LOOPBACK", "false")
    get_settings.cache_clear()


@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "[::1]", "169.254.169.254", "0.0.0.0", "::ffff:127.0.0.1", "fe80::1"])
def test_recusa_loopback_link_local_e_nao_especificado(strict, host):
    with pytest.raises(DestinationBlocked):
        check_destination(host, 5432)


@pytest.mark.parametrize("host", ["10.0.0.5", "192.168.1.10", "172.16.3.4", "8.8.8.8"])
def test_aceita_privado_e_publico(strict, host):
    check_destination(host, 5432)


def test_nome_que_resolve_para_loopback_e_recusado(strict, monkeypatch):
    monkeypatch.setattr(net_guard.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("127.0.0.1", 5432))])
    with pytest.raises(DestinationBlocked):
        check_destination("banco.interno.exemplo", 5432)


def test_um_endereco_ruim_entre_varios_basta(strict, monkeypatch):
    answers = [(2, 1, 6, "", ("10.0.0.5", 5432)), (2, 1, 6, "", ("169.254.169.254", 5432))]
    monkeypatch.setattr(net_guard.socket, "getaddrinfo", lambda *a, **k: answers)
    with pytest.raises(DestinationBlocked):
        check_destination("banco.interno.exemplo", 5432)


def test_nome_que_nao_resolve_passa_para_quem_conecta(strict, monkeypatch):
    def boom(*a, **k):
        raise OSError("nome desconhecido")

    monkeypatch.setattr(net_guard.socket, "getaddrinfo", boom)
    check_destination("nao-existe.exemplo", 5432)


def test_loopback_liberado_por_configuracao(monkeypatch):
    monkeypatch.setenv("APPAIFORGE_DESTINATION_ALLOW_LOOPBACK", "true")
    get_settings.cache_clear()
    check_destination("127.0.0.1", 5432)
    with pytest.raises(DestinationBlocked):
        check_destination("169.254.169.254", 80)


def test_teste_de_conexao_recusa_metadados_sem_conectar(strict, monkeypatch):
    from appaiforge.services import connections

    def nunca(*a, **k):
        raise AssertionError("não devia conectar")

    monkeypatch.setattr(connections.psycopg, "connect", nunca)
    with pytest.raises(connections.ConnectionFailed, match="destino permitido"):
        connections.test_connection("postgres", "169.254.169.254", 80, "db", "u", "p")


def test_falha_de_conexao_nao_devolve_o_detalhe_do_driver(monkeypatch, caplog):
    from appaiforge.services import connections

    def refused(*a, **k):
        raise connections.psycopg.OperationalError('connection to server at "10.244.0.21", port 5432 failed: FATAL: x')

    monkeypatch.setattr(connections.psycopg, "connect", refused)
    with pytest.raises(connections.ConnectionFailed) as exc, caplog.at_level("WARNING"):
        connections.test_connection("postgres", "10.0.0.5", 5432, "db", "u", "segredo")
    assert "10.244.0.21" not in str(exc.value) and "FATAL" not in str(exc.value)
    assert "10.244.0.21" in caplog.text


def test_api_do_gitlab_recusa_metadados_e_nao_envia_o_token(strict, monkeypatch):
    import httpx

    from appaiforge import git_sync

    def nunca(*a, **k):
        raise AssertionError("não devia chamar")

    monkeypatch.setattr(httpx.Client, "request", nunca)
    secrets = type("S", (), {"api_url": "http://169.254.169.254", "api_token": "tok"})()
    with pytest.raises(git_sync.RemoteError, match="destino permitido"):
        git_sync._gitlab(secrets, "GET", "/projects/x")
