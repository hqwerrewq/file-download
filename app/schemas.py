from typing import Literal

from pydantic import BaseModel, Field


class DownloadStatus(BaseModel):
    status: str
    phase: str
    started_at_nsk: str | None = None
    names_received: int = 0
    downloaded_count: int = 0
    error_message: str | None = None
    message: str | None = None


class AccessStatus(BaseModel):
    ok: bool
    blocked: bool = False
    throttled: bool = False
    detail: str | None = None
    retry_after_seconds: float | None = None
    retry_after_human: str | None = None


class FileItem(BaseModel):
    id: int
    name: str
    downloaded_at: str


class FileListResponse(BaseModel):
    items: list[FileItem]
    page: int
    page_size: int
    total: int
    total_pages: int


class CalculateRequest(BaseModel):
    mode: Literal["ids", "page", "all"] = "ids"
    ids: list[int] = Field(default_factory=list)
    page: int | None = None
    page_size: int | None = None


class DigitCounts(BaseModel):
    counts: dict[str, int]


class FileDigitStats(BaseModel):
    name: str
    counts: dict[str, int]


class CalculateResponse(BaseModel):
    total: DigitCounts
    files: list[FileDigitStats]
    selected_count: int
