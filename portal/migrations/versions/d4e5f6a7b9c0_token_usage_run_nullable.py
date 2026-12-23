"""`token_usage.run_id` passa a aceitar nulo (pentest A-17).

A exclusão definitiva de um sistema apaga as conversas dele (sessões, execuções e eventos) e
mantém o uso de tokens como histórico de custo, sem a execução que o gerou.

Revision ID: d4e5f6a7b9c0
Revises: c3d4e5f6a7b9
Create Date: 2026-12-23 18:00:00.000000

"""
import sqlalchemy as sa
from alembic import op

revision = 'd4e5f6a7b9c0'
down_revision = 'c3d4e5f6a7b9'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column('token_usage', 'run_id', existing_type=sa.String(length=32), nullable=True)


def downgrade() -> None:
    # só volta se nenhum sistema foi excluído depois da migração
    op.alter_column('token_usage', 'run_id', existing_type=sa.String(length=32), nullable=False)
