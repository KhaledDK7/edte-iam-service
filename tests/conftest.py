from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any, Self

import pytest


class FakeResult:
    def __init__(self, records: list[dict[str, Any]] | None = None) -> None:
        self.records = records or []

    def __iter__(self) -> Iterator[dict[str, Any]]:
        return iter(self.records)

    def single(self) -> dict[str, Any] | None:
        return self.records[0] if self.records else None

    def consume(self) -> Any:
        return SimpleNamespace(counters=SimpleNamespace(nodes_created=1, relationships_created=2))


class FakeTx:
    def __init__(self, driver: "FakeDriver") -> None:
        self.driver = driver

    def run(self, query: str, **params: Any) -> FakeResult:
        return self.driver.record(query, params)


class FakeSession:
    def __init__(self, driver: "FakeDriver") -> None:
        self.driver = driver

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def run(self, query: str, **params: Any) -> FakeResult:
        return self.driver.record(query, params)

    def execute_write(self, fn: Any, *args: Any) -> Any:
        return fn(FakeTx(self.driver), *args)


class FakeDriver:
    """Records every query and answers from canned responses instead of using Neo4j.

    ``responses`` maps a snippet of a query to the records it should return.
    """

    def __init__(self, responses: dict[str, list[dict[str, Any]]] | None = None) -> None:
        self.log: list[tuple[str, dict[str, Any]]] = []
        self.responses = responses or {}
        self.closed = False

    def record(self, query: str, params: dict[str, Any]) -> FakeResult:
        self.log.append((query, params))
        for snippet, records in self.responses.items():
            if snippet in query:
                return FakeResult(records)
        return FakeResult()

    def session(self) -> FakeSession:
        return FakeSession(self)

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def fake_driver() -> FakeDriver:
    return FakeDriver()
