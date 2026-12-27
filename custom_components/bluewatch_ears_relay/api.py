"""Small client for the BlueWatch ear API."""

from __future__ import annotations

import time
from typing import Any

from aiohttp import ClientConnectorCertificateError, ClientError, ClientSession, ClientTimeout
from yarl import URL

from .const import PROTOCOL_VERSION, SOFTWARE

TIMEOUT = ClientTimeout(total=15)


class EarError(Exception):
    """BlueWatch could not be reached or gave an unexpected answer."""


class EarAuthError(EarError):
    """BlueWatch does not know this token."""


class EarPausedError(EarError):
    """The ear is paused in BlueWatch."""


class EarCertificateError(EarError):
    """BlueWatch's HTTPS certificate is not trusted, for example self-signed."""


class EarNotBlueWatchError(EarError):
    """Something answered, but it is not a BlueWatch with the ear API."""


def normalize_url(value: str) -> str:
    """Turn what was typed into scheme://host[:port][/path]. Raises ValueError."""
    value = value.strip()
    if "://" not in value:
        value = "http://" + value
    url = URL(value)
    if url.scheme not in ("http", "https") or not url.host or url.user or url.password:
        raise ValueError("not a usable address")
    return str(url.origin()) + url.raw_path.rstrip("/")


def without_path(url: str) -> str:
    """The same address without its path."""
    return str(URL(url).origin())


class EarClient:
    """Talks to one BlueWatch with one ear token."""

    def __init__(self, session: ClientSession, url: str, token: str) -> None:
        self._session = session
        self._url = url
        self._headers = {"Authorization": f"Bearer {token}"}

    async def hello(self) -> dict[str, Any]:
        """Check the address and token. Returns BlueWatch's answer."""
        data = await self._request("GET", "/api/ears/v1/hello")
        if not isinstance(data.get("ear"), dict) or "id" not in data["ear"]:
            raise EarNotBlueWatchError("no ear in the answer")
        if data.get("protocol") != PROTOCOL_VERSION:
            raise EarNotBlueWatchError(f"unsupported ear protocol {data.get('protocol')}")
        return data

    async def heard(self, items: list[dict[str, Any]]) -> tuple[int, int]:
        """Deliver observations. Returns how many BlueWatch accepted and skipped."""
        data = await self._request(
            "POST",
            "/api/ears/v1/heard",
            {"v": PROTOCOL_VERSION, "sent": time.time(), "software": SOFTWARE, "heard": items},
        )
        return int(data.get("taken", 0)), int(data.get("skipped", 0))

    async def _request(self, method: str, path: str, body: Any = None) -> dict[str, Any]:
        try:
            # No redirects: the token must only ever go to the configured address.
            async with self._session.request(
                method, self._url + path, json=body, headers=self._headers,
                timeout=TIMEOUT, allow_redirects=False,
            ) as response:
                status = response.status
                try:
                    data = await response.json(content_type=None)
                except ValueError:
                    data = None
        except ClientConnectorCertificateError as err:
            raise EarCertificateError(f"certificate not trusted: {err}") from err
        except (ClientError, TimeoutError, OSError) as err:
            raise EarError(f"cannot reach BlueWatch: {err or type(err).__name__}") from err
        detail = data.get("error") if isinstance(data, dict) else None
        if status == 401:
            raise EarAuthError(detail or "token refused")
        if status == 403:
            raise EarPausedError(detail or "ear paused")
        if status in (429,) or status >= 500:
            raise EarError(f"HTTP {status}: {detail}")
        if status != 200 or not isinstance(data, dict):
            raise EarNotBlueWatchError(f"unexpected answer (HTTP {status}): {detail}")
        return data
