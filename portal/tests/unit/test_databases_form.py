"""Formulário de conexão do catálogo: campos de TLS (pentest A-16)."""

from nicegui import Client
from nicegui.page import page

from appaiforge.ui import databases


def test_campos_de_tls_no_cadastro_e_na_edicao(monkeypatch):
    calls: dict = {}
    monkeypatch.setattr(databases.connections, "create_connection", lambda *a, **k: calls.setdefault("create", k))
    monkeypatch.setattr(databases.connections, "update_connection", lambda *a, **k: calls.setdefault("update", k))
    monkeypatch.setattr(databases.connections, "connection_systems", lambda _id: [])
    monkeypatch.setattr(databases, "get_current_user", lambda: None)
    monkeypatch.setattr(databases, "notify", lambda *a, **k: None)
    with Client(page("/form-tls")).content:
        form = databases._ConnectionForm(lambda: None)
        form.open_new()
        assert form.tls_mode.value == "disable" and not form.tls_ca.visible
        assert "texto puro" in form.tls_hint.text
        for field, value in ((form.name, "c"), (form.host, "h"), (form.database, "d"), (form.username, "u"),
                             (form.password, "p")):
            field.set_value(value)
        form.tls_mode.set_value("verify-full")
        assert form.tls_ca.visible  # a CA só aparece quando o certificado é conferido
        form.tls_ca.set_value("PEM")
        form._save()
        assert (calls["create"]["tls_mode"], calls["create"]["tls_ca"]) == ("verify-full", "PEM")

        form.open_edit({"id": "1", "name": "c", "kind": "mysql", "host": "h", "port": 3306, "database": "d",
                        "username": "u", "description": None, "tls_mode": "require", "tls_ca": ""})
        assert form.tls_mode.value == "require" and not form.tls_ca.visible
        form._save()
        assert calls["update"]["tls_mode"] == "require"

        form.open_new()  # nada da conexão anterior sobra no formulário
        assert form.tls_mode.value == "disable" and form.tls_ca.value == ""
