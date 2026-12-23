"""Troca periódica do token da sessão.

As sessões abertas continuam valendo: sem `token_hash`, o hash do token é o próprio `id`.

Revision ID: b2d3f4a5c6e7
Revises: a1c2e3f4b5d6
Create Date: 2026-12-23 23:00:00.000000

"""
import sqlalchemy as sa
from alembic import op

revision = 'b2d3f4a5c6e7'
down_revision = 'a1c2e3f4b5d6'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('sessions', sa.Column('token_hash', sa.String(64), nullable=True))
    op.add_column('sessions', sa.Column('previous_token_hash', sa.String(64), nullable=True))
    op.add_column('sessions', sa.Column('rotated_at', sa.DateTime(timezone=True), nullable=True))
    op.create_unique_constraint('uq_sessions_token_hash', 'sessions', ['token_hash'])
    op.create_index('ix_sessions_previous_token_hash', 'sessions', ['previous_token_hash'])


def downgrade() -> None:
    # quem já trocou de token entra de novo: o `id` guarda o hash do primeiro
    op.execute("DELETE FROM sessions WHERE token_hash IS NOT NULL")
    op.drop_index('ix_sessions_previous_token_hash', table_name='sessions')
    op.drop_constraint('uq_sessions_token_hash', 'sessions', type_='unique')
    op.drop_column('sessions', 'rotated_at')
    op.drop_column('sessions', 'previous_token_hash')
    op.drop_column('sessions', 'token_hash')
