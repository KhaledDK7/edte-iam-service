from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from src.main import app, get_driver
from tests.conftest import FakeDriver

URL = "/api/v1/iam/conflicts/toxic-combinations"
RULE_A = "WRITE:urn:resource:billing_db:table:payments"
RULE_B = "EXECUTE:urn:resource:billing_db:procedure:approve_payment"


@pytest.fixture
def client() -> Iterator[TestClient]:
    driver = FakeDriver({"AS actor": [{"actor": "urn:actor:usr_1024"}]})
    app.dependency_overrides[get_driver] = lambda: driver
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_returns_actors_holding_both_rules(client: TestClient) -> None:
    response = client.get(URL, params={"rule_a": RULE_A, "rule_b": RULE_B})
    assert response.status_code == 200
    assert response.json() == {
        "rule_a": RULE_A,
        "rule_b": RULE_B,
        "actors": ["urn:actor:usr_1024"],
    }


@pytest.mark.parametrize("bad", ["WRITE", "DELETE:urn:resource:a:b:c", "WRITE:invoices"])
def test_malformed_rule_is_422(client: TestClient, bad: str) -> None:
    assert client.get(URL, params={"rule_a": RULE_A, "rule_b": bad}).status_code == 422


def test_missing_rule_is_422(client: TestClient) -> None:
    assert client.get(URL, params={"rule_a": RULE_A}).status_code == 422
