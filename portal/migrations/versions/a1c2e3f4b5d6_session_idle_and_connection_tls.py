"""Último uso da sessão (limite de inatividade) e TLS por conexão de banco.

Sessões abertas antes desta migração ficam com o valor vazio e contam a inatividade a partir da
criação até o primeiro uso. Conexões existentes ficam sem TLS, como já funcionavam.

Revision ID: a1c2e3f4b5d6
Revises: d4e5f6a7b9c0
Create Date: 2026-12-23 20:00:00.000000

"""
import sqlalchemy as sa
from alembic import op

revision = 'a1c2e3f4b5d6'
down_revision = 'd4e5f6a7b9c0'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('sessions', sa.Column('last_used_at', sa.DateTime(timezone=True), nullable=True))
    # quem está logado agora não cai na subida da versão
    op.execute("UPDATE sessions SET last_used_at = now()")
    op.add_column('db_connections', sa.Column('tls_mode', sa.String(20), nullable=False, server_default='disable'))
    op.add_column('db_connections', sa.Column('tls_ca', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('db_connections', 'tls_ca')
    op.drop_column('db_connections', 'tls_mode')
    op.drop_column('sessions', 'last_used_at')
