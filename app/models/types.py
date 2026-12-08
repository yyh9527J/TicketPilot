from __future__ import annotations

from sqlalchemy import JSON, TypeDecorator
from sqlalchemy.types import TypeEngine


class VectorType(TypeDecorator):
    """Portable embedding column.

    PostgreSQL: ``vector(dim)`` (pgvector), enabling ANN indexes and the
    ``<=>`` cosine-distance operator.
    SQLite/dev: JSON array, with cosine similarity computed in Python.
    """

    impl = JSON
    cache_ok = True

    def __init__(self, dim: int) -> None:
        super().__init__()
        self.dim = dim

    def load_dialect_impl(self, dialect) -> TypeEngine:  # type: ignore[override]
        if dialect.name == "postgresql":
            from pgvector.sqlalchemy import Vector

            return dialect.type_descriptor(Vector(self.dim))
        return dialect.type_descriptor(JSON())

    def process_bind_param(self, value, dialect):  # type: ignore[override]
        if value is None:
            return None
        if dialect.name == "postgresql":
            from pgvector.sqlalchemy import Vector

            # sqlalchemy delegates the actual adaptation to the dialect type;
            # returning the raw list is accepted by pgvector.
            _ = Vector
            return value
        return list(value)

    def process_result_value(self, value, dialect):  # type: ignore[override]
        if value is None:
            return None
        return list(value)
