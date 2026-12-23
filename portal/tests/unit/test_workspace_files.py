"""Unitários do serviço de arquivos do workspace (tasks 1.1/1.2/1.3,
capability workspace-viewer)."""

import os

import pytest

from appaiforge import auth, workspace_files
from appaiforge.models import UserType
from appaiforge.services.systems import create_system


@pytest.fixture()
def fake_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("APPAIFORGE_WORKSPACES_DIR", str(tmp_path / "workspaces"))
    monkeypatch.setenv("APPAIFORGE_DYNAMIC_CONFIG_DIR", str(tmp_path / "dynamic"))
    from appaiforge.config import get_settings

    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


@pytest.fixture()
def system(fake_workspace, clean_db):
    editor = auth.create_user("wf@t.local", "pw", UserType.editor.value)
    return create_system(editor, "Workspace Files", "wf-sys")


def _write(system, rel_path: str, content: bytes) -> None:
    full = os.path.join(workspace_files.project_dir(system), rel_path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(content)


def test_project_dir_eh_app_dentro_do_workspace(system):
    from appaiforge.checkpoints import workspace_dir

    assert workspace_files.project_dir(system) == os.path.join(workspace_dir(system), "app")


def test_list_tree_devolve_vazio_quando_app_nao_existe(system):
    assert workspace_files.list_tree(system) == []


def test_list_tree_reflete_estrutura_real(system):
    _write(system, "main.py", b"print('oi')\n")
    _write(system, "templates/base.html", b"<html></html>")

    tree = workspace_files.list_tree(system)
    labels = {n["label"] for n in tree}
    assert labels == {"main.py", "templates"}

    templates_node = next(n for n in tree if n["label"] == "templates")
    assert templates_node["icon"] == workspace_files.FOLDER_ICON
    assert templates_node["children"][0]["label"] == "base.html"
    assert templates_node["children"][0]["id"] == os.path.join("templates", "base.html")

    main_node = next(n for n in tree if n["label"] == "main.py")
    assert main_node["icon"] == "code"


def test_list_tree_omite_diretorios_tecnicos(system):
    _write(system, "main.py", b"print('oi')\n")
    _write(system, ".venv/lib/x.py", b"x = 1\n")
    _write(system, "__pycache__/main.cpython-312.pyc", b"\x00\x01")
    _write(system, ".git/HEAD", b"ref: refs/heads/main\n")

    tree = workspace_files.list_tree(system)
    labels = {n["label"] for n in tree}
    assert labels == {"main.py"}


def test_read_file_texto_normal(system):
    _write(system, "main.py", b"print('ola')\n")
    content = workspace_files.read_file(system, "main.py")
    assert content.binary is False
    assert content.text == "print('ola')\n"
    assert content.language == "Python"


def test_read_file_binario_devolve_marcador_sem_lancar(system):
    _write(system, "dados.bin", b"\x80\x81\x82\xff\xfe")
    content = workspace_files.read_file(system, "dados.bin")
    assert content.binary is True
    assert content.text is None


def test_read_file_recusa_escapar_do_projeto(system):
    _write(system, "main.py", b"print('oi')\n")
    with pytest.raises(ValueError):
        workspace_files.read_file(system, "../../etc/passwd")


def test_language_for_mapeia_extensoes_conhecidas():
    assert workspace_files.language_for("main.py") == "Python"
    assert workspace_files.language_for("pyproject.toml") == "TOML"
    assert workspace_files.language_for("uv.lock") == "TOML"


def test_language_for_extensao_desconhecida_devolve_none():
    assert workspace_files.language_for("README.XYZ") is None
    assert workspace_files.language_for("Dockerfile") is None


def test_icon_for_mapeia_categorias_conhecidas():
    assert workspace_files.icon_for("main.py") == "code"
    assert workspace_files.icon_for("data.json") == "data_object"
    assert workspace_files.icon_for("pyproject.toml") == "settings"
    assert workspace_files.icon_for("README.md") == "article"


def test_icon_for_extensao_desconhecida_devolve_padrao():
    assert workspace_files.icon_for("Dockerfile") == workspace_files.DEFAULT_FILE_ICON


def _write_openspec(system, rel_path: str, content: bytes) -> None:
    full = os.path.join(workspace_files.openspec_dir(system), rel_path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(content)


def test_openspec_recem_iniciado_nao_aparece(system):
    """O `openspec init` de todo sistema não pode fazer a aba parecer com arquivos."""
    _write_openspec(system, "config.yaml", b"schema: spec-driven\n")
    _write_openspec(system, "specs/.gitkeep", b"")
    os.makedirs(os.path.join(workspace_files.openspec_dir(system), "changes", "archive"))
    assert workspace_files.list_tree(system) == []


def test_changes_do_openspec_aparecem_e_sao_lidas(system):
    _write(system, "main.py", b"print('oi')\n")
    _write_openspec(system, "config.yaml", b"schema: spec-driven\n")
    _write_openspec(system, "changes/add-x/proposal.md", b"# Proposta\n")
    _write_openspec(system, "changes/add-x/tasks.md", b"- [ ] tarefa\n")

    tree = workspace_files.list_tree(system)
    assert [n["label"] for n in tree] == ["main.py", "openspec"]
    openspec = tree[1]
    assert [n["label"] for n in openspec["children"]] == ["changes"]  # config.yaml fica de fora
    change = openspec["children"][0]["children"][0]
    proposal_id = next(n["id"] for n in change["children"] if n["label"] == "proposal.md")

    content = workspace_files.read_file(system, proposal_id)
    assert content.text == "# Proposta\n" and content.language == "Markdown"
    assert workspace_files.display_path(proposal_id) == "openspec/changes/add-x/proposal.md"


def test_leitura_do_openspec_nao_sai_de_changes_e_specs(system):
    _write_openspec(system, "config.yaml", b"segredo: nao\n")
    with pytest.raises(ValueError):
        workspace_files.read_file(system, workspace_files.OPENSPEC_PREFIX + "config.yaml")
    with pytest.raises(ValueError):
        workspace_files.read_file(system, workspace_files.OPENSPEC_PREFIX + "changes/../../app/main.py")


def _all_workspace_files(system) -> list[str]:
    from appaiforge.checkpoints import workspace_dir

    root = workspace_dir(system)
    out = []
    for top in ("app", "openspec/changes", "openspec/specs"):
        for dirpath, _dirs, files in os.walk(os.path.join(root, top)):
            out += [os.path.relpath(os.path.join(dirpath, f), root) for f in files]
    return out


def test_kubernetes_le_pelo_pod_com_a_mesma_arvore(system, monkeypatch):
    """Piloto de produção: sob o driver Kubernetes o workspace só existe no PVC, e o Editor ficava
    vazio. A árvore montada pela listagem do Pod é a mesma da leitura local."""
    from appaiforge.config import get_settings
    from appaiforge.drivers import kubernetes_driver

    _write(system, "main.py", b"print('oi')\n")
    _write(system, "templates/base.html", b"<html></html>")
    _write(system, ".venv/lib/x.py", b"x\n")
    _write_openspec(system, "changes/add-x/proposal.md", b"# Proposta\n")
    _write_openspec(system, "specs/.gitkeep", b"")
    local = workspace_files.list_tree(system)

    files = _all_workspace_files(system)
    reads = []
    monkeypatch.setattr(get_settings(), "provisioning_driver", "kubernetes")
    monkeypatch.setattr(kubernetes_driver, "list_workspace_files", lambda s, roots, ignored: files)
    monkeypatch.setattr(kubernetes_driver, "read_workspace_file",
                        lambda s, path, base, n: reads.append((path, base)) or b"# Proposta\n")

    assert workspace_files.list_tree(system) == local
    proposal = workspace_files.OPENSPEC_PREFIX + "changes/add-x/proposal.md"
    assert workspace_files.read_file(system, proposal).text == "# Proposta\n"
    assert reads == [("/workspace/openspec/changes/add-x/proposal.md", "/workspace/openspec/changes")]
    with pytest.raises(ValueError):
        workspace_files.read_file(system, "../openspec/config.yaml")
    assert len(reads) == 1, "caminho fora da pasta é recusado antes do exec"


# --- leitura confere o arquivo que foi de fato aberto (pentest A-32) ---

def test_link_para_fora_do_projeto_e_recusado(system, tmp_path):
    secret = tmp_path / "fora.txt"
    secret.write_bytes(b"segredo")
    base = workspace_files.project_dir(system)
    os.makedirs(base, exist_ok=True)
    os.symlink(secret, os.path.join(base, "link.txt"))
    with pytest.raises((ValueError, OSError)):
        workspace_files.read_file(system, "link.txt")


def test_read_within_recusa_link_trocado_depois_da_resolucao(tmp_path):
    """O caminho já passou pela resolução; o último componente vira um link para fora."""
    base = tmp_path / "app"
    base.mkdir()
    outside = tmp_path / "fora.txt"
    outside.write_bytes(b"segredo")
    os.symlink(outside, base / "a.txt")
    with pytest.raises(OSError):
        workspace_files._read_within(str(base / "a.txt"), str(base))


def test_read_within_recusa_diretorio_trocado_por_link(tmp_path):
    base = tmp_path / "app"
    base.mkdir()
    outside = tmp_path / "fora"
    outside.mkdir()
    (outside / "a.txt").write_bytes(b"segredo")
    os.symlink(outside, base / "sub")
    with pytest.raises(ValueError):
        workspace_files._read_within(str(base / "sub" / "a.txt"), str(base))


def test_read_within_le_arquivo_do_projeto_e_recusa_o_que_nao_e_arquivo(tmp_path):
    base = tmp_path / "app"
    (base / "d").mkdir(parents=True)
    (base / "a.txt").write_bytes(b"oi")
    assert workspace_files._read_within(str(base / "a.txt"), str(base)) == b"oi"
    with pytest.raises(OSError):
        workspace_files._read_within(str(base / "d"), str(base))
