"""CLI do portal: bootstrap do admin e chaves de provedor LLM (tasks 1.4, ADR 0012)."""

import argparse
import sys

from .auth import create_user
from .db import get_engine
from .models import Base


def create_admin(args: argparse.Namespace) -> int:
    get_engine()
    Base.metadata.create_all(get_engine())  # idempotente; Alembic é o caminho normal
    try:
        user = create_user(args.email, args.password, "admin")
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"admin criado: {user.email} ({user.id})")
    return 0


def hash_password_cmd(args: argparse.Namespace) -> int:
    """Gera o hash scrypt para APPAIFORGE_BREAKGLASS_PASSWORD_HASH (change add-oidc-sso)."""
    import getpass

    from .security import hash_password

    password = args.password
    if password is None:
        password = getpass.getpass("senha: ")
        if getpass.getpass("confirme: ") != password:
            print("as senhas não conferem", file=sys.stderr)
            return 1
    if not password:
        print("senha vazia", file=sys.stderr)
        return 1
    print(hash_password(password))
    return 0


def set_provider_key(args: argparse.Namespace) -> int:
    from sqlalchemy import select

    from .db import session_scope
    from .models import ProviderKey
    from .security import encrypt_secret

    get_engine()
    with session_scope() as s:
        exists = s.execute(select(ProviderKey).where(ProviderKey.provider == args.provider)).scalar_one_or_none()
        if exists is not None:
            exists.key_encrypted = encrypt_secret(args.key)
            print(f"chave do provedor '{args.provider}' atualizada")
        else:
            s.add(ProviderKey(provider=args.provider, key_encrypted=encrypt_secret(args.key)))
            print(f"chave do provedor '{args.provider}' cadastrada")
    return 0


def reencrypt_secrets_cmd(args: argparse.Namespace) -> int:
    """Recifra com a chave atual tudo o que o banco guarda cifrado (troca da chave mestra)."""
    from .services.secret_rekey import reencrypt_all

    get_engine()
    report = reencrypt_all(dry_run=args.dry_run)
    verb = "a recifrar" if report.dry_run else "recifrados"
    for col in report.columns:
        print(f"{col.table}.{col.column}: {col.reencrypted} {verb}, {col.current} já na chave atual, "
              f"{len(col.failed)} ilegíveis")
        for row_id in col.failed:
            print(f"  ilegível: {col.table}.{col.column} id={row_id}", file=sys.stderr)
    if report.failed:
        print(f"{report.failed} valor(es) não decifram com nenhuma chave do chaveiro e ficaram como estavam. "
              "Confira APPAIFORGE_SECRET_KEY_PREVIOUS antes de remover qualquer chave anterior.", file=sys.stderr)
        return 1
    if report.dry_run:
        print(f"simulação: {report.reencrypted} valor(es) seriam recifrados; nada foi gravado")
    else:
        print(f"{report.reencrypted} valor(es) recifrados; o banco não depende mais de chave anterior")
    return 0


def compare_gate_decisions(args: argparse.Namespace) -> int:
    """Spike S5 (task 6.2, change db-proxy-gate-data-plane): compara o
    caminho antigo (globs) com o modo sombra do proxy no data plane."""
    from .gate_comparison import compare, format_report

    get_engine()
    report = compare(system_id=args.system_id, since_days=args.since_days, window_seconds=args.window_seconds)
    print(format_report(report))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="appaiforge")
    sub = parser.add_subparsers(dest="command", required=True)

    p_admin = sub.add_parser("create-admin", help="cria o usuário admin inicial")
    p_admin.add_argument("--email", required=True)
    p_admin.add_argument("--password", required=True)
    p_admin.set_defaults(func=create_admin)

    p_hash = sub.add_parser(
        "hash-password",
        help="gera o hash de senha para APPAIFORGE_BREAKGLASS_PASSWORD_HASH (pede a senha se omitida)",
    )
    p_hash.add_argument("--password", default=None, help="evite em shells com histórico; omita para digitar")
    p_hash.set_defaults(func=hash_password_cmd)

    p_key = sub.add_parser("set-provider-key", help="cadastra/atualiza a chave de um provedor de LLM (glm, anthropic, openai)")
    p_key.add_argument("--provider", required=True, help="id do provedor no portal (ex.: glm)")
    p_key.add_argument("--key", required=True, help="a chave de API (será armazenada cifrada)")
    p_key.set_defaults(func=set_provider_key)

    p_cmp = sub.add_parser(
        "compare-gate-decisions",
        help="spike S5: compara o gate por globs (antigo) com o modo sombra do proxy de banco",
    )
    p_cmp.add_argument("--system-id", default=None, help="restringe a um sistema; por padrão, todos")
    p_cmp.add_argument("--since-days", type=int, default=30, help="janela de dias pra trás (padrão 30)")
    p_cmp.add_argument("--window-seconds", type=float, default=30.0,
                       help="tolerância de tempo pra casar um registro antigo com um em sombra (padrão 30s)")
    p_cmp.set_defaults(func=compare_gate_decisions)

    p_rekey = sub.add_parser(
        "reencrypt-secrets",
        help="recifra com a chave atual os segredos do banco (depois de trocar APPAIFORGE_SECRET_KEY)",
    )
    p_rekey.add_argument("--dry-run", action="store_true", help="só conta o que seria recifrado, sem gravar")
    p_rekey.set_defaults(func=reencrypt_secrets_cmd)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
