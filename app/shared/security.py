import uuid
from dataclasses import dataclass
from typing import Optional

from app.shared.enums import UserRole
from app.shared.errors import ForbiddenError
from app.shared.ids import stable_id

ROLE_NAMES = {
    UserRole.ADMIN: "администратор",
    UserRole.RATE_MANAGER: "специалист по процентной политике",
    UserRole.ANALYST: "финансовый аналитик",
    UserRole.ALCO_MEMBER: "член КУАП",
    UserRole.RISK_MANAGER: "риск-менеджер",
}


@dataclass(frozen=True)
class Actor:
    user_id: uuid.UUID
    role: Optional[UserRole]
    full_name: str
    is_system: bool = False
    session_id: Optional[str] = None

    @property
    def is_admin(self) -> bool:
        return self.is_system or self.role == UserRole.ADMIN


SYSTEM_ACTOR = Actor(user_id=stable_id("user:system"), role=None, full_name="Система", is_system=True)


def require_role(actor: Actor, *roles: UserRole, action: str = "выполнение операции") -> None:
    if actor.is_system or actor.role in roles:
        return
    allowed = ", ".join(ROLE_NAMES[r] for r in roles)
    raise ForbiddenError(f"Недостаточно прав на {action}: требуется роль {allowed}",
                         required_roles=[r.value for r in roles],
                         actual_role=actor.role.value if actor.role else None)
