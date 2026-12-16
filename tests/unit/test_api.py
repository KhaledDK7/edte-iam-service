import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from neo4j.exceptions import ServiceUnavailable

from src.main import app
from tests.conftest import FakeDriver

DATA = Path(__file__).resolve().parents[2] / "data"
INV = "urn:resource:billing_db:table:invoices"
KHALED = "urn:actor:intern_khaled"


def _payload() -> dict[str, Any]:
    return {
        "users": json.loads((DATA / "users.json").read_text(encoding="utf-8")),
        "roles": json.loads((DATA / "roles.json").read_text(encoding="utf-8")),
        "policies": json.loads((DATA / "policies.json").read_text(encoding="utf-8")),
    }


def _client(driver: Any) -> TestClient:
    app.state.driver = driver
    return TestClient(app)


def test_health(fake_driver: FakeDriver) -> None:
    assert _client(fake_driver).get("/health").json() == {"status": "ok"}


def test_ingest_ok(fake_driver: FakeDriver) -> None:
    response = _client(fake_driver).post("/api/v1/iam/ingest", json=_payload())
    assert response.status_code == 200
    body = response.json()
    assert (body["actors_written"], body["roles_written"], body["grants_written"]) == (6, 10, 8)
    assert body["cycles_detected"] == []


def test_ingest_reports_cycles() -> None:
    driver = FakeDriver({"AS child": [{"child": "a", "parent": "b"}, {"child": "b", "parent": "a"}]})
    body = _client(driver).post("/api/v1/iam/ingest", json=_payload()).json()
    assert body["cycles_detected"] == [["a", "b"]]


def test_ingest_rejects_invalid_urn(fake_driver: FakeDriver) -> None:
    payload = _payload()
    payload["users"][0]["urn"] = "not-a-urn"
    response = _client(fake_driver).post("/api/v1/iam/ingest", json=payload)
    assert response.status_code == 422
    assert fake_driver.log == []


def test_neo4j_down_returns_503() -> None:
    class DownDriver:
        def session(self) -> Any:
            raise ServiceUnavailable("connection refused")

    assert _client(DownDriver()).post("/api/v1/iam/ingest", json=_payload()).status_code == 503
    assert _client(DownDriver()).get("/api/v1/iam/conflicts/cycles").status_code == 503


def test_effective_permissions_ok() -> None:
    driver = FakeDriver(
        {
            "RETURN a.urn AS urn": [{"urn": KHALED}],
            "AS resource": [{"resource": INV, "action": "WRITE", "chain": ["urn:role:r1", "urn:role:r2"]}],
        }
    )
    response = _client(driver).get(f"/api/v1/iam/actors/{KHALED}/effective-permissions")
    assert response.status_code == 200
    assert response.json() == {
        "actor_urn": KHALED,
        "permissions": [
            {"resource_urn": INV, "action": "WRITE", "delegation_chain": ["urn:role:r1", "urn:role:r2"]}
        ],
    }


def test_effective_permissions_unknown_actor_is_404(fake_driver: FakeDriver) -> None:
    response = _client(fake_driver).get("/api/v1/iam/actors/urn:actor:ghost/effective-permissions")
    assert response.status_code == 404


def test_effective_permissions_bad_urn_is_422(fake_driver: FakeDriver) -> None:
    response = _client(fake_driver).get("/api/v1/iam/actors/ghost/effective-permissions")
    assert response.status_code == 422


def test_paths_ok() -> None:
    driver = FakeDriver(
        {
            "RETURN a.urn AS urn": [{"urn": KHALED}],
            "AS nodes": [{"nodes": [KHALED, "urn:role:intern", INV], "action": "WRITE"}],
        }
    )
    response = _client(driver).get(
        "/api/v1/iam/paths", params={"actor_urn": KHALED, "resource_urn": INV}
    )
    assert response.status_code == 200
    assert response.json()["paths"] == [{"path": [KHALED, "urn:role:intern", INV], "action": "WRITE"}]


def test_paths_validation_and_404(fake_driver: FakeDriver) -> None:
    client = _client(fake_driver)
    assert client.get("/api/v1/iam/paths", params={"actor_urn": KHALED}).status_code == 422
    ok_params = {"actor_urn": KHALED, "resource_urn": INV}
    assert client.get("/api/v1/iam/paths", params=ok_params).status_code == 404


def test_cycles_endpoint() -> None:
    driver = FakeDriver(
        {
            "AS child": [
                {"child": "urn:role:a", "parent": "urn:role:b"},
                {"child": "urn:role:b", "parent": "urn:role:a"},
            ]
        }
    )
    response = _client(driver).get("/api/v1/iam/conflicts/cycles")
    assert response.json() == {"cycles": [["urn:role:a", "urn:role:b"]]}


def test_openapi_documents_every_endpoint(fake_driver: FakeDriver) -> None:
    schema = _client(fake_driver).get("/openapi.json").json()
    assert set(schema["paths"]) == {
        "/health",
        "/api/v1/iam/ingest",
        "/api/v1/iam/actors/{actor_urn}/effective-permissions",
        "/api/v1/iam/paths",
        "/api/v1/iam/conflicts/cycles",
        "/api/v1/iam/conflicts/toxic-combinations",
    }
    for path in schema["paths"].values():
        for operation in path.values():
            assert operation["summary"]
