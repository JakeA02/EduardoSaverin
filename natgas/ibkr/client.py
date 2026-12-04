"""HTTP client for the IBKR Client Portal Gateway.

Individual IBKR accounts cannot use OAuth. The Java gateway holds the SSO
session; this client is a thin REST wrapper. Localhost is the laptop gateway.
A remote URL (Fly) is how GitHub Actions places paper tickets.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urljoin, urlparse

import requests
import urllib3

from natgas.config import IBKR_BASE_URL, IBKR_GATEWAY_TOKEN

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

API_PREFIX = "/v1/api"
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class IbkrError(RuntimeError):
    """Gateway unreachable, rejected the call, or returned a brokerage error."""


def gateway_host(base_url: str | None = None) -> str:
    return (urlparse(base_url or IBKR_BASE_URL).hostname or "").lower()


def gateway_is_local(base_url: str | None = None) -> bool:
    return gateway_host(base_url) in _LOCAL_HOSTS


class GatewayClient:
    """Thin wrapper around CPGW REST. Session cookies persist on this instance."""

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = 20.0,
        *,
        token: str | None = None,
    ) -> None:
        self.base_url = (base_url or IBKR_BASE_URL).rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()
        local = gateway_is_local(self.base_url)
        self.session.verify = not local
        self.session.headers.update({"Accept": "application/json"})
        bearer = token if token is not None else IBKR_GATEWAY_TOKEN
        if bearer:
            self.session.headers["Authorization"] = f"Bearer {bearer}"
        elif not local:
            raise IbkrError(
                "IBKR_GATEWAY_TOKEN is required for a remote Client Portal Gateway. "
                "Set it as a GitHub Actions secret and on the Fly proxy."
            )

    def url(self, path: str) -> str:
        path = path if path.startswith("/") else f"/{path}"
        if not path.startswith(API_PREFIX):
            path = f"{API_PREFIX}{path}"
        return urljoin(self.base_url + "/", path.lstrip("/"))

    def get(self, path: str, params: dict | None = None) -> Any:
        return self._request("GET", path, params=params)

    def post(self, path: str, payload: dict | list | None = None, params: dict | None = None) -> Any:
        return self._request("POST", path, payload=payload, params=params)

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        payload: dict | list | None = None,
    ) -> Any:
        try:
            response = self.session.request(
                method,
                self.url(path),
                params=params,
                json=payload,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            where = self.base_url
            hint = (
                "Start the Client Portal Gateway and log in at https://localhost:5000 "
                "with the paper username."
                if gateway_is_local(self.base_url)
                else (
                    "The always-on gateway is unreachable. Check Fly (`ibkr_gateway/`) "
                    "and that IBKR_BASE_URL / IBKR_GATEWAY_TOKEN match."
                )
            )
            raise IbkrError(f"Client Portal Gateway not reachable at {where}. {hint}") from exc
        if response.status_code >= 400:
            body = (response.text or "")[:500]
            raise IbkrError(f"IBKR {method} {path} → {response.status_code}: {body}")
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise IbkrError(f"IBKR {method} {path} returned non-JSON") from exc
