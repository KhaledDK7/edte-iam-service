from src.services.cycles import find_cycles


def test_no_edges() -> None:
    assert find_cycles([]) == []


def test_deep_chain_has_no_cycle() -> None:
    edges = [(f"r{i}", f"r{i + 1}") for i in range(6)]
    assert find_cycles(edges) == []


def test_two_role_cycle() -> None:
    assert find_cycles([("a", "b"), ("b", "a")]) == [["a", "b"]]


def test_three_role_cycle_with_tail() -> None:
    edges = [("x", "a"), ("a", "b"), ("b", "c"), ("c", "a")]
    assert find_cycles(edges) == [["a", "b", "c"]]


def test_self_loop() -> None:
    assert find_cycles([("a", "a")]) == [["a"]]


def test_two_separate_cycles() -> None:
    edges = [("a", "b"), ("b", "a"), ("c", "d"), ("d", "c"), ("e", "a")]
    assert find_cycles(edges) == [["a", "b"], ["c", "d"]]


def test_diamond_is_not_a_cycle() -> None:
    edges = [("a", "b"), ("a", "c"), ("b", "d"), ("c", "d")]
    assert find_cycles(edges) == []


def test_very_long_chain_does_not_recurse() -> None:
    edges = [(f"r{i}", f"r{i + 1}") for i in range(20000)]
    assert find_cycles(edges) == []
    assert find_cycles([*edges, ("r20000", "r0")]) == [sorted(f"r{i}" for i in range(20001))]


def test_sample_data_cycle() -> None:
    edges = [
        ("urn:role:intern", "urn:role:finance_operator"),
        ("urn:role:auditor_a", "urn:role:auditor_b"),
        ("urn:role:auditor_b", "urn:role:auditor_a"),
    ]
    assert find_cycles(edges) == [["urn:role:auditor_a", "urn:role:auditor_b"]]
