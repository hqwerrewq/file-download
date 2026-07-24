from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any

import httpx

logger = logging.getLogger(__name__)

MAX_AUTO_WAIT_SECONDS = 120
MAX_RETRY_ATTEMPTS = 40

OK_CACHE_SECONDS = 60.0
_WAIT_IN_DETAIL = re.compile(
    r"\s*(Блокировка будет снята через[^.]*\.?|"
    r"Разблокировка примерно через[^.]*\.?|"
    r"\(Retry-After:\s*\d+s\))",
    re.IGNORECASE,
)


def strip_wait_from_detail(detail: str | None) -> str | None:
    if not detail:
        return detail
    cleaned = _WAIT_IN_DETAIL.sub("", detail).strip(" .")
    return cleaned or None


class ExternalApiError(Exception):
    def __init__(
            self,
            message: str,
            status_code: int | None = None,
            retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


class AccessCheck:
    def __init__(
            self,
            *,
            ok: bool,
            blocked: bool = False,
            throttled: bool = False,
            detail: str | None = None,
            retry_after_seconds: float | None = None,
    ) -> None:
        self.ok = ok
        self.blocked = blocked
        self.throttled = throttled
        self.detail = detail
        self.retry_after_seconds = retry_after_seconds


class ExternalFilesClient:
    def __init__(
            self,
            base_url: str,
            candidate_id: str,
            client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.candidate_id = candidate_id
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=60.0)
        self._access_cache: AccessCheck | None = None
        self._access_cache_until: float = 0.0

    @property
    def headers(self) -> dict[str, str]:
        return {"X-Candidate-Id": self.candidate_id}

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def get_names(self) -> list[str]:
        data = await self._request("GET", "/api/files/names")
        return list(data.get("file_names", []))

    async def download(self, file_names: list[str]) -> bytes:
        if not file_names:
            raise ValueError("file_names must not be empty")
        if len(file_names) > 3:
            raise ValueError("at most 3 files per download request")
        return await self._request_bytes(
            "POST",
            "/api/files/download",
            json={"file_names": file_names},
        )

    async def mark_downloaded(self, file_names: list[str]) -> dict[str, Any]:
        return await self._request(
            "POST",
            "/api/files/downloaded",
            json={"file_names": file_names},
        )

    def remember_access(self, check: AccessCheck) -> None:
        """Store access result without probing (e.g. after a download 403)."""
        self._store_access_cache(check)

    async def check_access(self, *, force: bool = False) -> AccessCheck:
        """Probe GET /api/files/names once; cached while ban/ok window lasts."""
        now = time.monotonic()
        if (
                not force
                and self._access_cache is not None
                and now < self._access_cache_until
        ):
            cached = self._access_cache
            remaining = max(self._access_cache_until - now, 0.0)
            if cached.retry_after_seconds is not None:
                return AccessCheck(
                    ok=cached.ok,
                    blocked=cached.blocked,
                    throttled=cached.throttled,
                    detail=cached.detail,
                    retry_after_seconds=remaining,
                )
            return cached

        url = f"{self.base_url}/api/files/names"
        try:
            response = await self._client.request("GET", url, headers=self.headers)
        except httpx.HTTPError as exc:
            check = AccessCheck(ok=False, detail=f"Нет связи с внешним API: {exc}")
            self._store_access_cache(check, ttl=15.0)
            return check

        detail = self._detail(response)
        retry_after = self._retry_after_seconds(response)

        if response.status_code == 403:
            check = AccessCheck(
                ok=False,
                blocked=True,
                detail=strip_wait_from_detail(detail) or "Доступ временно заблокирован",
                retry_after_seconds=retry_after,
            )
        elif response.status_code == 429:
            check = AccessCheck(
                ok=False,
                throttled=True,
                detail=strip_wait_from_detail(detail) or "Слишком частые запросы",
                retry_after_seconds=retry_after,
            )
        elif response.status_code >= 400:
            check = AccessCheck(
                ok=False,
                detail=detail or f"HTTP {response.status_code}",
                retry_after_seconds=(
                    retry_after if response.status_code in (403, 429) else None
                ),
            )
        else:
            check = AccessCheck(ok=True, detail="Доступ к внешнему API есть")

        self._store_access_cache(check)
        return check

    def _store_access_cache(
            self,
            check: AccessCheck,
            ttl: float | None = None,
    ) -> None:
        if ttl is None:
            if check.blocked or check.throttled:
                ttl = max(check.retry_after_seconds or 30.0, 5.0)
            elif check.ok:
                ttl = OK_CACHE_SECONDS
            else:
                ttl = 15.0
        self._access_cache = check
        self._access_cache_until = time.monotonic() + ttl

    async def _request(
            self,
            method: str,
            path: str,
            *,
            json: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        response = await self._send(method, path, json=json)
        if response.status_code == 204 or not response.content:
            return {}
        return response.json()

    async def _request_bytes(
            self,
            method: str,
            path: str,
            *,
            json: dict[str, Any] | None = None,
    ) -> bytes:
        response = await self._send(method, path, json=json)
        return response.content

    async def _send(
            self,
            method: str,
            path: str,
            *,
            json: dict[str, Any] | None = None,
            max_attempts: int = MAX_RETRY_ATTEMPTS,
    ) -> httpx.Response:
        url = f"{self.base_url}{path}"
        for attempt in range(1, max_attempts + 1):
            try:
                response = await self._client.request(
                    method,
                    url,
                    headers=self.headers,
                    json=json,
                )
            except httpx.RequestError as exc:
                raise ExternalApiError(
                    f"Ошибка соединения с внешним API: {exc}"
                ) from exc
            if response.status_code in (429, 403):
                retry_after = self._retry_after_seconds(response)
                detail = self._detail(response)
                if response.status_code == 403 and retry_after > MAX_AUTO_WAIT_SECONDS:
                    raise ExternalApiError(
                        f"{detail} (Retry-After: {int(retry_after)}s)",
                        status_code=403,
                        retry_after=retry_after,
                    )
                logger.warning(
                    "External API %s %s -> %s (attempt %s), waiting %ss: %s",
                    method,
                    path,
                    response.status_code,
                    attempt,
                    retry_after,
                    detail,
                )
                await asyncio.sleep(retry_after)
                continue

            if response.status_code >= 400:
                raise ExternalApiError(
                    self._detail(response) or f"HTTP {response.status_code}",
                    status_code=response.status_code,
                )
            return response

        raise ExternalApiError("Превышено количество попыток повторного запроса из-за ограничения частоты запросов")

    @staticmethod
    def _retry_after_seconds(response: httpx.Response) -> float:
        raw = response.headers.get("Retry-After", "5")
        try:
            return max(float(raw), 1.0)
        except ValueError:
            return 5.0

    @staticmethod
    def _detail(response: httpx.Response) -> str:
        try:
            payload = response.json()
            if isinstance(payload, dict) and "detail" in payload:
                return str(payload["detail"])
        except Exception:
            pass
        return response.text[:500]
