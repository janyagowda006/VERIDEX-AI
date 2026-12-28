from pydantic import BaseModel, Field
from typing import List, Optional


class DataSourceUploadResponse(BaseModel):
    """
    Response schema for dynamic dataset file upload (CSV / Excel).
    Aligned with Contract C5 (includes both row_count and column_count).
    """
    dataset_id: str
    filename: str
    format: str
    table_name: str
    columns: List[str]
    row_count: int
    column_count: int = 0
    sheet_name: Optional[str] = None
    workspace_id: Optional[str] = None
    status: str = "loaded"
    message: Optional[str] = None
    sheets: List["DataSourceUploadResponse"] = Field(default_factory=list)


class DatasetSummary(BaseModel):
    """
    Workspace-scoped persistent dataset metadata record (Contract C5).
    """
    dataset_id: str
    workspace_id: str
    owner_id: str
    table_name: str
    filename: str
    sheet_name: Optional[str] = None
    format: str
    row_count: int
    column_count: int
    columns: List[str] = Field(default_factory=list)
    created_at: Optional[str] = None


DataSourceUploadResponse.model_rebuild()
