"""Login admin: password da variabile d'ambiente + cookie firmato HMAC (solo stdlib)."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time

from fastapi import Request

COOKIE = "tcp_admin"
DURATA = 12 * 3600  # una giornata di torneo


class NeedLogin(Exception):
    pass


def _sign(secret: str, payload: str) -> str:
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


def make_token(secret: str, now: float | None = None) -> str:
    expires = int((now or time.time()) + DURATA)
    payload = f"{expires}.{secrets.token_hex(8)}"
    return f"{payload}.{_sign(secret, payload)}"


def check_token(secret: str, token: str | None, now: float | None = None) -> bool:
    if not token:
        return False
    try:
        expires, nonce, sig = token.split(".")
        payload = f"{expires}.{nonce}"
        if not hmac.compare_digest(sig, _sign(secret, payload)):
            return False
        return int(expires) > (now or time.time())
    except ValueError:
        return False


def check_password(expected: str, given: str) -> bool:
    return hmac.compare_digest(expected.encode(), (given or "").encode())


def is_admin(request: Request) -> bool:
    return check_token(request.app.state.settings.secret_key, request.cookies.get(COOKIE))


def require_admin(request: Request) -> None:
    """Dipendenza FastAPI per le pagine protette."""
    if not is_admin(request):
        raise NeedLogin()
