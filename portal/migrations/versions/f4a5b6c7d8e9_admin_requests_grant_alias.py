"""Pedidos ao administrador, estado do merge request e alias na autorização (change
permissoes-e-conversa-em-foco, D5, D6 e D7).

- `admin_requests`: pedidos do dono de uma app ao administrador, no máximo um aberto por app e motivo.
- `system_git_remotes.mr_*`: último merge request aberto pelo portal e o estado consultado no GitLab.
- Autorizações de banco e de API externa sem alias ganham um a partir do nome no catálogo, com sufixo
  numérico quando a variável de ambiente já é de outra autorização do mesmo sistema. Quem já tinha
  alias o mantém, mesmo repetido.
- O teto (`max_mode`) passa a ser sempre igual ao modo; o modo em vigor não muda.

Revision ID: f4a5b6c7d8e9
Revises: e3f4a5b6c7d8
Create Date: 2026-12-22 12:00:00.000000

"""
import re
import unicodedata

import sqlalchemy as sa
from alembic import op

revision = 'f4a5b6c7d8e9'
down_revision = 'e3f4a5b6c7d8'
branch_labels = None
depends_on = None

_ALIAS_MAX = 120
_MR_COLUMNS = ('mr_iid', 'mr_state', 'mr_sha', 'mr_sent_at', 'mr_checked_at')


def _suggest(name: str, fallback: str) -> str:
    ascii_name = unicodedata.normalize('NFKD', name or '').encode('ascii', 'ignore').decode()
    return re.sub(r'[^a-z0-9_-]+', '-', ascii_name.lower()).strip('-_')[:_ALIAS_MAX] or fallback


def _key(alias: str) -> str:
    return re.sub(r'[^A-Z0-9]', '_', alias.upper())


def _fill_aliases(grants: str, catalog: str, fk: str, fallback: str) -> None:
    cx = op.get_bind()
    used: dict[str, set[str]] = {}
    for row in cx.execute(sa.text(
        f"SELECT system_id, alias FROM {grants} WHERE coalesce(alias, '') <> ''"
    )):
        used.setdefault(row.system_id, set()).add(_key(row.alias))
    pending = cx.execute(sa.text(
        f"SELECT g.id, g.system_id, c.name FROM {grants} g JOIN {catalog} c ON c.id = g.{fk} "
        "WHERE coalesce(g.alias, '') = '' ORDER BY g.created_at, g.id"
    )).all()
    for row in pending:
        taken = used.setdefault(row.system_id, set())
        base = alias = _suggest(row.name, fallback)
        n = 2
        while _key(alias) in taken:
            suffix = f'-{n}'
            alias = base[:_ALIAS_MAX - len(suffix)] + suffix
            n += 1
        taken.add(_key(alias))
        cx.execute(
            sa.text(f"UPDATE {grants} SET alias = :alias, alias_key = :key WHERE id = :id"),
            {'alias': alias, 'key': _key(alias), 'id': row.id},
        )


def upgrade() -> None:
    op.create_table(
        'admin_requests',
        sa.Column('id', sa.String(32), primary_key=True),
        sa.Column('system_id', sa.String(32), sa.ForeignKey('systems.id'), nullable=False, index=True),
        sa.Column('reason', sa.String(30), nullable=False),
        sa.Column('author_email', sa.String(255), nullable=False, server_default=''),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('closed_by_email', sa.String(255), nullable=True),
        sa.Column('dismissed', sa.Boolean(), nullable=False, server_default='false'),
    )
    op.create_index(
        'uq_admin_request_open', 'admin_requests', ['system_id', 'reason'], unique=True,
        postgresql_where=sa.text('closed_at IS NULL'),
    )
    op.add_column('system_git_remotes', sa.Column('mr_iid', sa.Integer(), nullable=True))
    op.add_column('system_git_remotes', sa.Column('mr_state', sa.String(20), nullable=True))
    op.add_column('system_git_remotes', sa.Column('mr_sha', sa.String(64), nullable=True))
    op.add_column('system_git_remotes', sa.Column('mr_sent_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('system_git_remotes', sa.Column('mr_checked_at', sa.DateTime(timezone=True), nullable=True))

    _fill_aliases('db_connection_grants', 'db_connections', 'connection_id', 'banco')
    _fill_aliases('external_secret_grants', 'external_secrets', 'secret_id', 'api')
    op.execute("UPDATE db_connection_grants SET max_mode = mode WHERE max_mode <> mode")


def downgrade() -> None:
    for column in reversed(_MR_COLUMNS):
        op.drop_column('system_git_remotes', column)
    op.drop_index('uq_admin_request_open', table_name='admin_requests')
    op.drop_table('admin_requests')
