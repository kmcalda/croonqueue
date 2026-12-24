from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx
from pydantic import BaseModel, Field

from .models import AiDjCapabilities, RoomSettings, RoomSnapshot

ADMIN_COOKIE = "croonqueue_admin"
STATE_COOKIE = "croonqueue_admin_state"
DEFAULT_ADMIN_LOGIN = "kmcalda"
DEFAULT_SESSION_TTL_SECONDS = 12 * 3600


class AdminAuthError(Exception):
    pass


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


class AdminAuth:
    @property
    def client_id(self) -> str:
        return os.environ.get("GITHUB_OAUTH_CLIENT_ID", "").strip()

    @property
    def client_secret(self) -> str:
        return os.environ.get("GITHUB_OAUTH_CLIENT_SECRET", "").strip()

    @property
    def session_secret(self) -> str:
        return os.environ.get("SUPER_ADMIN_SESSION_SECRET", "").strip()

    @property
    def allowed_login(self) -> str:
        return (
            os.environ.get("SUPER_ADMIN_GITHUB_LOGIN", "").strip()
            or DEFAULT_ADMIN_LOGIN
        ).lower()

    @property
    def allowed_github_id(self) -> str:
        return os.environ.get("SUPER_ADMIN_GITHUB_ID", "").strip()

    @property
    def session_ttl(self) -> int:
        raw = os.environ.get("SUPER_ADMIN_SESSION_TTL_HOURS", "").strip()
        try:
            hours = int(raw)
        except ValueError:
            hours = 0
        if hours <= 0:
            return DEFAULT_SESSION_TTL_SECONDS
        return hours * 3600

    @property
    def enabled(self) -> bool:
        return bool(self.client_id and self.client_secret and self.session_secret)

    def authorize_url(self, redirect_uri: str, state: str) -> str:
        params = {
            "client_id": self.client_id,
            "redirect_uri": redirect_uri,
            "scope": "read:user",
            "state": state,
            "allow_signup": "false",
        }
        return f"https://github.com/login/oauth/authorize?{urlencode(params)}"

    async def fetch_github_user(self, code: str, redirect_uri: str) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=10.0) as client:
            token_response = await client.post(
                "https://github.com/login/oauth/access_token",
                headers={"Accept": "application/json"},
                data={
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "code": code,
                    "redirect_uri": redirect_uri,
                },
            )
            if token_response.status_code >= 400:
                raise AdminAuthError("GitHub login failed")
            token_payload = token_response.json()
            token = str(token_payload.get("access_token") or "")
            if not token:
                raise AdminAuthError("GitHub did not return an access token")
            user_response = await client.get(
                "https://api.github.com/user",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                    "User-Agent": "CroonQueue",
                },
            )
            if user_response.status_code >= 400:
                raise AdminAuthError("Could not read GitHub account")
            user = user_response.json()
            if not isinstance(user, dict):
                raise AdminAuthError("Invalid GitHub account response")
            return user

    def is_super_admin(self, user: dict[str, Any]) -> bool:
        login = str(user.get("login") or "").strip().lower()
        if not login or login != self.allowed_login:
            return False
        required_id = self.allowed_github_id
        if required_id:
            user_id = str(user.get("id") or "").strip()
            if user_id != required_id:
                return False
        return True

    def create_session(self, user: dict[str, Any]) -> str:
        payload = {
            "login": str(user.get("login") or ""),
            "id": str(user.get("id") or ""),
            "exp": int(time.time()) + self.session_ttl,
        }
        encoded = _b64url_encode(
            json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        )
        signature = hmac.new(
            self.session_secret.encode("utf-8"),
            encoded.encode("ascii"),
            hashlib.sha256,
        ).digest()
        return f"{encoded}.{_b64url_encode(signature)}"

    def verify_session(self, token: str | None) -> dict[str, Any] | None:
        if not token or not self.session_secret:
            return None
        try:
            encoded, signature = token.split(".", 1)
            expected = hmac.new(
                self.session_secret.encode("utf-8"),
                encoded.encode("ascii"),
                hashlib.sha256,
            ).digest()
            actual = _b64url_decode(signature)
            if not hmac.compare_digest(expected, actual):
                return None
            payload = json.loads(_b64url_decode(encoded).decode("utf-8"))
        except Exception:
            return None
        if not isinstance(payload, dict):
            return None
        exp = payload.get("exp")
        if not isinstance(exp, (int, float)) or exp < time.time():
            return None
        login = str(payload.get("login") or "").strip().lower()
        if not login or login != self.allowed_login:
            return None
        required_id = self.allowed_github_id
        if required_id and str(payload.get("id") or "") != required_id:
            return None
        return payload

    @staticmethod
    def new_state() -> str:
        return secrets.token_urlsafe(24)


# ----------------------------------------------------------------- admin models
class AdminMe(BaseModel):
    enabled: bool = False
    authenticated: bool = False
    login: str | None = None
    github_id: str | None = None


class AdminIdentity(BaseModel):
    login: str
    github_id: str | None = None


class AdminTotals(BaseModel):
    rooms: int = 0
    guests: int = 0
    queued_songs: int = 0
    hosts_connected: int = 0
    tvs_connected: int = 0
    guest_connections: int = 0


class AdminRoomSummary(BaseModel):
    code: str
    created_at: float
    phase: str
    playback: str
    now_playing_title: str | None = None
    now_playing_singer: str | None = None
    queue_count: int = 0
    guest_count: int = 0
    max_guests: int = 20
    muted: bool = False
    host_login_enabled: bool = True
    tv_connected: bool = False
    host_connected: bool = False
    tv_connections: int = 0
    host_connections: int = 0
    guest_connections: int = 0
    settings: RoomSettings = Field(default_factory=RoomSettings)


class AdminOverview(BaseModel):
    admin: AdminIdentity
    totals: AdminTotals = Field(default_factory=AdminTotals)
    rooms: list[AdminRoomSummary] = Field(default_factory=list)


class AdminConnections(BaseModel):
    tv: int = 0
    host: int = 0
    guest: int = 0


class AdminGuest(BaseModel):
    id: str
    name: str
    queued: int = 0
    singing: bool = False
    connected: bool = False


class AdminRoomDetail(BaseModel):
    code: str
    created_at: float
    host_pin: str
    join_url: str
    host_url: str
    connected: bool = False
    tv_connected: bool = False
    host_connected: bool = False
    connections: AdminConnections = Field(default_factory=AdminConnections)
    guests: list[AdminGuest] = Field(default_factory=list)
    room: RoomSnapshot
    ai_dj_available: bool = False
    ai_dj_capabilities: AiDjCapabilities | None = None
