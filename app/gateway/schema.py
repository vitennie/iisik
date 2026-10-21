import strawberry

from app.gateway.errors import DomainErrorExtension
from app.gateway.mutations import Mutation
from app.gateway.queries import Query

schema = strawberry.Schema(query=Query, mutation=Mutation, extensions=[DomainErrorExtension])

if __name__ == "__main__":
    print(schema.as_str())
