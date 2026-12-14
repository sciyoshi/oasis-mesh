"""Oasis RainMaker client. Never include request or response content in errors."""

import asyncio
import time

import aiohttp

BASE = "https://0sb7eb48mj.execute-api.us-east-1.amazonaws.com/dev/v1"


class CloudError(Exception):
    """Service or network unavailable."""


class AuthError(CloudError):
    """Sign-in or authorization rejected."""


class Account:
    def __init__(self, session, email, refresh=None, on_refresh=None):
        self.session = session
        self.email = email
        self.refresh = refresh
        self._on_refresh = on_refresh
        self._tokens = []
        self._expires = 0
        self._lock = asyncio.Lock()

    async def _request(self, method, path, data=None, token=None):
        headers = {"Authorization": token} if token else {}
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

    async def login(self, password=None):
        if not password and not self.refresh:
            raise AuthError
        auth = {"password": password} if password else {"refreshtoken": self.refresh}
        result = await self._request(
            "POST", "/login2", {"user_name": self.email, **auth}
        )
        if not isinstance(result, dict):
            raise CloudError
        tokens = [
            result[k]
            for k in ("accesstoken", "access_token", "idtoken", "id_token")
            if result.get(k)
        ]
        updated = (
            result.get("refreshtoken") or result.get("refresh_token") or self.refresh
        )
        if not tokens or not updated:
            raise AuthError
        if self._on_refresh and self.refresh != updated:
            self._on_refresh(updated)
        self.refresh = updated
        self._tokens = [prefix + t for t in tokens for prefix in ("", "Bearer ")]
        self._expires = time.monotonic() + int(result.get("expires_in") or 3600) - 90

    async def _call(self, method, path, data=None):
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

    async def groups(self):
        result = await self._call(
            "GET", "/user/node_group?node_list=true&sub_groups=true"
        )
        if not isinstance(result, dict) or not isinstance(result.get("groups"), list):
            raise CloudError
        return result["groups"]

    async def nodes(self):
        result = await self._call("GET", "/user/nodes?node_details=true")
        if not isinstance(result, dict) or not isinstance(
            result.get("node_details"), list
        ):
            raise CloudError
        return result["node_details"]

    async def write(self, node, device, params):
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
