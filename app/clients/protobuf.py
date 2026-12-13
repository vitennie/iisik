"""Map domain values to fields of the generated protobuf messages."""

from collections.abc import Sequence
from dataclasses import MISSING, fields, is_dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import Enum
from functools import cache
from typing import get_args, get_origin, get_type_hints
from uuid import UUID

from google.protobuf.descriptor import FieldDescriptor

from app.clients.dto import ScenarioDTO, SortDTO
from app.shared.enums import SortDirection


hints = cache(get_type_hints)


def write(message, name, value):
    if value is None:
        return
    field = message.DESCRIPTOR.fields_by_name[name]
    if field.label == FieldDescriptor.LABEL_REPEATED:
        target = getattr(message, name)
        if field.message_type:
            for item in value:
                encode_model(target.add(), item)
        else:
            target.extend(encode_scalar(field, item) for item in value)
    elif field.message_type:
        encode_model(getattr(message, name), value)
    else:
        setattr(message, name, encode_scalar(field, value))


def encode_scalar(field, value):
    if field.enum_type:
        return field.enum_type.values_by_name[value.value].number
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, (UUID, Decimal)):
        return str(value)
    return value


def encode_model(message, model):
    message.SetInParent()
    if isinstance(model, SortDTO):
        message.field = model.field
        message.descending = model.direction == SortDirection.DESC
        return message
    if model is not None:
        for field in fields(model):
            target = model_target(message, type(model), field.name)
            write(target, field.name, getattr(model, field.name))
    return message


def unwrap_optional(kind):
    args = get_args(kind)
    if type(None) in args:
        return next(arg for arg in args if arg is not type(None)), True
    return kind, False


def read(message, name, kind):
    kind, optional = unwrap_optional(kind)
    field = message.DESCRIPTOR.fields_by_name[name]
    value = getattr(message, name)
    if optional:
        if field.has_presence and not message.HasField(name):
            return None
        if not field.has_presence and value in ("", 0):
            return None
    if get_origin(kind) in (list, Sequence):
        item_type, = get_args(kind)
        return [decode_value(field, item, item_type) for item in value]
    return decode_value(field, value, kind)


def decode_value(field, value, kind):
    if field.enum_type:
        value = field.enum_type.values_by_number[value].name
    if kind in (date, datetime):
        return kind.fromisoformat(value)
    if kind is Decimal:
        try:
            number = Decimal(value)
        except InvalidOperation as exc:
            raise ValueError("Expected a decimal number") from exc
        if not number.is_finite():
            raise ValueError("Expected a finite decimal number")
        return number
    if kind is SortDTO:
        return SortDTO(value.field, SortDirection.DESC if value.descending else SortDirection.ASC)
    if is_dataclass(kind):
        return decode_model(value, kind)
    return kind(value)


def decode_model(message, kind):
    present = {field.name for field, _ in message.ListFields()}
    if kind is ScenarioDTO:
        present.update(field.name for field, _ in message.summary.ListFields())
    return kind(**{
        field.name: read(model_target(message, kind, field.name), field.name, hints(kind)[field.name])
        for field in fields(kind)
        if field.name in present or (field.default is MISSING and field.default_factory is MISSING)
    })


def model_target(message, kind, field_name):
    if kind is ScenarioDTO and field_name in message.summary.DESCRIPTOR.fields_by_name:
        return message.summary
    return message
