from datetime import datetime, timezone
import uuid

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import relationship

from app.models.business_data import Base


def utcnow():
    return datetime.now(timezone.utc)


def generate_uuid():
    return str(uuid.uuid4())


class Workspace(Base):
    """
    SQLAlchemy ORM model for logical workspaces isolating investigations and datasets.
    core_tables_enabled defaults to False so shared core tables require explicit server authorization.
    """
    __tablename__ = "workspaces"

    workspace_id = Column(String(36), primary_key=True, default=generate_uuid, index=True)
    name = Column(String(255), nullable=False)
    owner_id = Column(String(36), ForeignKey("users.user_id"), nullable=False, index=True)
    core_tables_enabled = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    owner = relationship("User", foreign_keys=[owner_id])
    members = relationship("WorkspaceMember", back_populates="workspace", cascade="all, delete-orphan")
    datasets = relationship("DatasetRegistry", back_populates="workspace", cascade="all, delete-orphan")


class WorkspaceMember(Base):
    """
    SQLAlchemy ORM model for workspace membership and role (OWNER, ADMIN, MEMBER).
    """
    __tablename__ = "workspace_members"
    __table_args__ = (
        UniqueConstraint("workspace_id", "user_id", name="uq_workspace_members_workspace_user"),
    )

    id = Column(String(36), primary_key=True, default=generate_uuid, index=True)
    workspace_id = Column(
        String(36),
        ForeignKey("workspaces.workspace_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = Column(
        String(36),
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role = Column(String(32), nullable=False, default="MEMBER", index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    workspace = relationship("Workspace", back_populates="members")
    user = relationship("User", foreign_keys=[user_id])
