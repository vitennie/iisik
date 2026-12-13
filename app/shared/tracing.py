from contextvars import ContextVar

operation_id = ContextVar("operation_id", default="-")
