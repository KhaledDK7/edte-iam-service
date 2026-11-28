"""Integration tests: need Docker running. Start a throwaway Neo4j container."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from neo4j import Driver

from src.graph.queries import (
    actor_exists,
    detect_cycles,
    effective_permissions,
    find_paths,
)
from src.graph.writer import ingest_dataset
from src.services.parsers import load_dataset

try:
    from testcontainers.community.neo4j import Neo4jContainer
except ImportError:  # older testcontainers releases
    from testcontainers.neo4j import Neo4jContainer  # type: ignore[no-redef]

DATA = Path(__file__).resolve().parents[2] / "data"
KHALED = "urn:actor:intern_khaled"
LUCY = "urn:actor:usr_2001"
INV = "urn:resource:billing_db:table:invoices"
AUDIT = "urn:resource:audit_db:table:audit_log"


@pytest.fixture(scope="module")
def driver() -> Iterator[Driver]:
    try:
        container = Neo4jContainer("neo4j:5")
        container.start()
    except Exception as exc:  # noqa: BLE001 - Docker not running or image cannot be pulled
        pytest.skip(f"Docker/Neo4j container not available: {exc}")
    try:
        neo4j_driver = container.get_driver()
        yield neo4j_driver
        neo4j_driver.close()
    finally:
        container.stop()


@pytest.fixture(scope="module")
def loaded(driver: Driver) -> Driver:
    dataset = load_dataset(DATA / "users.json", DATA / "roles.json", DATA / "policies.json")
    ingest_dataset(driver, dataset)
    return driver


def _counts(driver: Driver) -> dict[str, int]:
    with driver.session() as session:
        nodes = session.run("MATCH (n) RETURN count(n) AS c").single()
        rels = session.run("MATCH ()-[r]->() RETURN count(r) AS c").single()
    assert nodes is not None and rels is not None
    return {"nodes": nodes["c"], "relationships": rels["c"]}


def test_reingest_creates_no_duplicates(driver: Driver) -> None:
    dataset = load_dataset(DATA / "users.json", DATA / "roles.json", DATA / "policies.json")

    first = ingest_dataset(driver, dataset)
    after_first = _counts(driver)
    # 6 actors + 10 roles + 6 resource stubs; 7 ASSIGNED_TO + 7 INHERITS_FROM + 8 GRANTS
    assert after_first == {"nodes": 22, "relationships": 22}
    assert first.nodes_created == 22
    assert first.relationships_created == 22
    assert first.cycles_detected == [["urn:role:auditor_a", "urn:role:auditor_b"]]

    second = ingest_dataset(driver, dataset)
    assert _counts(driver) == after_first
    assert second.nodes_created == 0
    assert second.relationships_created == 0


def test_actor_exists(loaded: Driver) -> None:
    assert actor_exists(loaded, KHALED)
    assert not actor_exists(loaded, "urn:actor:ghost")


def test_effective_permissions_through_five_levels(loaded: Driver) -> None:
    permissions = effective_permissions(loaded, KHALED)
    found = {(p.resource_urn, p.action.value): p.delegation_chain for p in permissions}
    assert len(found) == 5
    assert found[(INV, "WRITE")] == ["urn:role:intern", "urn:role:finance_operator"]
    assert found[(AUDIT, "READ")] == [
        "urn:role:intern",
        "urn:role:finance_operator",
        "urn:role:accountant",
        "urn:role:finance_manager",
        "urn:role:department_head",
        "urn:role:executive",
    ]


def test_circular_roles_do_not_loop(loaded: Driver) -> None:
    permissions = effective_permissions(loaded, LUCY)
    assert [(p.resource_urn, p.action.value) for p in permissions] == [(AUDIT, "READ")]
    assert permissions[0].delegation_chain == ["urn:role:auditor_a", "urn:role:auditor_b"]
    assert detect_cycles(loaded) == [["urn:role:auditor_a", "urn:role:auditor_b"]]


def test_paths_from_khaled_to_invoices(loaded: Driver) -> None:
    paths = find_paths(loaded, KHALED, INV)
    assert [p.action.value for p in paths] == ["WRITE", "READ"]
    assert paths[0].path == [
        KHALED,
        "urn:role:intern",
        "urn:role:finance_operator",
        INV,
    ]
    assert len(paths[1].path) == 6


def test_no_access_gives_no_paths(loaded: Driver) -> None:
    assert find_paths(loaded, LUCY, INV) == []
