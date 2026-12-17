"""Async HTTP client over the ReportMate REST API (`/api/v1/*`)."""

from __future__ import annotations

from typing import Any

import httpx

from . import __version__
from .config import Config


class ReportMateClient:
    def __init__(self, config: Config) -> None:
        self._http = httpx.AsyncClient(
            base_url=config.api_url,
            headers={
                **config.auth_header(),
                "Accept": "application/json",
                "User-Agent": f"reportmate-mcp/{__version__}",
            },
            timeout=30.0,
        )

    async def _send(
        self, method: str, path: str, params: dict[str, Any] | None, body: Any = None
    ) -> httpx.Response:
        resp = await self._http.request(method, path, params=params, json=body)
        if resp.is_error:
            # The API's own message says which value or scope was wrong.
            raise RuntimeError(
                f"{method} {path} failed with {resp.status_code}: {resp.text[:500]}"
            )
        return resp

    async def request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json: Any = None,
    ) -> Any:
        resp = await self._send(method, path, params, json)
        return resp.json() if resp.content else {}

    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        return await self.request("GET", path, params)

    async def get_text(self, path: str, params: dict[str, Any] | None = None) -> str:
        return (await self._send("GET", path, params)).text

    async def aclose(self) -> None:
        await self._http.aclose()
