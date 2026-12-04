"""Tradovate Trade API client. Demo host only unless explicitly allowed."""

from __future__ import annotations

import time
import uuid
from typing import Any

import requests

from natgas.config import (
    TRADOVATE_ALLOW_LIVE,
    TRADOVATE_APP_ID,
    TRADOVATE_APP_VERSION,
    TRADOVATE_BASE_URL,
    TRADOVATE_CID,
    TRADOVATE_DEVICE_ID,
    TRADOVATE_PASSWORD,
    TRADOVATE_SEC,
    TRADOVATE_USER,
)

DEMO_HOST_MARK = "demo.tradovateapi.com"
# Public sample app from NinjaTrader docs — demo only.
DEMO_SAMPLE_CID = "8"
DEMO_SAMPLE_SEC = "f03741b6-f634-48d6-9308-c8fb871150c2"


class TradovateError(RuntimeError):
    """Missing creds, refused live host, or Tradovate returned an error."""


def is_demo_host(base_url: str | None = None) -> bool:
    return DEMO_HOST_MARK in (base_url or TRADOVATE_BASE_URL).lower()


class TradovateClient:
    def __init__(
        self,
        *,
        user: str | None = None,
        password: str | None = None,
        base_url: str | None = None,
        cid: str | None = None,
        sec: str | None = None,
        device_id: str | None = None,
        timeout: float = 20.0,
        allow_live: bool | None = None,
    ) -> None:
        self.user = (user if user is not None else TRADOVATE_USER).strip()
        self.password = password if password is not None else TRADOVATE_PASSWORD
        self.base_url = (base_url or TRADOVATE_BASE_URL).rstrip("/")
        self.timeout = timeout
        demo = is_demo_host(self.base_url)
        live_ok = TRADOVATE_ALLOW_LIVE if allow_live is None else allow_live
        if not demo and not live_ok:
            raise TradovateError(
                f"Refusing Tradovate host {self.base_url} — not demo. "
                "Default is https://demo.tradovateapi.com/v1"
            )
        if not self.user or not self.password:
            raise TradovateError(
                "TRADOVATE_USER and TRADOVATE_PASSWORD are required. "
                "Use the demo login (often DEMO…) from NinjaTrader/Tradovate, not live."
            )
        self.cid = (cid if cid is not None else TRADOVATE_CID) or (
            DEMO_SAMPLE_CID if demo else ""
        )
        self.sec = (sec if sec is not None else TRADOVATE_SEC) or (
            DEMO_SAMPLE_SEC if demo else ""
        )
        if not self.cid or not self.sec:
            raise TradovateError("TRADOVATE_CID and TRADOVATE_SEC are required for live.")
        self.device_id = (device_id if device_id is not None else TRADOVATE_DEVICE_ID) or str(
            uuid.uuid5(uuid.NAMESPACE_DNS, f"eduardo-saverin-{self.user}")
        )
        self.session = requests.Session()
        self.session.headers.update({"Accept": "application/json"})
        self.access_token: str | None = None
        self.auth: dict | None = None

    def login(self, *, force: bool = False) -> dict:
        if self.access_token and self.auth and not force:
            return self.auth
        payload = {
            "name": self.user,
            "password": self.password,
            "appId": TRADOVATE_APP_ID,
            "appVersion": TRADOVATE_APP_VERSION,
            "cid": int(self.cid) if str(self.cid).isdigit() else self.cid,
            "sec": self.sec,
            "deviceId": self.device_id,
        }
        data = self._post("/auth/accesstokenrequest", payload, auth=False)
        if isinstance(data, dict) and data.get("p-ticket"):
            wait = float(data.get("p-time") or 1)
            time.sleep(min(wait, 10))
            payload["p-ticket"] = data["p-ticket"]
            data = self._post("/auth/accesstokenrequest", payload, auth=False)
        if not isinstance(data, dict) or not data.get("accessToken"):
            err = (data or {}).get("errorText") or (data or {}).get("error") or data
            raise TradovateError(f"Tradovate login failed: {err}")
        self.access_token = str(data["accessToken"])
        self.auth = data
        self.session.headers["Authorization"] = f"Bearer {self.access_token}"
        return data

    def get(self, path: str, params: dict | None = None) -> Any:
        self._ensure_token()
        return self._request("GET", path, params=params)

    def post(self, path: str, payload: dict | None = None) -> Any:
        self._ensure_token()
        return self._post(path, payload, auth=True)

    def _ensure_token(self) -> None:
        if not self.access_token:
            self.login()

    def _post(self, path: str, payload: dict | None, *, auth: bool) -> Any:
        return self._request("POST", path, payload=payload, auth=auth)

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        payload: dict | None = None,
        auth: bool = True,
    ) -> Any:
        if auth:
            self._ensure_token()
        url = self.base_url + (path if path.startswith("/") else f"/{path}")
        try:
            response = self.session.request(
                method,
                url,
                params=params,
                json=payload,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise TradovateError(f"Tradovate {method} {path} failed: {exc}") from exc
        if response.status_code >= 400:
            body = (response.text or "")[:500]
            raise TradovateError(f"Tradovate {method} {path} → {response.status_code}: {body}")
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise TradovateError(f"Tradovate {method} {path} returned non-JSON") from exc
