class DomainError(Exception):
    code = "INTERNAL"
    grpc_status = "INTERNAL"

    def __init__(self, message: str, **details):
        super().__init__(message)
        self.message = message
        self.details = details


class NotFoundError(DomainError):
    code = "NOT_FOUND"
    grpc_status = "NOT_FOUND"

    def __init__(self, entity: str, key, message: str | None = None):
        super().__init__(message or f"{entity} не найден(а): {key}", entity=entity, key=str(key))


class ValidationError(DomainError):
    code = "BAD_USER_INPUT"
    grpc_status = "INVALID_ARGUMENT"


class PreconditionError(DomainError):
    code = "FAILED_PRECONDITION"
    grpc_status = "FAILED_PRECONDITION"


class ForbiddenError(DomainError):
    code = "FORBIDDEN"
    grpc_status = "PERMISSION_DENIED"


class UnauthenticatedError(DomainError):
    code = "UNAUTHENTICATED"
    grpc_status = "UNAUTHENTICATED"


class TooManyRequestsError(DomainError):
    code = "TOO_MANY_REQUESTS"
    grpc_status = "RESOURCE_EXHAUSTED"


class ServiceUnavailableError(DomainError):
    code = "SERVICE_UNAVAILABLE"
    grpc_status = "UNAVAILABLE"

    def __init__(self, service: str, reason: str = ""):
        super().__init__(f"Сервис {service} недоступен" + (f": {reason}" if reason else ""),
                         service=service)
