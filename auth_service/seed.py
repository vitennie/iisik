import uuid
from datetime import datetime, timezone

from auth_service.db import AuthDatabase
from auth_service.models import Role, User
from auth_service.passwords import hash_password
from auth_service.repository import AuthRepository

NAMESPACE = uuid.UUID("6f1c9c2a-3b7e-4d1a-9e0f-2a5b8c7d4e11")
DEMO_PASSWORD = "Demo2026!"

ROLES = [
    ("ADMIN", "Администратор", "Регистрация и блокировка пользователей, просмотр сессий"),
    ("RATE_MANAGER", "Специалист по процентной политике", "Подготовка предложений об изменении ставок"),
    ("ANALYST", "Финансовый аналитик", "Загрузка данных, закрытие периодов, анализ влияния"),
    ("ALCO_MEMBER", "Член КУАП", "Рассмотрение предложений и принятие решений"),
    ("RISK_MANAGER", "Риск-менеджер", "Правила мониторинга и работа с сигналами"),
]

USERS = [
    ("admin", "Ковалев Андрей Сергеевич", "a.kovalev@bank.example", "ADMIN", "Управление информационных технологий", True),
    ("rate_manager", "Мельник Ольга Викторовна", "o.melnik@bank.example", "RATE_MANAGER", "Казначейство", True),
    ("analyst", "Савицкий Дмитрий Олегович", "d.savitsky@bank.example", "ANALYST", "Финансово-экономическое управление", True),
    ("alco_chair", "Жукова Ирина Николаевна", "i.zhukova@bank.example", "ALCO_MEMBER", "Правление (председатель КУАП)", True),
    ("alco_member", "Бондарев Павел Игоревич", "p.bondarev@bank.example", "ALCO_MEMBER", "Правление", True),
    ("risk_manager", "Лис Наталья Александровна", "n.lis@bank.example", "RISK_MANAGER", "Управление рисков", True),
    ("rate_manager_old", "Ярошевич Артем Петрович", "a.yaroshevich@bank.example", "RATE_MANAGER", "Управление розничного бизнеса", False),
]


def user_id(key: str) -> uuid.UUID:
    return uuid.uuid5(NAMESPACE, f"user:{key}")


def seed(db: AuthDatabase, iterations: int) -> None:
    with db.session() as s:
        repo = AuthRepository(s)
        if not repo.roles():
            for code, name, description in ROLES:
                repo.add(Role(code=code, name=name, description=description))
            s.flush()
        if repo.list_users():
            return
        for key, name, email, role, dep, active in USERS:
            repo.add(User(id=user_id(key), login=key, password_hash=hash_password(DEMO_PASSWORD, iterations),
                          full_name=name, email=email, role=role, department=dep, is_active=active,
                          created_at=datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)))
