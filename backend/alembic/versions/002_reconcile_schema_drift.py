"""Reconcile ORM schema drift (A4.1)

Revision ID: 002_reconcile_schema_drift
Revises: 001_initial_schema
Create Date: 2026-12-27 22:50:00.000000

Reconciles confirmed drift between 001_initial_schema and SQLAlchemy ORM models:
1. Creates missing investigation_audit_logs table and its ORM-declared indexes.
2. Backfills NULL investigations.review_status values to 'PENDING' and enforces NOT NULL.
3. Adds missing ORM-declared indexes:
   - ix_investigation_reviews_reviewed_at
   - ix_investigation_turns_created_at
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '002_reconcile_schema_drift'
down_revision: Union[str, None] = '001_initial_schema'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Apply forward schema-drift reconciliation."""
    # 1. Create missing investigation_audit_logs table
    op.create_table(
        'investigation_audit_logs',
        sa.Column('audit_id', sa.String(length=36), nullable=False),
        sa.Column('investigation_id', sa.String(length=36), nullable=False),
        sa.Column('event_type', sa.String(length=64), nullable=False),
        sa.Column('review_status', sa.String(length=32), nullable=True),
        sa.Column('reviewer_notes', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('event_metadata_json', sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(
            ['investigation_id'],
            ['investigations.investigation_id'],
            ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('audit_id'),
    )
    op.create_index(
        op.f('ix_investigation_audit_logs_audit_id'),
        'investigation_audit_logs',
        ['audit_id'],
        unique=False,
    )
    op.create_index(
        op.f('ix_investigation_audit_logs_investigation_id'),
        'investigation_audit_logs',
        ['investigation_id'],
        unique=False,
    )
    op.create_index(
        op.f('ix_investigation_audit_logs_event_type'),
        'investigation_audit_logs',
        ['event_type'],
        unique=False,
    )
    op.create_index(
        op.f('ix_investigation_audit_logs_created_at'),
        'investigation_audit_logs',
        ['created_at'],
        unique=False,
    )

    # 2. Backfill NULL investigations.review_status to 'PENDING' before enforcing NOT NULL
    investigations_table = sa.table(
        'investigations',
        sa.column('review_status', sa.String(length=32)),
    )
    op.execute(
        investigations_table.update()
        .where(investigations_table.c.review_status.is_(None))
        .values(review_status='PENDING')
    )
    with op.batch_alter_table('investigations', schema=None) as batch_op:
        batch_op.alter_column(
            'review_status',
            existing_type=sa.String(length=32),
            existing_server_default=sa.text("'PENDING'"),
            server_default=sa.text("'PENDING'"),
            nullable=False,
        )

    # 3. Add missing ORM-declared indexes
    op.create_index(
        op.f('ix_investigation_reviews_reviewed_at'),
        'investigation_reviews',
        ['reviewed_at'],
        unique=False,
    )
    op.create_index(
        op.f('ix_investigation_turns_created_at'),
        'investigation_turns',
        ['created_at'],
        unique=False,
    )


def downgrade() -> None:
    """Revert schema-drift reconciliation."""
    op.drop_index(
        op.f('ix_investigation_turns_created_at'),
        table_name='investigation_turns',
    )
    op.drop_index(
        op.f('ix_investigation_reviews_reviewed_at'),
        table_name='investigation_reviews',
    )

    with op.batch_alter_table('investigations', schema=None) as batch_op:
        batch_op.alter_column(
            'review_status',
            existing_type=sa.String(length=32),
            existing_server_default=sa.text("'PENDING'"),
            server_default=sa.text("'PENDING'"),
            nullable=True,
        )

    op.drop_index(
        op.f('ix_investigation_audit_logs_created_at'),
        table_name='investigation_audit_logs',
    )
    op.drop_index(
        op.f('ix_investigation_audit_logs_event_type'),
        table_name='investigation_audit_logs',
    )
    op.drop_index(
        op.f('ix_investigation_audit_logs_investigation_id'),
        table_name='investigation_audit_logs',
    )
    op.drop_index(
        op.f('ix_investigation_audit_logs_audit_id'),
        table_name='investigation_audit_logs',
    )
    op.drop_table('investigation_audit_logs')
