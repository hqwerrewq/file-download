from __future__ import annotations

import asyncio
import io
import logging
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db import SessionLocal
from app.external import AccessCheck, ExternalApiError, ExternalFilesClient, strip_wait_from_detail
from app.models import DownloadJob, FileRecord

logger = logging.getLogger(__name__)
NSK = ZoneInfo("Asia/Novosibirsk")


class DownloadService:
    def __init__(self, client: ExternalFilesClient, settings: Settings | None = None) -> None:
        self.client = client
        self.settings = settings or get_settings()
        self._task: asyncio.Task | None = None
        self._lock = asyncio.Lock()

    @property
    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def recover_stale_job(self) -> None:
        """If process restarted while status was running, clear it so UI stops polling."""
        async with SessionLocal() as session:
            job = await self._get_or_create_job(session)
            if job.status == "running" and not self.is_running:
                job.status = "failed"
                job.phase = "error"
                job.error_message = "Скачивание прервано (сервер был перезапущен)"
                await session.commit()

    async def start(self) -> DownloadJob:
        async with self._lock:
            if self.is_running:
                async with SessionLocal() as session:
                    return await self._get_or_create_job(session)

            async with SessionLocal() as session:
                job = await self._get_or_create_job(session)
                job.status = "running"
                job.phase = "fetching_names"
                job.started_at_nsk = datetime.now(NSK).strftime("%Y-%m-%d %H:%M:%S %Z")
                job.names_received = 0
                job.downloaded_count = 0
                job.error_message = None
                await session.commit()
                await session.refresh(job)
                job_id = job.id

            self._task = asyncio.create_task(self._run(job_id), name="download-catalog")
            async with SessionLocal() as session:
                return await self._get_or_create_job(session)

    async def get_status(self) -> DownloadJob:
        async with SessionLocal() as session:
            return await self._get_or_create_job(session)

    async def _run(self, job_id: int) -> None:
        try:
            while True:
                await self._update_job(job_id, phase="fetching_names")
                names = await self.client.get_names()
                await self._pace()
                if not names:
                    await self._update_job(
                        job_id,
                        status="completed",
                        phase="done",
                    )
                    logger.info("Catalog download completed")
                    return

                async with SessionLocal() as session:
                    job = await session.get(DownloadJob, job_id)
                    if job is None:
                        return
                    job.names_received += len(names)
                    job.phase = "downloading"
                    await session.commit()

                for chunk in _chunks(names, 3):
                    await self._download_chunk(job_id, chunk)
                    await self._pace()

        except asyncio.CancelledError:
            await self._update_job(
                job_id,
                status="failed",
                phase="error",
                error_message="Download cancelled",
            )
            raise
        except ExternalApiError as exc:
            logger.error("External API error during download: %s", exc)
            if exc.status_code in (403, 429):
                self.client.remember_access(
                    AccessCheck(
                        ok=False,
                        blocked=exc.status_code == 403,
                        throttled=exc.status_code == 429,
                        detail=strip_wait_from_detail(str(exc)) or str(exc),
                        retry_after_seconds=exc.retry_after,
                    )
                )
            await self._update_job(
                job_id,
                status="failed",
                phase="error",
                error_message=str(exc),
            )
        except Exception as exc:
            logger.exception("Unexpected download error")
            await self._update_job(
                job_id,
                status="failed",
                phase="error",
                error_message=str(exc),
            )

    async def _download_chunk(self, job_id: int, file_names: list[str]) -> None:
        zip_bytes = await self.client.download(file_names)
        await self._pace()
        saved = self._extract_zip(zip_bytes)

        async with SessionLocal() as session:
            now = datetime.now(timezone.utc)
            for name, path in saved.items():
                existing = await session.scalar(
                    select(FileRecord).where(FileRecord.name == name)
                )
                if existing:
                    existing.path = str(path)
                    existing.downloaded_at = now
                else:
                    session.add(
                        FileRecord(name=name, path=str(path), downloaded_at=now)
                    )

            job = await session.get(DownloadJob, job_id)
            if job is not None:
                job.downloaded_count += len(saved)
                job.phase = "downloading"
            await session.commit()

        await self.client.mark_downloaded(file_names)

    async def _pace(self) -> None:
        delay = self.settings.request_delay_seconds
        if delay > 0:
            await asyncio.sleep(delay)

    def _extract_zip(self, zip_bytes: bytes) -> dict[str, Path]:
        saved: dict[str, Path] = {}
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                name = Path(info.filename).name
                if not name:
                    continue
                target = self.settings.files_dir / name
                with archive.open(info) as src, open(target, "wb") as dst:
                    dst.write(src.read())
                saved[name] = target
        return saved

    @staticmethod
    async def _update_job(
            job_id: int,
        *,
        status: str | None = None,
        phase: str | None = None,
        error_message: str | None = None,
    ) -> None:
        async with SessionLocal() as session:
            job = await session.get(DownloadJob, job_id)
            if job is None:
                return
            if status is not None:
                job.status = status
            if phase is not None:
                job.phase = phase
            if error_message is not None:
                job.error_message = error_message
            await session.commit()

    @staticmethod
    async def _get_or_create_job(session: AsyncSession) -> DownloadJob:
        job = await session.scalar(
            select(DownloadJob).order_by(DownloadJob.id.desc()).limit(1)
        )
        if job is None:
            job = DownloadJob(status="idle", phase="idle")
            session.add(job)
            await session.commit()
            await session.refresh(job)
        return job


def _chunks(items: list[str], size: int) -> list[list[str]]:
    return [items[i : i + size] for i in range(0, len(items), size)]
