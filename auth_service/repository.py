import uuid
from typing import Optional, Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from auth_service.models import Role, User


class AuthRepository:
    def __init__(self, session: Session):
        self.s = session

    def get(self, user_id: uuid.UUID) -> Optional[User]:
        return self.s.get(User, user_id)

    def by_login(self, login: str) -> Optional[User]:
        return self.s.scalar(select(User).where(func.lower(User.login) == login.lower()))

    def by_email(self, email: str) -> Optional[User]:
        return self.s.scalar(select(User).where(func.lower(User.email) == email.lower()))

    def get_many(self, ids: Sequence[uuid.UUID]) -> list[User]:
        if not ids:
            return []
        return list(self.s.scalars(select(User).where(User.id.in_(list(ids)))))

    def list_users(self, role: Optional[str] = None, only_active: bool = False) -> list[User]:
        q = select(User).order_by(User.full_name)
        if role:
            q = q.where(User.role == role)
        if only_active:
            q = q.where(User.is_active.is_(True))
        return list(self.s.scalars(q))

    def roles(self) -> list[Role]:
        return list(self.s.scalars(select(Role).order_by(Role.code)))

    def role(self, code: str) -> Optional[Role]:
        return self.s.get(Role, code)

    def add(self, obj) -> None:
        self.s.add(obj)
