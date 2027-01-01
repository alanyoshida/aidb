"""Destinos internos do gateway de saída, declarados por quem instala (change gateway-no-kubernetes)."""

import importlib
import json
import sys

import pytest

from appaiforge.config import get_settings
from appaiforge.internal_destinations import (
    InternalDestination,
    InvalidInternalDestinations,
    is_metadata_or_local,
    load,
    match,
)
from appaiforge.services.external_secrets import InvalidSecret, validate_base_url

ENV = "APPAIFORGE_API_GATEWAY_INTERNAL_DESTINATIONS"
LITELLM = {"host": "litellm.ia.svc.cluster.local", "port": 4000, "scheme": "http", "namespace": "ia",
           "podLabels": {"app": "litellm"}}


@pytest.fixture()
def declarar(monkeypatch):
    def _declarar(*itens):
        monkeypatch.setenv(ENV, json.dumps(itens))
        get_settings.cache_clear()

    _declarar()
    yield _declarar
    monkeypatch.undo()
    get_settings.cache_clear()


# --- leitura da lista ----------------------------------------------------------------------------

@pytest.mark.parametrize("raw", ["", "  \n", "[]"])
def test_lista_vazia(raw):
    assert load(raw) == ()


def test_campos_e_padroes(declarar):
    completo = {**LITELLM, "host": "LiteLLM.IA", "podPort": 8000, "cidrs": ["10.1.0.0/16", "10.2.0.7"]}
    declarar(completo, {"host": "10.0.0.5", "port": 443})
    assert load() == (
        InternalDestination(scheme="http", host="litellm.ia", port=4000, namespace="ia",
                            pod_labels={"app": "litellm"}, pod_port=8000, cidrs=("10.1.0.0/16", "10.2.0.7/32")),
        InternalDestination(scheme="https", host="10.0.0.5", port=443, namespace="", pod_labels={},
                            pod_port=443, cidrs=()),
    )


BASE = {"host": "api.interna", "port": 443}


@pytest.mark.parametrize("raw", ["{", "{}", "null", '"texto"', "3"])
def test_json_que_nao_e_lista_e_recusado(raw):
    with pytest.raises(InvalidInternalDestinations, match=ENV) as erro:
        load(raw)
    assert erro.value.__context__ is None or erro.value.__suppress_context__  # sem rastro encadeado


@pytest.mark.parametrize("item,campo", [
    ("texto", ""),
    ({**BASE, "porta": 1}, ".porta"),
    ({"port": 443}, ".host"),
    ({**BASE, "host": ""}, ".host"),
    ({**BASE, "host": 7}, ".host"),
    ({**BASE, "host": "api.interna/v1"}, ".host"),
    ({**BASE, "host": "usuario@api.interna"}, ".host"),
    ({**BASE, "host": "*.interna"}, ".host"),
    ({**BASE, "host": "api.interna:443"}, ".host"),
    ({**BASE, "host": "api interna"}, ".host"),
    ({**BASE, "host": "fd00::1%eth0"}, ".host"),
    ({**BASE, "host": "127.1"}, ".host"),
    ({**BASE, "host": "2130706433"}, ".host"),
    ({**BASE, "host": "0x7f.1"}, ".host"),
    ({**BASE, "host": "localhost"}, ".host"),
    ({**BASE, "host": "LOCALHOST."}, ".host"),
    ({**BASE, "host": "app.localhost"}, ".host"),
    ({**BASE, "host": "metadata"}, ".host"),
    ({**BASE, "host": "metadata.google.internal"}, ".host"),
    ({**BASE, "host": "instance-data"}, ".host"),
    ({"host": "api.interna"}, ".port"),
    ({**BASE, "port": 0}, ".port"),
    ({**BASE, "port": 65536}, ".port"),
    ({**BASE, "port": "443"}, ".port"),
    ({**BASE, "port": True}, ".port"),
    ({**BASE, "podPort": 0}, ".podPort"),
    ({**BASE, "podPort": None}, ".podPort"),
    ({**BASE, "scheme": "ftp"}, ".scheme"),
    ({**BASE, "scheme": ["http"]}, ".scheme"),
    ({**BASE, "cidrs": ["10.0.0.0/33"]}, ".cidrs"),
    ({**BASE, "cidrs": ["10.0.0.5/24"]}, ".cidrs"),
    ({**BASE, "cidrs": [10]}, ".cidrs"),
    ({**BASE, "cidrs": "10.0.0.0/8"}, ".cidrs"),
    ({**BASE, "podLabels": ["app"]}, ".podLabels"),
    ({**BASE, "podLabels": {"app": 1}}, ".podLabels"),
    ({**BASE, "namespace": "ia"}, ".podLabels"),
    ({**BASE, "namespace": "ia", "podLabels": {}}, ".podLabels"),
    ({**BASE, "namespace": 1}, ".namespace"),
    ({**BASE, "podLabels": {"app": "litellm"}}, ".namespace"),
    ({**BASE, "podLabels": {"app": "litellm"}, "namespace": ""}, ".namespace"),
    ({"host": "PRIMEIRO.interna", "port": 443, "scheme": "https"}, ""),
])
def test_item_invalido_diz_o_indice_e_o_campo(item, campo):
    with pytest.raises(InvalidInternalDestinations) as erro:
        load(json.dumps([{"host": "primeiro.interna", "port": 443}, item]))
    assert str(erro.value).startswith(f"{ENV}[1]{campo}: ")


@pytest.mark.parametrize("cidr", [
    "0.0.0.0/0", "::/0", "127.0.0.0/8", "127.0.0.1", "126.0.0.0/7", "::1", "169.254.0.0/16",
    "169.254.169.254/32", "169.254.10.0/24", "168.0.0.0/6", "fe80::/10", "fe80::1/128", "fd00:ec2::254",
    "fd00::/8", "100.100.100.200/32", "100.64.0.0/10", "::ffff:0:0/96", "::ffff:169.254.169.254/128",
])
def test_faixa_que_toca_loopback_ou_metadados_e_recusada(cidr):
    with pytest.raises(InvalidInternalDestinations) as erro:
        load(json.dumps([{**BASE, "cidrs": ["10.0.0.0/8", cidr]}]))
    assert str(erro.value).startswith(f"{ENV}[0].cidrs: ") and "metadados" in str(erro.value)


def test_faixas_privadas_comuns_sao_aceitas():
    faixas = ["10.0.0.0/8", "172.16.0.0/12", "192.168.1.0/24", "100.100.100.0/25", "fd00:1::/32"]
    [destino] = load(json.dumps([{**BASE, "cidrs": faixas}]))
    assert destino.cidrs == tuple(faixas)


def test_mensagem_nao_repete_credencial_do_host():
    with pytest.raises(InvalidInternalDestinations) as erro:
        load(json.dumps([{**BASE, "host": "usuario:senha-secreta@api.interna"}]))
    assert "senha-secreta" not in str(erro.value)


def test_lista_invalida_impede_a_subida(declarar, monkeypatch):
    """O portal cai logo no início, antes de tocar no banco."""
    def nao_chega(*a, **kw):
        raise AssertionError("a subida passou da validação")

    declarar(LITELLM, {**LITELLM, "port": 0})
    monkeypatch.setattr("appaiforge.db.get_engine", nao_chega)
    monkeypatch.setattr("appaiforge.telemetry.configure", nao_chega)
    monkeypatch.delitem(sys.modules, "appaiforge.main", raising=False)
    with pytest.raises(InvalidInternalDestinations, match=r"\[1\]\.port: "):
        importlib.import_module("appaiforge.main")


# --- casamento -----------------------------------------------------------------------------------

def test_casa_por_esquema_host_e_porta(declarar):
    declarar(LITELLM)
    assert match("http://LiteLLM.ia.svc.cluster.local:4000/v1").pod_labels == {"app": "litellm"}
    for outro in ("https://litellm.ia.svc.cluster.local:4000", "http://litellm.ia.svc.cluster.local:4001",
                  "http://litellm.ia.svc.cluster.local", "http://x.litellm.ia.svc.cluster.local:4000",
                  "http://litellm:4000", "http://[", "http://litellm.ia.svc.cluster.local:x", ""):
        assert match(outro) is None


def test_porta_padrao_do_esquema_e_ipv6(declarar):
    declarar({"host": "api.interna", "port": 80, "scheme": "http"}, {"host": "api.interna", "port": 443},
             {"host": "[FD00:0::1]", "port": 8443})
    assert match("http://api.interna/v1").port == 80
    assert match("https://api.interna").scheme == "https"
    assert match("https://[fd00::1]:8443").host == "fd00::1"


# --- cadastro ------------------------------------------------------------------------------------

def test_cadastro_aceita_so_o_declarado(declarar):
    declarar(LITELLM)
    ok = "http://litellm.ia.svc.cluster.local:4000/v1"
    assert validate_base_url(ok + "/") == ok
    for recusado in ("http://api.exemplo.com", "http://litellm.ia.svc.cluster.local", "https://10.0.0.5",
                     "https://litellm.ia.svc.cluster.local.internal:4000"):
        with pytest.raises(InvalidSecret):
            validate_base_url(recusado)
    with pytest.raises(InvalidSecret, match="HTTPS"):
        validate_base_url("http://litellm.ia.svc.cluster.local:4001", allow_private=True)


@pytest.mark.parametrize("item,url,guardado", [
    ({"host": "litellm", "port": 80, "scheme": "http"}, "http://litellm:80/v1", "http://litellm/v1"),
    ({"host": "litellm", "port": 443, "scheme": "http"}, "http://litellm:443", "http://litellm:443"),
    ({"host": "litellm", "port": 80}, "https://litellm:80", "https://litellm:80"),
    ({"host": "api.empresa.internal", "port": 443}, "https://api.empresa.internal:443",
     "https://api.empresa.internal"),
    ({"host": "10.0.0.5", "port": 8080, "scheme": "http"}, "http://10.0.0.5:8080/", "http://10.0.0.5:8080"),
    ({"host": "fd00::1", "port": 8080, "scheme": "http"}, "http://[fd00::1]:8080", "http://[fd00::1]:8080"),
])
def test_destino_declarado_guarda_a_porta_fora_do_padrao(declarar, item, url, guardado):
    declarar(item)
    assert validate_base_url(url, allow_private=False) == guardado


@pytest.mark.parametrize("url", [
    "http://usuario:senha@litellm.ia.svc.cluster.local:4000",
    "http://litellm.ia.svc.cluster.local:4000?x=1",
    "http://litellm.ia.svc.cluster.local:4000#x",
    "http://litellm.ia.svc.cluster.local:4000/../x",
])
def test_destino_declarado_passa_pelas_demais_checagens(declarar, url):
    declarar(LITELLM)
    with pytest.raises(InvalidSecret):
        validate_base_url(url)


# --- loopback e metadados ------------------------------------------------------------------------

@pytest.mark.parametrize("ip", [
    "127.0.0.1", "169.254.169.254", "fd00:ec2::254", "100.100.100.200", "::1", "::ffff:169.254.169.254",
    "::ffff:127.0.0.1", "::ffff:100.100.100.200", "fe80::1", "224.0.0.1", "ff02::1", "0.0.0.0", "::",
    "fd00:ec2::254%eth0",
])
def test_local_e_metadados_nunca(ip):
    assert is_metadata_or_local(ip)
    with pytest.raises(InvalidInternalDestinations, match=r"\[0\]\.host: "):
        load(json.dumps([{"host": ip, "port": 443}]))
    for allow_private in (True, False):
        with pytest.raises(InvalidSecret):
            validate_base_url(f"https://[{ip}]" if ":" in ip else f"https://{ip}", allow_private=allow_private)


@pytest.mark.parametrize("ip", ["10.0.0.5", "100.100.100.201", "fd00::1", "8.8.8.8", "::ffff:10.0.0.5"])
def test_rede_privada_comum_nao_e_local_nem_metadados(ip):
    assert not is_metadata_or_local(ip)
