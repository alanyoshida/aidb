"""Capa do sistema (change capa-e-acoes-no-card-de-sistema, D1).

`system_covers`: uma imagem por sistema, em tabela própria para que a leitura de `systems`
nunca carregue os bytes. Sistemas existentes ficam sem capa.

Revision ID: c1d2e3f4a5b6
Revises: b6c7d8e9f0a1
Create Date: 2026-12-01 12:00:00.000000

"""
import sqlalchemy as sa
from alembic import op

revision = 'c1d2e3f4a5b6'
down_revision = 'b6c7d8e9f0a1'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'system_covers',
        sa.Column('system_id', sa.String(32), sa.ForeignKey('systems.id'), primary_key=True),
        sa.Column('content_type', sa.String(40), nullable=False),
        sa.Column('data', sa.LargeBinary(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table('system_covers')
