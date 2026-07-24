from math import ceil
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db import get_session
from app.models import FileRecord
from app.schemas import (
    CalculateRequest,
    CalculateResponse,
    DigitCounts,
    FileDigitStats,
    FileItem,
    FileListResponse,
)
from app.stats import count_digits_in_file, merge_counts

router = APIRouter(prefix="/api/files", tags=["files"])


@router.get("", response_model=FileListResponse)
async def list_files(
    page: int = Query(1, ge=1),
    page_size: int | None = Query(None, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> FileListResponse:
    size = page_size or settings.page_size
    total = await session.scalar(select(func.count()).select_from(FileRecord)) or 0
    total_pages = max(1, ceil(total / size)) if total else 1
    page = min(page, total_pages)

    result = await session.scalars(
        select(FileRecord)
        .order_by(FileRecord.downloaded_at.desc(), FileRecord.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    )
    items = [
        FileItem(
            id=row.id,
            name=row.name,
            downloaded_at=row.downloaded_at.isoformat(),
        )
        for row in result.all()
    ]
    return FileListResponse(
        items=items,
        page=page,
        page_size=size,
        total=total,
        total_pages=total_pages,
    )


@router.post("/calculate", response_model=CalculateResponse)
async def calculate(
    body: CalculateRequest,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> CalculateResponse:
    records = await _resolve_records(body, session, settings)
    if not records:
        raise HTTPException(status_code=400, detail="Не выбрано ни одного файла")

    per_file: list[FileDigitStats] = []
    counts_list = []
    for record in records:
        path = Path(record.path)
        if not path.exists():
            raise HTTPException(
                status_code=404,
                detail=f"Файл не найден на диске: {record.name}",
            )
        counts = count_digits_in_file(path)
        counts_list.append(counts)
        per_file.append(FileDigitStats(name=record.name, counts=counts))

    return CalculateResponse(
        total=DigitCounts(counts=merge_counts(counts_list)),
        files=per_file,
        selected_count=len(records),
    )


async def _resolve_records(
    body: CalculateRequest,
    session: AsyncSession,
    settings: Settings,
) -> list[FileRecord]:
    if body.mode == "all":
        result = await session.scalars(
            select(FileRecord).order_by(
                FileRecord.downloaded_at.desc(),
                FileRecord.id.desc(),
            )
        )
        return list(result.all())

    if body.mode == "page":
        page = body.page or 1
        size = body.page_size or settings.page_size
        result = await session.scalars(
            select(FileRecord)
            .order_by(FileRecord.downloaded_at.desc(), FileRecord.id.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
        return list(result.all())

    if not body.ids:
        return []
    result = await session.scalars(
        select(FileRecord)
        .where(FileRecord.id.in_(body.ids))
        .order_by(FileRecord.downloaded_at.desc(), FileRecord.id.desc())
    )
    return list(result.all())
