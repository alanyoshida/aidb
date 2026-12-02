"""Segredos externos e gateway de saída (change gateway-de-segredos-externos, D1).

`external_secrets` (catálogo, valor cifrado), `external_secret_grants` (autorização por sistema com
limite e ativação pelo dono com alias), `external_secret_notices` (avisos ao dono) e
`external_api_calls` (registro das chamadas feitas pelo gateway, sem corpo nem valor).

Revision ID: e3f4a5b6c7d8
Revises: d2e3f4a5b6c7
Create Date: 2026-12-01 21:00:00.000000

"""
import sqlalchemy as sa
from alembic import op

revision = 'e3f4a5b6c7d8'
down_revision = 'd2e3f4a5b6c7'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'external_secrets',
        sa.Column('id', sa.String(32), primary_key=True),
        sa.Column('name', sa.String(120), nullable=False, unique=True),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('base_url', sa.String(500), nullable=False),
        sa.Column('header_name', sa.String(100), nullable=False),
        sa.Column('header_prefix', sa.String(40), nullable=False, server_default=''),
        sa.Column('value_encrypted', sa.Text(), nullable=False),
        sa.Column('value_updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        'external_secret_grants',
        sa.Column('id', sa.String(32), primary_key=True),
        sa.Column('secret_id', sa.String(32), sa.ForeignKey('external_secrets.id'), nullable=False, index=True),
        sa.Column('system_id', sa.String(32), sa.ForeignKey('systems.id'), nullable=False, index=True),
        sa.Column('max_rpm', sa.Integer(), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('alias', sa.String(120), nullable=True),
        sa.Column('alias_key', sa.String(120), nullable=True),
        sa.Column('granted_by_email', sa.String(255), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('secret_id', 'system_id', name='uq_ext_grant_secret_system'),
    )
    op.create_index(
        'uq_ext_grant_active_alias', 'external_secret_grants', ['system_id', 'alias_key'], unique=True,
        postgresql_where=sa.text('active'),
    )
    op.create_table(
        'external_secret_notices',
        sa.Column('id', sa.String(32), primary_key=True),
        sa.Column('system_id', sa.String(32), sa.ForeignKey('systems.id'), nullable=False, index=True),
        sa.Column('kind', sa.String(30), nullable=False),
        sa.Column('secret_name', sa.String(120), nullable=False),
        sa.Column('alias', sa.String(120), nullable=True),
        sa.Column('detail', sa.Text(), nullable=False, server_default=''),
        sa.Column('actor_email', sa.String(255), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('dismissed_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        'external_api_calls',
        sa.Column('id', sa.String(32), primary_key=True),
        sa.Column('system_id', sa.String(32), nullable=False),
        sa.Column('alias', sa.String(120), nullable=False),
        sa.Column('secret_name', sa.String(120), nullable=False, server_default=''),
        sa.Column('method', sa.String(10), nullable=False),
        sa.Column('path', sa.String(300), nullable=False),
        sa.Column('status', sa.Integer(), nullable=True),
        sa.Column('outcome', sa.String(30), nullable=False),
        sa.Column('request_bytes', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('response_bytes', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('duration_ms', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_ext_calls_system_created', 'external_api_calls', ['system_id', 'created_at'])


def downgrade() -> None:
    op.drop_index('ix_ext_calls_system_created', table_name='external_api_calls')
    op.drop_table('external_api_calls')
    op.drop_table('external_secret_notices')
    op.drop_index('uq_ext_grant_active_alias', table_name='external_secret_grants')
    op.drop_table('external_secret_grants')
    op.drop_table('external_secrets')
