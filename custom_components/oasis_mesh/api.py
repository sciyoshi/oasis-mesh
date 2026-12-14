"""Oasis RainMaker client. Never include request or response content in errors."""

import asyncio
import time
from collections.abc import Callable

import aiohttp

from .models import RawRecord

BASE = "https://0sb7eb48mj.execute-api.us-east-1.amazonaws.com/dev/v1"


class CloudError(Exception):
    """Service or network unavailable."""


class AuthError(CloudError):
    """Sign-in or authorization rejected."""


class Account:
    def __init__(
        self,
        session: aiohttp.ClientSession,
        email: str,
        refresh: str | None = None,
        on_refresh: Callable[[str], None] | None = None,
    ) -> None:
        self.session = session
        self.email = email
        self.refresh = refresh
        self._on_refresh = on_refresh
        self._tokens: list[str] = []
        self._expires = 0.0
        self._lock = asyncio.Lock()

    async def _request(
        self, method: str, path: str, data: object = None, token: str | None = None
    ) -> object:
        headers = {"Authorization": token} if token is not None and token != "" else {}
        try:
            async with asyncio.timeout(12):
                async with self.session.request(
                    method,
                    BASE + path,
                    json=data,
                    headers=headers,
                    allow_redirects=False,
                ) as response:
                    if response.status in (401, 403) or (
                        path == "/login2" and response.status == 400
                    ):
                        raise AuthError
                    if not 200 <= response.status < 300:
                        raise CloudError
                    if response.status == 204:
                        return {}
                    return await response.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError, OSError):
            raise CloudError from None

    async def login(self, password: str | None = None) -> None:
        if password is not None and password != "":
            auth = {"password": password}
        elif self.refresh is not None and self.refresh != "":
            auth = {"refreshtoken": self.refresh}
        else:
            raise AuthError
        result = await self._request(
            "POST", "/login2", {"user_name": self.email, **auth}
        )
        if not isinstance(result, dict):
            raise CloudError
        tokens = [
            result[k]
            for k in ("accesstoken", "access_token", "idtoken", "id_token")
            if isinstance(result.get(k), str) and result[k]
        ]
        updated = (
            result.get("refreshtoken") or result.get("refresh_token") or self.refresh
        )
        if not tokens or not isinstance(updated, str) or not updated:
            raise AuthError
        if self._on_refresh and self.refresh != updated:
            self._on_refresh(updated)
        self.refresh = updated
        self._tokens = [prefix + t for t in tokens for prefix in ("", "Bearer ")]
        self._expires = time.monotonic() + int(result.get("expires_in") or 3600) - 90

    async def _call(self, method: str, path: str, data: object = None) -> object:
        async with self._lock:
            if time.monotonic() >= self._expires:
                await self.login()
            for token in self._tokens:
                try:
                    result = await self._request(method, path, data, token)
                except AuthError:
                    continue
                self._tokens = [token]
                return result
            self._expires = 0
            raise AuthError

    @staticmethod
    def _records(result: object, key: str) -> list[RawRecord]:
        records = result.get(key) if isinstance(result, dict) else None
        if not isinstance(records, list) or not all(
            isinstance(r, dict) for r in records
        ):
            raise CloudError
        return records

    async def groups(self) -> list[RawRecord]:
        result = await self._call(
            "GET", "/user/node_group?node_list=true&sub_groups=true"
        )
        return self._records(result, "groups")

    async def nodes(self) -> list[RawRecord]:
        result = await self._call("GET", "/user/nodes?node_details=true")
        return self._records(result, "node_details")

    async def write(
        self, node: str, device: str, params: dict[str, int | bool]
    ) -> None:
        result = await self._call(
            "PUT",
            "/user/nodes/params",
            [{"node_id": node, "payload": {device: params}}],
        )
        for item in result if isinstance(result, list) else [result]:
            if isinstance(item, dict) and str(item.get("status", "")).lower() in (
                "error",
                "failure",
                "failed",
                "fail",
            ):
                raise CloudError
