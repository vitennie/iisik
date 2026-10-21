from datetime import datetime, timedelta, timezone

import jwt

from auth_service.config import AuthSettings

ALGORITHM = "HS256"


class TokenError(Exception):
    pass


def issue(settings: AuthSettings, user_id: str, login: str, role: str, session_id: str) -> tuple[str, datetime]:
    now = datetime.now(timezone.utc)
    expires = now + timedelta(seconds=settings.access_token_ttl)
    claims = {
        "iss": settings.jwt_issuer,
        "sub": user_id,
        "sid": session_id,
        "login": login,
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int(expires.timestamp()),
    }
    return jwt.encode(claims, settings.jwt_secret, algorithm=ALGORITHM), expires


def decode(settings: AuthSettings, token: str) -> dict:
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM], issuer=settings.jwt_issuer,
                          options={"require": ["exp", "iat", "sub", "sid"]})
    except jwt.ExpiredSignatureError:
        raise TokenError("Срок действия токена истек: выполните вход заново")
    except jwt.InvalidTokenError:
        raise TokenError("Недействительный токен доступа")
