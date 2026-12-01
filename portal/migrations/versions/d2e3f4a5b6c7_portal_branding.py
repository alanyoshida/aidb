"""Marca do portal (change logo-e-nome-do-portal, D1).

`portal_branding`: linha única com o nome da marca e o logo. Sem linha, o portal usa o padrão
("AIDB", sem logo), então não há seed nem migração de dados.

Revision ID: d2e3f4a5b6c7
Revises: c1d2e3f4a5b6
Create Date: 2026-12-01 13:00:00.000000

"""
import sqlalchemy as sa
from alembic import op

revision = 'd2e3f4a5b6c7'
down_revision = 'c1d2e3f4a5b6'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'portal_branding',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('brand_name', sa.String(40), nullable=False, server_default='AIDB'),
        sa.Column('logo_content_type', sa.String(40), nullable=True),
        sa.Column('logo_data', sa.LargeBinary(), nullable=True),
        sa.Column('logo_updated_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table('portal_branding')
