import uuid
from typing import Optional

from app.shared.errors import ValidationError

_NAMESPACE = uuid.UUID("6f1c9c2a-3b7e-4d1a-9e0f-2a5b8c7d4e11")


def stable_id(key: str) -> uuid.UUID:
    return uuid.uuid5(_NAMESPACE, key)


def user_id(key: str) -> uuid.UUID:
    return stable_id(f"user:{key}")


def parse_id(value, field: str = "id") -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise ValidationError(f"Некорректный идентификатор в поле {field}: {value!r}", field=field)


def parse_optional_id(value, field: str = "id") -> Optional[uuid.UUID]:
    return None if value is None else parse_id(value, field)
