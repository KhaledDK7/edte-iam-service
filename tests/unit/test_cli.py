import json
from pathlib import Path

import pytest

from src import cli
from tests.conftest import FakeDriver

DATA = Path(__file__).resolve().parents[2] / "data"
KHALED = "urn:actor:intern_khaled"
INV = "urn:resource:billing_db:table:invoices"


def _ingest_args() -> list[str]:
    return [
        "ingest-iam",
        "--users", str(DATA / "users.json"),
        "--roles", str(DATA / "roles.json"),
        "--policies", str(DATA / "policies.json"),
    ]


def test_ingest_success(monkeypatch, capsys, fake_driver) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(cli, "_connect", lambda: fake_driver)
    assert cli.main(_ingest_args()) == 0
    assert "Ingested 6 actors, 10 roles, 8 grants" in capsys.readouterr().out
    assert fake_driver.closed


def test_ingest_warns_about_cycles(monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    driver = FakeDriver({"AS child": [{"child": "a", "parent": "b"}, {"child": "b", "parent": "a"}]})
    monkeypatch.setattr(cli, "_connect", lambda: driver)
    assert cli.main(_ingest_args()) == 0
    assert "circular role inheritance between a, b" in capsys.readouterr().out


def test_ingest_invalid_file(monkeypatch, capsys, fake_driver, tmp_path) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(cli, "_connect", lambda: fake_driver)
    bad = tmp_path / "users.json"
    bad.write_text('[{"urn": "bad", "name": "A", "department": "X"}]', encoding="utf-8")
    args = _ingest_args()
    args[2] = str(bad)
    assert cli.main(args) == 1
    assert "record 1" in capsys.readouterr().err
    assert fake_driver.log == []


def test_missing_arguments_exit() -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(["ingest-iam", "--users", "u.json"])
    assert exc.value.code == 2


def _audit_driver() -> FakeDriver:
    return FakeDriver(
        {
            "RETURN a.urn AS urn": [{"urn": KHALED}],
            "AS resource": [
                {"resource": INV, "action": "WRITE", "chain": ["urn:role:intern", "urn:role:fo"]}
            ],
        }
    )


def test_audit_actor_text(monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    driver = _audit_driver()
    monkeypatch.setattr(cli, "_connect", lambda: driver)
    assert cli.main(["audit-actor", "--urn", KHALED]) == 0
    out = capsys.readouterr().out
    assert f"Effective permissions for {KHALED} (1)" in out
    assert "WRITE" in out and INV in out
    assert "via urn:role:intern -> urn:role:fo" in out
    assert driver.closed


def test_audit_actor_json(monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(cli, "_connect", _audit_driver)
    assert cli.main(["audit-actor", "--urn", KHALED, "--json"]) == 0
    body = json.loads(capsys.readouterr().out)
    assert body["permissions"][0]["action"] == "WRITE"


def test_audit_unknown_actor(monkeypatch, capsys, fake_driver) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(cli, "_connect", lambda: fake_driver)
    assert cli.main(["audit-actor", "--urn", "urn:actor:ghost"]) == 1
    assert "actor not found" in capsys.readouterr().err


def test_audit_invalid_urn(monkeypatch, capsys, fake_driver) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(cli, "_connect", lambda: fake_driver)
    assert cli.main(["audit-actor", "--urn", "ghost"]) == 1
    assert "not a valid actor URN" in capsys.readouterr().err
    assert fake_driver.log == []
