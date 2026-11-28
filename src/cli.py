
"""Command line interface: python -m src.cli <command>."""
 
import argparse
import sys
from pathlib import Path
 
from neo4j import Driver, GraphDatabase
from neo4j.exceptions import AuthError, ServiceUnavailable
from pydantic import TypeAdapter, ValidationError
 
from src.config import settings
from src.graph.queries import actor_exists, effective_permissions
from src.graph.writer import ingest_dataset
from src.models.domain import ActorUrn, EffectivePermissions
from src.services.parsers import ParseError, load_dataset
 
 
def _connect() -> Driver:
    return GraphDatabase.driver(
        settings.neo4j_uri, auth=(settings.neo4j_user, settings.neo4j_password)
    )
 
 
def _ingest(args: argparse.Namespace) -> int:
    try:
        dataset = load_dataset(Path(args.users), Path(args.roles), Path(args.policies))
    except ParseError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
 
    driver = _connect()
    try:
        summary = ingest_dataset(driver, dataset)
    except (ServiceUnavailable, AuthError) as exc:
        print(f"error: Neo4j is not available: {exc}", file=sys.stderr)
        return 1
    finally:
        driver.close()
 
    print(
        f"Ingested {summary.actors_written} actors, {summary.roles_written} roles, "
        f"{summary.grants_written} grants "
        f"({summary.nodes_created} nodes and {summary.relationships_created} "
        f"relationships newly created)."
    )
    for cycle in summary.cycles_detected:
        print(f"warning: circular role inheritance between {', '.join(cycle)}")
    return 0
 
 
def _audit(args: argparse.Namespace) -> int:
    try:
        urn = TypeAdapter(ActorUrn).validate_python(args.urn)
    except ValidationError:
        print(f"error: '{args.urn}' is not a valid actor URN (urn:actor:<id>)", file=sys.stderr)
        return 1
 
    driver = _connect()
    try:
        if not actor_exists(driver, urn):
            print(f"error: actor not found: {urn}", file=sys.stderr)
            return 1
        permissions = effective_permissions(driver, urn)
    except (ServiceUnavailable, AuthError) as exc:
        print(f"error: Neo4j is not available: {exc}", file=sys.stderr)
        return 1
    finally:
        driver.close()
 
    report = EffectivePermissions(actor_urn=urn, permissions=permissions)
    if args.json:
        print(report.model_dump_json(indent=2))
        return 0
 
    print(f"Effective permissions for {urn} ({len(permissions)}):")
    for permission in permissions:
        print(f"  {permission.action.value:<8} {permission.resource_urn}")
        print(f"           via {' -> '.join(permission.delegation_chain)}")
    return 0
 
 
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="edte-iam")
    commands = parser.add_subparsers(dest="command", required=True)
 
    ingest = commands.add_parser("ingest-iam", help="Load users, roles and policies into Neo4j")
    ingest.add_argument("--users", required=True, help="users .json or .csv file")
    ingest.add_argument("--roles", required=True, help="roles .json or .csv file")
    ingest.add_argument("--policies", required=True, help="policies .json or .csv file")
    ingest.set_defaults(handler=_ingest)
 
    audit = commands.add_parser("audit-actor", help="Show everything an actor can access")
    audit.add_argument("--urn", required=True, help="actor URN, e.g. urn:actor:intern_khaled")
    audit.add_argument("--json", action="store_true", help="print JSON instead of text")
    audit.set_defaults(handler=_audit)
    return parser
 
 
def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.handler(args))
 
 
if __name__ == "__main__":
    sys.exit(main())