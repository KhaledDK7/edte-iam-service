"""Cross-team integration: Team 1's Resource nodes first, then this service's IAM data.

Needs Docker running. Team 1's seed script (edte-lineage-service, scripts/seed.py) only
creates `:Resource {urn}` nodes under a unique constraint, so that is replayed here.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from neo4j import Driver

from src.graph.queries import effective_permissions, find_paths
from src.graph.writer import ingest_dataset
from src.models.domain import Action
from src.services.parsers import load_dataset

try:
    from testcontainers.community.neo4j import Neo4jContainer
except ImportError:  # older testcontainers releases
    from testcontainers.neo4j import Neo4jContainer  # type: ignore[no-redef]

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
FIXTURES = ROOT / "tests" / "fixtures"
INV = "urn:resource:billing_db:table:invoices"
KHALED = "urn:actor:intern_khaled"
BOB = "urn:actor:intern_bob"

TEAM1_CONSTRAINT = (
    "CREATE CONSTRAINT unique_resource_urn IF NOT EXISTS "
    "FOR (r:Resource) REQUIRE r.urn IS UNIQUE"
)
TEAM1_WRITE = "UNWIND $urns AS urn MERGE (:Resource {urn: urn})"

# Actor -> Role -> Resource, restricted to the resources Team 1 owns.
CROSS_TEAM_QUERY = """
MATCH (a:Actor)-[:ASSIGNED_TO]->(:Role)-[:INHERITS_FROM*0..]->(:Role)
      -[g:GRANTS]->(r:Resource)
WHERE r.urn IN $team1
RETURN DISTINCT a.urn AS actor, g.action AS action, r.urn AS resource
"""


def _team1_urns() -> list[str]:
    lines = (FIXTURES / "team1_resources.txt").read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.startswith("#")]


def _count(driver: Driver, query: str) -> int:
    with driver.session() as session:
        record = session.run(query).single()
    assert record is not None
    return int(record["c"])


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
def team1_loaded(driver: Driver) -> Driver:
    with driver.session() as session:
        session.run(TEAM1_CONSTRAINT).consume()
        session.run(TEAM1_WRITE, urns=_team1_urns()).consume()
    return driver


def test_team1_seed_creates_six_resources(team1_loaded: Driver) -> None:
    assert _count(team1_loaded, "MATCH (r:Resource) RETURN count(r) AS c") == 6
    assert _count(team1_loaded, "MATCH (n:URN) RETURN count(n) AS c") == 0


def test_iam_ingest_reuses_team1_resource_nodes(team1_loaded: Driver) -> None:
    dataset = load_dataset(DATA / "users.json", DATA / "roles.json", DATA / "policies.json")
    summary = ingest_dataset(team1_loaded, dataset)

    # Only the 6 actors and 10 roles are new: every GRANTS target already existed.
    assert summary.nodes_created == 16
    assert _count(team1_loaded, "MATCH (r:Resource) RETURN count(r) AS c") == 6
    assert _count(team1_loaded, "MATCH (r:Resource) WHERE r.urn IS NULL RETURN count(r) AS c") == 0
    assert (
        _count(
            team1_loaded,
            "MATCH (:Role)-[:GRANTS]->(r:Resource) RETURN count(DISTINCT r) AS c",
        )
        == 6
    )


def test_unified_query_reaches_team1_resources(team1_loaded: Driver) -> None:
    with team1_loaded.session() as session:
        rows = {
            (r["actor"], r["action"], r["resource"])
            for r in session.run(CROSS_TEAM_QUERY, team1=_team1_urns())
        }
    assert (KHALED, "WRITE", INV) in rows
    assert ("urn:actor:usr_1024", "WRITE", "urn:resource:billing_db:table:payments") in rows
    assert {resource for _, _, resource in rows} <= set(_team1_urns())

    permissions = effective_permissions(team1_loaded, KHALED)
    assert any(p.resource_urn == INV and p.action == Action.WRITE for p in permissions)


def test_grand_integration_intern_bob_can_write_invoices(team1_loaded: Driver) -> None:
    """Stand-in for the instructor's data: intern_bob gets WRITE on invoices via a role."""
    folder = FIXTURES / "grand_integration"
    dataset = load_dataset(folder / "users.json", folder / "roles.json", folder / "policies.json")
    summary = ingest_dataset(team1_loaded, dataset)

    assert summary.nodes_created == 3  # Bob and his two roles; invoices already exists
    assert _count(team1_loaded, "MATCH (r:Resource) RETURN count(r) AS c") == 6

    permissions = effective_permissions(team1_loaded, BOB)
    assert [(p.resource_urn, p.action) for p in permissions] == [(INV, Action.WRITE)]
    assert permissions[0].delegation_chain == ["urn:role:bob_intern", "urn:role:bob_operator"]

    paths = find_paths(team1_loaded, BOB, INV)
    assert paths[0].path == [
        BOB,
        "urn:role:bob_intern",
        "urn:role:bob_operator",
        INV,
    ]
    assert paths[0].action == Action.WRITE
