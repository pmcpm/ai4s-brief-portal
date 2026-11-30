from __future__ import annotations

import base64
import hmac
import json
import secrets
import time

from fastapi import Cookie, Header, HTTPException, Request, Response

from .config import settings
from .passwords import verify_password


def _sign(payload: str) -> str:
    import hashlib
    return hmac.new(settings.session_secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


def create_session(username: str) -> tuple[str, str]:
    csrf = secrets.token_urlsafe(24)
    raw = json.dumps({"u": username, "exp": int(time.time()) + 8 * 3600, "csrf": csrf}, separators=(",", ":"))
    payload = base64.urlsafe_b64encode(raw.encode()).decode()
    return f"{payload}.{_sign(payload)}", csrf


def parse_session(value: str | None) -> dict | None:
    if not value or "." not in value:
        return None
    payload, signature = value.rsplit(".", 1)
    if not hmac.compare_digest(signature, _sign(payload)):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(payload).decode())
        return data if data["exp"] >= time.time() else None
    except Exception:
        return None


def require_admin(
    request: Request,
    portal_session: str | None = Cookie(default=None),
    x_csrf_token: str | None = Header(default=None),
) -> dict:
    session = parse_session(portal_session)
    if not session or session.get("u") != settings.admin_username:
        raise HTTPException(401, "请先登录")
    if request.method not in {"GET", "HEAD", "OPTIONS"} and not hmac.compare_digest(
        str(session.get("csrf", "")), str(x_csrf_token or "")
    ):
        raise HTTPException(403, "CSRF 校验失败")
    return session


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie("portal_session", token, httponly=True, samesite="strict", secure=False, max_age=8 * 3600)
