from datetime import datetime, timezone
import uuid

from sqlalchemy import Column, DateTime, ForeignKey, Integer, JSON, String
from sqlalchemy.orm import relationship

from app.models.business_data import Base


def utcnow():
    return datetime.now(timezone.utc)


def generate_uuid():
    return str(uuid.uuid4())


class DatasetRegistry(Base):
    """
    Authoritative server-side registry mapping uploaded analytical tables to owner and workspace.
    A table's 'uploaded_*' prefix alone NEVER grants authorization.
    """
    __tablename__ = "dataset_registry"

    dataset_id = Column(String(36), primary_key=True, default=generate_uuid, index=True)
    workspace_id = Column(
        String(36),
        ForeignKey("workspaces.workspace_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    owner_id = Column(String(36), ForeignKey("users.user_id"), nullable=False, index=True)
    table_name = Column(String(64), nullable=False, unique=True, index=True)
    filename = Column(String(255), nullable=False)
    sheet_name = Column(String(128), nullable=True)
    format = Column(String(16), nullable=False)
    row_count = Column(Integer, nullable=False, default=0)
    column_count = Column(Integer, nullable=False, default=0)
    columns_json = Column(JSON, nullable=False, default=list)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)

    workspace = relationship("Workspace", back_populates="datasets")
    owner = relationship("User", foreign_keys=[owner_id])
