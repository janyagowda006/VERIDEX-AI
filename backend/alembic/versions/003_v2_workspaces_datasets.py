"""Add V2 workspaces, workspace_members, dataset_registry, and investigations.workspace_id (A4.3)

Revision ID: 003_v2_workspaces_datasets
Revises: 002_reconcile_schema_drift
Create Date: 2026-12-27 23:48:00.000000

Forward-only migration introducing workspace isolation & dataset registry tables:
- workspaces (core_tables_enabled defaults to false)
- workspace_members (unique per workspace_id + user_id)
- dataset_registry (unique table_name mapped to workspace_id + owner_id)
- investigations.workspace_id (nullable FK; legacy rows remain quarantined as NULL)
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '003_v2_workspaces_datasets'
down_revision: Union[str, None] = '002_reconcile_schema_drift'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create workspace and dataset registry schema."""
    # 1. Workspaces table
    op.create_table(
        'workspaces',
        sa.Column('workspace_id', sa.String(length=36), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('owner_id', sa.String(length=36), nullable=False),
        sa.Column('core_tables_enabled', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['owner_id'], ['users.user_id']),
        sa.PrimaryKeyConstraint('workspace_id'),
    )
    op.create_index(op.f('ix_workspaces_workspace_id'), 'workspaces', ['workspace_id'], unique=False)
    op.create_index(op.f('ix_workspaces_owner_id'), 'workspaces', ['owner_id'], unique=False)

    # 2. Workspace members table (REQ-TEN-02)
    op.create_table(
        'workspace_members',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('workspace_id', sa.String(length=36), nullable=False),
        sa.Column('user_id', sa.String(length=36), nullable=False),
        sa.Column('role', sa.String(length=32), nullable=False, server_default='MEMBER'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.workspace_id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.user_id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('workspace_id', 'user_id', name='uq_workspace_members_workspace_user'),
    )
    op.create_index(op.f('ix_workspace_members_id'), 'workspace_members', ['id'], unique=False)
    op.create_index(op.f('ix_workspace_members_workspace_id'), 'workspace_members', ['workspace_id'], unique=False)
    op.create_index(op.f('ix_workspace_members_user_id'), 'workspace_members', ['user_id'], unique=False)
    op.create_index(op.f('ix_workspace_members_role'), 'workspace_members', ['role'], unique=False)

    # 3. Dataset registry table
    op.create_table(
        'dataset_registry',
        sa.Column('dataset_id', sa.String(length=36), nullable=False),
        sa.Column('workspace_id', sa.String(length=36), nullable=False),
        sa.Column('owner_id', sa.String(length=36), nullable=False),
        sa.Column('table_name', sa.String(length=64), nullable=False),
        sa.Column('filename', sa.String(length=255), nullable=False),
        sa.Column('sheet_name', sa.String(length=128), nullable=True),
        sa.Column('format', sa.String(length=16), nullable=False),
        sa.Column('row_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('column_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('columns_json', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.workspace_id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['owner_id'], ['users.user_id']),
        sa.PrimaryKeyConstraint('dataset_id'),
        sa.UniqueConstraint('table_name'),
    )
    op.create_index(op.f('ix_dataset_registry_dataset_id'), 'dataset_registry', ['dataset_id'], unique=False)
    op.create_index(op.f('ix_dataset_registry_workspace_id'), 'dataset_registry', ['workspace_id'], unique=False)
    op.create_index(op.f('ix_dataset_registry_owner_id'), 'dataset_registry', ['owner_id'], unique=False)
    op.create_index(op.f('ix_dataset_registry_table_name'), 'dataset_registry', ['table_name'], unique=True)
    op.create_index(op.f('ix_dataset_registry_created_at'), 'dataset_registry', ['created_at'], unique=False)

    # 4. Nullable investigations.workspace_id FK (legacy rows quarantined as NULL)
    with op.batch_alter_table('investigations', schema=None) as batch_op:
        batch_op.add_column(sa.Column('workspace_id', sa.String(length=36), nullable=True))
        batch_op.create_foreign_key(
            'fk_investigations_workspace_id_workspaces',
            'workspaces',
            ['workspace_id'],
            ['workspace_id'],
            ondelete='SET NULL',
        )
        batch_op.create_index(
            op.f('ix_investigations_workspace_id'),
            ['workspace_id'],
            unique=False,
        )


def downgrade() -> None:
    """Revert workspace and dataset registry schema."""
    with op.batch_alter_table('investigations', schema=None) as batch_op:
        batch_op.drop_index(op.f('ix_investigations_workspace_id'))
        batch_op.drop_constraint('fk_investigations_workspace_id_workspaces', type_='foreignkey')
        batch_op.drop_column('workspace_id')

    op.drop_index(op.f('ix_dataset_registry_created_at'), table_name='dataset_registry')
    op.drop_index(op.f('ix_dataset_registry_table_name'), table_name='dataset_registry')
    op.drop_index(op.f('ix_dataset_registry_owner_id'), table_name='dataset_registry')
    op.drop_index(op.f('ix_dataset_registry_workspace_id'), table_name='dataset_registry')
    op.drop_index(op.f('ix_dataset_registry_dataset_id'), table_name='dataset_registry')
    op.drop_table('dataset_registry')

    op.drop_index(op.f('ix_workspace_members_role'), table_name='workspace_members')
    op.drop_index(op.f('ix_workspace_members_user_id'), table_name='workspace_members')
    op.drop_index(op.f('ix_workspace_members_workspace_id'), table_name='workspace_members')
    op.drop_index(op.f('ix_workspace_members_id'), table_name='workspace_members')
    op.drop_table('workspace_members')

    op.drop_index(op.f('ix_workspaces_owner_id'), table_name='workspaces')
    op.drop_index(op.f('ix_workspaces_workspace_id'), table_name='workspaces')
    op.drop_table('workspaces')
