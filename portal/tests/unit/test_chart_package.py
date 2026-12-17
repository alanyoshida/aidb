"""Chart publicado no GHCR (change helm-chart-oci, tarefa 1.3).

Roda `.github/scripts/package-chart.sh` num diretório temporário e renderiza o pacote. Pula se o
helm ou o bash não estiverem instalados, salvo na CI (`CI` definido), onde a falta é falha, como
em `test_helm_chart.py`."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
CHART = ROOT / "deploy" / "helm" / "appaiforge-portal"
SCRIPT = ROOT / ".github" / "scripts" / "package-chart.sh"
REGISTRY = "ghcr.io/exemplo/appaiforge"

pytestmark = pytest.mark.skipif(
    (shutil.which("helm") is None or shutil.which("bash") is None) and not os.environ.get("CI"),
    reason="helm ou bash não instalado")


def _version() -> str:
    return yaml.safe_load((CHART / "Chart.yaml").read_text())["version"]


@pytest.fixture(scope="module")
def package(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("chart")
    result = subprocess.run(["bash", str(SCRIPT), _version(), REGISTRY], cwd=ROOT,
                            env={**os.environ, "OUT_DIR": str(out)},
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    path = Path(result.stdout.strip().splitlines()[-1])
    assert path.is_file()
    return path


def _render(chart: Path, *args: str) -> list[dict]:
    result = subprocess.run(["helm", "template", "aidb", str(chart), "-n", "aidb", *args],
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return [d for d in yaml.safe_load_all(result.stdout) if d]


def _portal(docs: list[dict]) -> tuple[set[str], dict[str, str]]:
    """Imagens do Pod do portal (containers e initContainers) e o env do container principal."""
    deployment = next(d for d in docs if d["kind"] == "Deployment"
                      and d["metadata"]["labels"].get("app.kubernetes.io/component") == "portal")
    spec = deployment["spec"]["template"]["spec"]
    pods = spec["containers"] + spec.get("initContainers", [])
    images = {c["image"] for c in pods if "/portal:" in c["image"] or c["image"].startswith("appaiforge/")}
    env = {e["name"]: e.get("value") for e in spec["containers"][0]["env"]}
    return images, env


def test_pacote_aponta_para_as_imagens_publicadas(package):
    version = _version()
    images, env = _portal(_render(package, "--set", "portal.migrateOnStart=true"))
    assert images == {f"{REGISTRY}/portal:{version}"}  # portal e initContainer de migração
    assert env["APPAIFORGE_BASE_IMAGE"] == f"{REGISTRY}/base:{version}"
    assert env["APPAIFORGE_CLAUDE_CODE_IMAGE"] == f"{REGISTRY}/claude-code:{version}"


def test_values_production_do_pacote_tambem_aponta_para_o_ghcr(package, tmp_path):
    subprocess.run(["tar", "-xzf", str(package), "-C", str(tmp_path)], check=True)
    prod = tmp_path / "appaiforge-portal" / "values-production.yaml"
    images, env = _portal(_render(package, "-f", str(prod)))
    assert images == {f"{REGISTRY}/portal:{_version()}"}
    assert env["APPAIFORGE_BASE_IMAGE"] == f"{REGISTRY}/base:{_version()}"


def test_imagem_do_operador_prevalece(package):
    images, env = _portal(_render(package, "--set", "image.repository=registro.empresa.com/portal",
                                  "--set", "image.tag=9.9.9",
                                  "--set", "portal.baseImage=registro.empresa.com/base:9.9.9"))
    assert images == {"registro.empresa.com/portal:9.9.9"}
    assert env["APPAIFORGE_BASE_IMAGE"] == "registro.empresa.com/base:9.9.9"


def test_chart_do_repositorio_continua_com_os_nomes_locais(package):
    images, env = _portal(_render(CHART))
    assert images == {f"appaiforge/portal:{_version()}"}
    assert "APPAIFORGE_BASE_IMAGE" not in env  # cai no padrão do portal, appaiforge/base:<versão>
    assert "APPAIFORGE_CLAUDE_CODE_IMAGE" not in env


def test_pacote_ligado_ao_repositorio(package):
    result = subprocess.run(["helm", "show", "chart", str(package)], capture_output=True, text=True, timeout=60)
    chart = yaml.safe_load(result.stdout)
    assert chart["sources"] == ["https://github.com/alanyoshida/aidb"]
    assert chart["home"] == "https://github.com/alanyoshida/aidb"
