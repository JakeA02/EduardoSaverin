"""Kalshi RSA-PSS request signing. Same payload as kalshi/sign.ts."""

from __future__ import annotations

import base64
import time
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

from kalshi_wx.config import (
    KALSHI_API_KEY_ID,
    KALSHI_PRIVATE_KEY,
    KALSHI_PRIVATE_KEY_PATH,
    ROOT,
)

_cached_pem: bytes | None = None


def _normalize_pem(raw: str) -> bytes:
    text = raw.strip().replace("\\n", "\n")
    if "BEGIN" not in text:
        raise ValueError("KALSHI_PRIVATE_KEY does not look like a PEM key")
    return text.encode("utf-8")


def default_key_path() -> Path:
    return ROOT / "rsa.txt"


def load_private_key_pem() -> bytes:
    """Inline PEM, KALSHI_PRIVATE_KEY_PATH, or repo-root rsa.txt — same as kalshi/keys.ts."""
    global _cached_pem
    if _cached_pem is not None:
        return _cached_pem

    inline = (KALSHI_PRIVATE_KEY or "").strip()
    if inline:
        _cached_pem = _normalize_pem(inline)
        return _cached_pem

    key_path = Path(KALSHI_PRIVATE_KEY_PATH).expanduser() if KALSHI_PRIVATE_KEY_PATH else default_key_path()
    if not key_path.is_file():
        raise ValueError(
            f"Kalshi private key not found at {key_path}. "
            "Set KALSHI_PRIVATE_KEY or KALSHI_PRIVATE_KEY_PATH (demo keys from demo.kalshi.co)."
        )
    _cached_pem = key_path.read_bytes()
    return _cached_pem


def credentials_present() -> bool:
    if not (KALSHI_API_KEY_ID or "").strip():
        return False
    try:
        load_private_key_pem()
    except ValueError:
        return False
    return True


def signing_path(base_url: str, path: str) -> str:
    """Sign /trade-api/v2/... with no query string and no hostname."""
    from urllib.parse import urlparse

    rel = path.split("?", 1)[0]
    rel = rel if rel.startswith("/") else f"/{rel}"
    prefix = urlparse(base_url).path.rstrip("/")
    if rel.startswith(prefix):
        return rel
    return f"{prefix}{rel}"


def sign_request(private_key_pem: bytes, timestamp_ms: str, method: str, path: str) -> str:
    """RSA-PSS SHA-256, salt = digest length. Matches kalshi/sign.ts RSA_PSS_SALTLEN_DIGEST."""
    message = f"{timestamp_ms}{method.upper()}{path.split('?', 1)[0]}"
    key = serialization.load_pem_private_key(private_key_pem, password=None)
    signature = key.sign(
        message.encode("utf-8"),
        padding.PSS(
            mgf=padding.MGF1(hashes.SHA256()),
            salt_length=padding.PSS.DIGEST_LENGTH,
        ),
        hashes.SHA256(),
    )
    return base64.b64encode(signature).decode("utf-8")


def auth_headers(
    method: str,
    full_path: str,
    *,
    api_key_id: str | None = None,
    timestamp_ms: str | None = None,
) -> dict[str, str]:
    key_id = (api_key_id or KALSHI_API_KEY_ID or "").strip()
    if not key_id:
        raise ValueError("KALSHI_API_KEY_ID is not set")
    ts = timestamp_ms or str(int(time.time() * 1000))
    pem = load_private_key_pem()
    return {
        "KALSHI-ACCESS-KEY": key_id,
        "KALSHI-ACCESS-TIMESTAMP": ts,
        "KALSHI-ACCESS-SIGNATURE": sign_request(pem, ts, method, full_path),
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
