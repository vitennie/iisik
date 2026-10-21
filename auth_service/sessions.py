import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional


@dataclass(frozen=True)
class SessionInfo:
    session_id: str
    user_id: str
    login: str
    role: str
    created_at: str
    last_seen_at: str
    ip: str
    user_agent: str
    ttl: int


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class SessionStore:
    def __init__(self, redis, session_ttl: int):
        self.r = redis
        self.ttl = session_ttl

    @staticmethod
    def _key(sid: str) -> str:
        return f"session:{sid}"

    @staticmethod
    def _user_key(user_id: str) -> str:
        return f"user_sessions:{user_id}"

    def create(self, user_id: str, login: str, role: str, ip: str = "", user_agent: str = "") -> SessionInfo:
        sid = secrets.token_urlsafe(24)
        now = _now()
        data = {"user_id": user_id, "login": login, "role": role, "created_at": now, "last_seen_at": now,
                "ip": ip or "", "user_agent": (user_agent or "")[:200]}
        pipe = self.r.pipeline()
        pipe.hset(self._key(sid), mapping=data)
        pipe.expire(self._key(sid), self.ttl)
        pipe.sadd(self._user_key(user_id), sid)
        pipe.execute()
        return SessionInfo(session_id=sid, ttl=self.ttl, **data)

    def get(self, sid: str) -> Optional[SessionInfo]:
        data = self.r.hgetall(self._key(sid))
        if not data:
            return None
        return SessionInfo(session_id=sid, ttl=max(int(self.r.ttl(self._key(sid))), 0), **data)

    def touch(self, sid: str) -> None:
        pipe = self.r.pipeline()
        pipe.hset(self._key(sid), "last_seen_at", _now())
        pipe.expire(self._key(sid), self.ttl)
        pipe.execute()

    def delete(self, sid: str) -> bool:
        data = self.r.hgetall(self._key(sid))
        if not data:
            return False
        pipe = self.r.pipeline()
        pipe.delete(self._key(sid))
        pipe.srem(self._user_key(data["user_id"]), sid)
        pipe.execute()
        return True

    def list_for_user(self, user_id: str) -> list[SessionInfo]:
        result = []
        for sid in sorted(self.r.smembers(self._user_key(user_id))):
            info = self.get(sid)
            if info is None:
                self.r.srem(self._user_key(user_id), sid)
            else:
                result.append(info)
        return sorted(result, key=lambda s: s.created_at)

    def delete_all_for_user(self, user_id: str) -> int:
        sids = list(self.r.smembers(self._user_key(user_id)))
        pipe = self.r.pipeline()
        for sid in sids:
            pipe.delete(self._key(sid))
        pipe.delete(self._user_key(user_id))
        results = pipe.execute()
        return sum(int(x) for x in results[:len(sids)])

    def failed_attempts(self, login: str) -> int:
        return int(self.r.get(f"login_fail:{login}") or 0)

    def register_failure(self, login: str, lockout_seconds: int) -> int:
        key = f"login_fail:{login}"
        pipe = self.r.pipeline()
        pipe.incr(key)
        pipe.expire(key, lockout_seconds)
        count, _ = pipe.execute()
        return int(count)

    def lockout_left(self, login: str) -> int:
        return max(int(self.r.ttl(f"login_fail:{login}")), 0)

    def reset_failures(self, login: str) -> None:
        self.r.delete(f"login_fail:{login}")
