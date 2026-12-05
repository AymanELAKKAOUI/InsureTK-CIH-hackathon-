"""Shared HTTP plumbing for every external call: OAuth2 token cache, logging with phone redaction.

Every external call goes through backend/app/clients/* (section 11).
"""
from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass

import httpx

from app.config import TOKEN_REFRESH_MARGIN_SECONDS

log = logging.getLogger("insuretk.clients")

_PHONE_RE = re.compile(r"\b(2126|2127|2125)(\d{4})(\d{4})\b")


def redact(text: str) -> str:
    """212661234567 -> 2126XXXX4567 (section 11)."""
    return _PHONE_RE.sub(lambda m: f"{m.group(1)}XXXX{m.group(3)}", str(text))


def redact_phone(phone: str) -> str:
    p = (phone or "").strip()
    return f"{p[:4]}XXXX{p[-4:]}" if len(p) >= 8 else "XXXX"


class ApiError(Exception):
    def __init__(self, service: str, status: int, code: str, message: str, body=None):
        super().__init__(f"{service} {status} {code}: {message}")
        self.service, self.status, self.code, self.message, self.body = service, status, code, message, body


@dataclass
class _Token:
    value: str
    expires_at: float


class TokenCache:
    """OAuth2 client-credentials tokens, cached per (token_url, scope), refreshed 5 minutes early."""

    def __init__(self) -> None:
        self._tokens: dict[tuple[str, str], _Token] = {}
        self._lock = threading.Lock()

    def get(self, http: httpx.Client, token_url: str, client_id: str, client_secret: str, scope: str) -> str:
        key = (token_url, scope)
        with self._lock:
            tok = self._tokens.get(key)
            if tok and time.time() < tok.expires_at - TOKEN_REFRESH_MARGIN_SECONDS:
                return tok.value
            r = http.post(
                token_url,
                data={"grant_type": "client_credentials", "client_id": client_id,
                      "client_secret": client_secret, "scope": scope},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            r.raise_for_status()
            body = r.json()
            self._tokens[key] = _Token(body["access_token"], time.time() + int(body.get("expires_in", 3600)))
            log.info("oauth2 token refreshed for scope=%s", scope[:40])
            return body["access_token"]

    def clear(self) -> None:
        with self._lock:
            self._tokens.clear()


def log_call(service: str, method: str, path: str, status: int, ref: str | None = None) -> None:
    log.info("%s %s %s -> %s%s", service, method, redact(path), status, f" ref={ref}" if ref else "")
