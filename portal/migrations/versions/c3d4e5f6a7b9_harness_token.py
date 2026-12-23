"""Token de serviço da API do agente por sistema (change authenticate-agent-harness-api, D1).

`systems.harness_token_encrypted` fica nulo até a primeira leitura: o portal gera o token quando
precisa dele (provisionamento ou chamada ao harness), então não há preenchimento aqui.

Revision ID: c3d4e5f6a7b9
Revises: f4a5b6c7d8e9
Create Date: 2026-12-23 12:00:00.000000

"""
import sqlalchemy as sa
from alembic import op

revision = 'c3d4e5f6a7b9'
down_revision = 'f4a5b6c7d8e9'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('systems', sa.Column('harness_token_encrypted', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('systems', 'harness_token_encrypted')
