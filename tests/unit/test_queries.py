from src.graph.queries import (
    actor_exists,
    detect_cycles,
    effective_permissions,
    find_paths,
    toxic_combinations,
)
from src.models.domain import Action
from tests.conftest import FakeDriver

INV = "urn:resource:billing_db:table:invoices"
LEDGER = "urn:resource:finance_db:table:ledger"


def test_actor_exists() -> None:
    assert actor_exists(FakeDriver({"RETURN a.urn AS urn": [{"urn": "x"}]}), "urn:actor:x")
    assert not actor_exists(FakeDriver(), "urn:actor:x")


def test_effective_permissions_keeps_shortest_chain_and_sorts() -> None:
    driver = FakeDriver(
        {
            "AS resource": [
                {"resource": LEDGER, "action": "READ", "chain": ["urn:role:r1", "urn:role:r2", "urn:role:r3"]},
                {"resource": INV, "action": "WRITE", "chain": ["urn:role:r1", "urn:role:r2"]},
                {"resource": LEDGER, "action": "READ", "chain": ["urn:role:r9", "urn:role:r3"]},
            ]
        }
    )
    permissions = effective_permissions(driver, "urn:actor:x")
    assert [(p.resource_urn, p.action.value) for p in permissions] == [
        (INV, "WRITE"),
        (LEDGER, "READ"),
    ]
    assert permissions[1].delegation_chain == ["urn:role:r9", "urn:role:r3"]


def test_effective_permissions_empty() -> None:
    assert effective_permissions(FakeDriver(), "urn:actor:x") == []


def test_find_paths_shortest_first() -> None:
    driver = FakeDriver(
        {
            "AS nodes": [
                {"nodes": ["a", "urn:role:r1", "urn:role:r2", "urn:role:r3", INV], "action": "READ"},
                {"nodes": ["a", "urn:role:r1", INV], "action": "WRITE"},
            ]
        }
    )
    paths = find_paths(driver, "urn:actor:a", INV)
    assert [len(p.path) for p in paths] == [3, 5]
    assert paths[0].action.value == "WRITE"


def test_detect_cycles_from_graph_edges() -> None:
    driver = FakeDriver(
        {
            "AS child": [
                {"child": "a", "parent": "b"},
                {"child": "b", "parent": "a"},
                {"child": "c", "parent": "a"},
            ]
        }
    )
    assert detect_cycles(driver) == [["a", "b"]]


def test_toxic_combinations_passes_both_rules() -> None:
    driver = FakeDriver({"AS actor": [{"actor": "urn:actor:x"}]})
    actors = toxic_combinations(driver, (Action.WRITE, INV), (Action.READ, LEDGER))
    assert actors == ["urn:actor:x"]
    assert driver.log[0][1] == {
        "action_a": "WRITE",
        "resource_a": INV,
        "action_b": "READ",
        "resource_b": LEDGER,
    }
