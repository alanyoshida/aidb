"""Script de atualização do compose de produção (change atualizar-compose-por-script, D8).

Roda `deploy/upgrade-compose.sh` com `docker` e `git` falsos na frente do `PATH`. Os falsos registram
cada chamada num arquivo e respondem conforme variáveis de ambiente, então o teste confere a ordem
dos passos e as recusas sem Docker e sem tocar no checkout real. Pula sem bash, salvo na CI."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "deploy" / "upgrade-compose.sh"
REGISTRY = "ghcr.io/alanyoshida/appaiforge"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None and not os.environ.get("CI"),
                                reason="bash não instalado")

FAKE_DOCKER = r"""#!/usr/bin/env bash
echo "docker $*" >> "$FAKE_LOG"
[[ "$1 $2" == "compose version" ]] && exit 0
if [[ "$1" == compose ]]; then
  shift
  while [[ "$1" == -f || "$1" == --env-file ]]; do shift 2; done
  case "$1 $2 $3" in
    "exec -T portal")
      if grep -q " up -d$" "$FAKE_LOG"; then
        [[ -n "${FAKE_VERSION_AFTER_UP:-}" ]] && { echo "$FAKE_VERSION_AFTER_UP"; exit 0; }
        exit 1
      fi
      [[ -n "${FAKE_PORTAL_VERSION:-}" ]] && { echo "$FAKE_PORTAL_VERSION"; exit 0; }
      exit 1 ;;
    "exec -T postgres")
      if [[ -n "${FAKE_POSTGRES_DOWN:-}" ]] && ! grep -q "up -d --wait postgres" "$FAKE_LOG"; then
        exit 1
      fi
      [[ -n "${FAKE_DUMP_EMPTY:-}" ]] || printf 'PGDMP-falso'
      exit 0 ;;
    "run --rm --no-deps")
      [[ -n "${FAKE_MIGRATION_FAILS:-}" ]] && exit 1
      exit 0 ;;
  esac
fi
exit 0
"""

FAKE_GIT = r"""#!/usr/bin/env bash
echo "git $*" >> "$FAKE_LOG"
case "$1" in
  status) printf '%b' "${FAKE_GIT_DIRTY:-}"; exit 0 ;;
  rev-parse)
    args="$*"
    if [[ "$args" == *refs/tags/* ]]; then
      wanted="${args##*refs/tags/}"
      for tag in ${FAKE_TAGS:-}; do [[ "$tag" == "$wanted" ]] && exit 0; done
      exit 1
    fi
    echo abc1234; exit 0 ;;
  describe)
    [[ -n "${FAKE_CURRENT_TAG:-}" ]] && { echo "$FAKE_CURRENT_TAG"; exit 0; }
    exit 128 ;;
esac
exit 0
"""

# Chamadas que mudam alguma coisa: nenhuma pode aparecer numa recusa ou num ensaio.
MUTATING = re.compile(r"pg_dump|^git checkout|^docker (pull|tag|build)|^docker compose .* (build|run|up)( |$)")


@pytest.fixture
def install(tmp_path):
    """Raiz falsa com o compose e o arquivo de ambiente, e os executáveis falsos."""
    root = tmp_path / "repo"
    (root / "deploy").mkdir(parents=True)
    (root / "deploy" / "production.env").write_text("APPAIFORGE_SECRET_KEY=x\n")
    (root / "deploy" / "docker-compose.production.yml").write_text("name: aidb-prod\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in (("docker", FAKE_DOCKER), ("git", FAKE_GIT)):
        path = bin_dir / name
        path.write_text(body)
        path.chmod(0o755)
    return root, bin_dir, tmp_path / "calls.log"


def _run(install, *args, **env):
    root, bin_dir, log = install
    log.write_text("")
    base_env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "FAKE_LOG": str(log),
        "UPGRADE_HEALTH_INTERVAL": "0",
    }
    result = subprocess.run(["bash", str(SCRIPT), *args, "--raiz", str(root)],
                            env={**base_env, **env}, capture_output=True, text=True, timeout=60)
    return result, log.read_text().splitlines()


def _index(calls: list[str], pattern: str) -> int:
    for i, line in enumerate(calls):
        if re.search(pattern, line):
            return i
    raise AssertionError(f"chamada {pattern!r} não encontrada em:\n" + "\n".join(calls))


def _mutating(calls: list[str]) -> list[str]:
    return [c for c in calls if MUTATING.search(c)]


EM_DIA = {"FAKE_PORTAL_VERSION": "1.17.0", "FAKE_TAGS": "v1.17.0 v1.17.1",
          "FAKE_VERSION_AFTER_UP": "1.17.1", "FAKE_CURRENT_TAG": "v1.17.0"}


def test_atualizacao_completa_na_ordem(install):
    result, calls = _run(install, "1.17.1", **EM_DIA)
    assert result.returncode == 0, result.stdout + result.stderr
    order = [
        r"pg_dump",
        r"^git checkout .*v1\.17\.1$",
        rf"^docker pull {REGISTRY}/base:1\.17\.1$",
        rf"^docker tag {REGISTRY}/base:1\.17\.1 appaiforge/base:1\.17\.1$",
        rf"^docker pull {REGISTRY}/claude-code:1\.17\.1$",
        rf"^docker tag {REGISTRY}/claude-code:1\.17\.1 appaiforge/claude-code:1\.17\.1$",
        r"^docker compose .* build portal docker-filter$",
        r"^docker compose .* run --rm --no-deps -w /app/portal portal alembic upgrade head$",
        r"^docker compose .* up -d$",
    ]
    positions = [_index(calls, p) for p in order]
    assert positions == sorted(positions), "\n".join(calls)
    # a conferência da versão nova vem depois da subida
    assert any("exec -T portal" in c for c in calls[positions[-1]:])
    assert "1.17.1" in result.stdout


def test_backup_gravado_e_conferido(install):
    root, _, _ = install
    result, _ = _run(install, "1.17.1", **EM_DIA)
    assert result.returncode == 0, result.stdout + result.stderr
    dumps = list((root / "deploy" / "backups").glob("aidb-1.17.0-*.dump"))
    assert len(dumps) == 1
    assert dumps[0].read_bytes().startswith(b"PGDMP")
    assert str(dumps[0]) in result.stdout


def test_backup_na_pasta_pedida(install, tmp_path):
    result, _ = _run(install, "1.17.1", "--backup-dir", str(tmp_path / "bk"), **EM_DIA)
    assert result.returncode == 0, result.stdout + result.stderr
    assert len(list((tmp_path / "bk").glob("aidb-1.17.0-*.dump"))) == 1


def test_backup_vazio_para_antes_do_checkout(install):
    result, calls = _run(install, "1.17.1", **EM_DIA, FAKE_DUMP_EMPTY="1")
    assert result.returncode != 0
    _index(calls, "pg_dump")
    assert "backup" in (result.stdout + result.stderr).lower()
    assert not any(c.startswith("git checkout") for c in calls)
    assert not any(" up -d" in c for c in calls)


def test_postgres_fora_do_ar_sobe_so_ele_para_o_backup(install):
    result, calls = _run(install, "1.17.1", **EM_DIA, FAKE_POSTGRES_DOWN="1")
    assert result.returncode == 0, result.stdout + result.stderr
    assert _index(calls, r" up -d --wait postgres$") < _index(calls, "pg_dump")


@pytest.mark.parametrize("args, env, message", [
    (["1.17.0"], {**EM_DIA, "FAKE_PORTAL_VERSION": "1.17.1"}, "mais antiga"),
    (["1.17.1"], {**EM_DIA, "FAKE_GIT_DIRTY": " M portal/appaiforge/app.py\n"}, "portal/appaiforge/app.py"),
    (["1.17"], EM_DIA, "X.Y.Z"),
    (["1.18.0"], EM_DIA, "v1.18.0"),
], ids=["downgrade", "arvore-suja", "versao-invalida", "tag-inexistente"])
def test_recusa_sem_mudar_nada(install, args, env, message):
    root, _, _ = install
    result, calls = _run(install, *args, **env)
    assert result.returncode != 0
    assert message in result.stdout + result.stderr
    assert _mutating(calls) == []
    assert not (root / "deploy" / "backups").exists()


def test_recusa_sem_arquivo_de_ambiente(install):
    root, _, _ = install
    (root / "deploy" / "production.env").unlink()
    result, calls = _run(install, "1.17.1", **EM_DIA)
    assert result.returncode != 0
    assert "production.env" in result.stdout + result.stderr
    assert _mutating(calls) == []


def test_migracao_que_falha_para_antes_de_subir(install):
    root, _, _ = install
    result, calls = _run(install, "1.17.1", **EM_DIA, FAKE_MIGRATION_FAILS="1")
    assert result.returncode != 0
    after = calls[_index(calls, "alembic upgrade head"):]
    assert not any(re.search(r" up -d$", c) for c in after)
    output = result.stdout + result.stderr
    dump = next((root / "deploy" / "backups").glob("aidb-1.17.0-*.dump"))
    assert str(dump) in output
    assert "v1.17.0" in output
    assert "pg_restore" in output
    # os gateways de saída novos não servem ao portal antigo: a dica leva ao passo a passo
    assert "docs/operacao.md" in output and "APPAIFORGE_API_GATEWAY_SERVICE_TOKEN" in output and "-apigw" in output


def test_imagens_construidas_do_checkout(install):
    result, calls = _run(install, "1.17.1", "--build-imagens", **EM_DIA)
    assert result.returncode == 0, result.stdout + result.stderr
    assert not any(c.startswith("docker pull") for c in calls)
    checkout = _index(calls, r"^git checkout")
    base = _index(calls, r"^docker build -t appaiforge/base:1\.17\.1 -f base-image/Dockerfile base-image$")
    claude = _index(calls, r"^docker build -t appaiforge/claude-code:1\.17\.1 "
                           r"-f base-image/Dockerfile\.claude-code base-image$")
    assert checkout < base < claude < _index(calls, "alembic upgrade head")


def test_registro_proprio(install):
    result, calls = _run(install, "1.17.1", "--registro", "ghcr.io/fork/appaiforge", **EM_DIA)
    assert result.returncode == 0, result.stdout + result.stderr
    _index(calls, r"^docker pull ghcr.io/fork/appaiforge/base:1\.17\.1$")


def test_ensaio_nao_muda_nada(install):
    root, _, _ = install
    result, calls = _run(install, "1.17.1", "--dry-run", **EM_DIA)
    assert result.returncode == 0, result.stdout + result.stderr
    assert _mutating(calls) == []
    assert not (root / "deploy" / "backups").exists()
    planned = [line for line in result.stdout.splitlines() if line.startswith("+ ")]
    order = ["pg_dump", "git checkout", "docker pull", "build portal", "alembic upgrade head", "up -d"]
    positions = [next(i for i, line in enumerate(planned) if needle in line) for needle in order]
    assert positions == sorted(positions), "\n".join(planned)


def test_portal_fora_do_ar_segue_com_aviso(install):
    env = {k: v for k, v in EM_DIA.items() if k != "FAKE_PORTAL_VERSION"}
    result, _ = _run(install, "1.17.1", **env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "aviso" in (result.stdout + result.stderr).lower()


def test_saude_que_nao_chega_na_versao_nova_falha(install):
    result, calls = _run(install, "1.17.1", "--timeout", "1", **{**EM_DIA, "FAKE_VERSION_AFTER_UP": "1.17.0"})
    assert result.returncode != 0
    assert "1.17.1" in result.stdout + result.stderr
    _index(calls, r" up -d$")


def test_script_so_executa_main_na_ultima_linha():
    """O checkout troca o próprio script no meio da execução; com tudo em funções e só `main` na
    última linha, o bash já leu o arquivo inteiro antes de começar (D1)."""
    text = re.sub(r"<<'EOF'\n.*?\nEOF\n", "\n", SCRIPT.read_text(), flags=re.S)  # texto da ajuda
    lines = [line for line in text.splitlines() if line.strip()]
    assert lines[-1] == 'main "$@"'
    top_level = [line for line in lines if not line.startswith((" ", "#", "}")) and "() {" not in line]
    assert top_level == ['main "$@"']
