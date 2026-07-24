from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.config import get_settings
from app.db import init_db
from app.downloader import DownloadService
from app.external import ExternalFilesClient
from app.routers import download, files

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    await init_db()
    client = ExternalFilesClient(
        base_url=settings.external_api_base_url,
        candidate_id=settings.candidate_id,
    )
    app.state.external_client = client
    download_service = DownloadService(client, settings)
    await download_service.recover_stale_job()
    app.state.download_service = download_service
    yield
    await client.aclose()


def create_app() -> FastAPI:
    app = FastAPI(
        title="File Download Service",
        description="Скачивание каталога и статистика по цифрам",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
    app.include_router(download.router)
    app.include_router(files.router)

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request):
        return templates.TemplateResponse(
            request,
            "index.html",
            {"active": "download"},
        )

    @app.get("/files", response_class=HTMLResponse)
    async def files_page(request: Request):
        return templates.TemplateResponse(
            request,
            "files.html",
            {"active": "files"},
        )

    return app


app = create_app()
