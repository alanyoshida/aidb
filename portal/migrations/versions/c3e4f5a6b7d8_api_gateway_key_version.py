"""Versão da chave do gateway de saída em `systems`.

Só acrescenta a coluna; os sistemas existentes começam na versão 0.

Revision ID: c3e4f5a6b7d8
Revises: b2d3f4a5c6e7
Create Date: 2026-12-31 00:00:00.000000

"""
import sqlalchemy as sa
from alembic import op

revision = 'c3e4f5a6b7d8'
down_revision = 'b2d3f4a5c6e7'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('systems', sa.Column('api_gateway_key_version', sa.Integer(), server_default='0', nullable=False))


def downgrade() -> None:
    op.drop_column('systems', 'api_gateway_key_version')
