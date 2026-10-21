class AuthError(Exception):
    def __init__(self, status: int, code: str, message: str, **details):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details


def bad_request(message: str, field: str | None = None) -> AuthError:
    return AuthError(400, "BAD_USER_INPUT", message, **({"field": field} if field else {}))


def unauthenticated(message: str) -> AuthError:
    return AuthError(401, "UNAUTHENTICATED", message)


def forbidden(message: str, **details) -> AuthError:
    return AuthError(403, "FORBIDDEN", message, **details)


def not_found(message: str) -> AuthError:
    return AuthError(404, "NOT_FOUND", message)


def conflict(message: str, field: str | None = None) -> AuthError:
    return AuthError(409, "FAILED_PRECONDITION", message, **({"field": field} if field else {}))
