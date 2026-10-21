from typing import Any

from strawberry.permission import BasePermission
from strawberry.types import Info

from app.gateway.context import actor
from app.shared.enums import UserRole
from app.shared.security import ROLE_NAMES, require_role


class IsAuthenticated(BasePermission):
    message = "Требуется вход в систему"

    def has_permission(self, source: Any, info: Info, **kwargs: Any) -> bool:
        actor(info)
        return True


def has_role(*roles: UserRole) -> type[BasePermission]:
    action = "выполнение операции (" + ", ".join(ROLE_NAMES[r] for r in roles) + ")"

    class HasRole(BasePermission):
        message = "Недостаточно прав"

        def has_permission(self, source: Any, info: Info, **kwargs: Any) -> bool:
            require_role(actor(info), *roles, action=action)
            return True

    HasRole.__name__ = HasRole.__qualname__ = "HasRole_" + "_".join(r.value for r in roles)
    return HasRole


R = UserRole
AUTHENTICATED = [IsAuthenticated]
ADMIN_ONLY = [has_role(R.ADMIN)]

OPERATION_ROLES: dict[str, tuple[UserRole, ...]] = {
    "recordIndicatorValue": (R.ANALYST, R.ADMIN),
    "loadPeriodFacts": (R.ANALYST,),
    "closeReportingPeriod": (R.ANALYST,),
    "createRateProposal": (R.RATE_MANAGER,),
    "reviseRateProposal": (R.RATE_MANAGER,),
    "runForecastAnalysis": (R.RATE_MANAGER, R.ANALYST),
    "submitRateProposal": (R.RATE_MANAGER,),
    "decideRateProposal": (R.ALCO_MEMBER,),
    "createMonitoringRule": (R.RISK_MANAGER,),
    "acknowledgeAlert": (R.RISK_MANAGER,),
    "runRetrospectiveAnalysis": (R.ANALYST,),
    "registerUser": (R.ADMIN,),
    "setUserActive": (R.ADMIN,),
    "users": (R.ADMIN,),
}


def allowed(operation: str) -> list[type[BasePermission]]:
    return [has_role(*OPERATION_ROLES[operation])]
