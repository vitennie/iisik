from graphql import GraphQLError
from strawberry.extensions import SchemaExtension

from app.shared.errors import DomainError


def _with_code(error: GraphQLError, extensions: dict) -> GraphQLError:
    return GraphQLError(error.message, nodes=error.nodes, source=error.source, positions=error.positions,
                        path=error.path, original_error=error.original_error,
                        extensions={**(error.extensions or {}), **extensions})


class DomainErrorExtension(SchemaExtension):
    def on_execute(self):
        yield
        result = self.execution_context.result
        if not result or not result.errors:
            return
        for i, error in enumerate(result.errors):
            original = error.original_error
            if isinstance(original, DomainError):
                result.errors[i] = _with_code(error, {"code": original.code, **original.details})
            elif original is not None:
                result.errors[i] = _with_code(error, {"code": "INTERNAL_SERVER_ERROR"})
