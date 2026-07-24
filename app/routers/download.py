from fastapi import APIRouter, Request

from app.external import strip_wait_from_detail
from app.downloader import DownloadService
from app.schemas import AccessStatus, DownloadStatus

router = APIRouter(prefix="/api/download", tags=["download"])


def _service(request: Request) -> DownloadService:
    return request.app.state.download_service


@router.post("/start", response_model=DownloadStatus)
async def start_download(request: Request) -> DownloadStatus:
    job = await _service(request).start()
    return _to_status(job)


@router.get("/status", response_model=DownloadStatus)
async def download_status(request: Request) -> DownloadStatus:
    job = await _service(request).get_status()
    return _to_status(job)


@router.get("/access", response_model=AccessStatus)
async def download_access(
    request: Request,
    refresh: bool = False,
) -> AccessStatus:
    check = await request.app.state.external_client.check_access(force=refresh)
    human = _human_retry(check.retry_after_seconds)
    detail = strip_wait_from_detail(check.detail) or check.detail
    if check.blocked and human:
        detail = f"{detail or 'Доступ заблокирован'}. Блокировка будет снята через {human}."
    elif check.throttled and human:
        detail = f"{detail or 'Слишком частые запросы'}. Повторите через {human}."

    return AccessStatus(
        ok=check.ok,
        blocked=check.blocked,
        throttled=check.throttled,
        detail=detail,
        retry_after_seconds=check.retry_after_seconds,
        retry_after_human=human,
    )


def _human_retry(seconds: float | None) -> str | None:
    if seconds is None:
        return None
    total = max(int(seconds), 0)
    minutes, secs = divmod(total, 60)
    if minutes >= 60:
        hours, minutes = divmod(minutes, 60)
        return f"{hours} ч {minutes} мин"
    if minutes > 0:
        return f"{minutes} мин {secs} сек"
    return f"{secs} сек"


def _to_status(job) -> DownloadStatus:
    message = None
    if job.status == "running":
        if job.phase == "fetching_names":
            message = (
                f"получено {job.names_received} названий файлов, "
                f"запрашиваю следующую порцию"
            )
        else:
            message = (
                f"получено {job.names_received} названий файлов, "
                f"скачиваю / скачано {job.downloaded_count} из {job.names_received}"
            )
    elif job.status == "completed":
        message = (
            f"готово: получено {job.names_received} названий, "
            f"скачано {job.downloaded_count}"
        )
    elif job.status == "failed":
        message = "Скачивание остановлено"
    elif job.status == "idle":
        message = "Нажмите «Скачать данные», чтобы начать."

    return DownloadStatus(
        status=job.status,
        phase=job.phase,
        started_at_nsk=job.started_at_nsk,
        names_received=job.names_received,
        downloaded_count=job.downloaded_count,
        error_message=job.error_message,
        message=message,
    )
