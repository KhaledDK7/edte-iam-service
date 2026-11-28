"""Read-side Cypher queries."""

from typing import LiteralString

from neo4j import Driver

from src.models.domain import AccessPath, Permission
from src.services.cycles import find_cycles

_ACTOR_EXISTS: LiteralString = "MATCH (a:Actor {urn: $actor_urn}) RETURN a.urn AS urn"

# Relationships are never repeated within one path, so circular INHERITS_FROM data
# cannot make this variable-length match run forever.
_PERMISSIONS: LiteralString = """
MATCH (a:Actor {urn: $actor_urn})-[:ASSIGNED_TO]->(r:Role)
MATCH path = (r)-[:INHERITS_FROM*0..]->(p:Role)-[g:GRANTS]->(res:Resource)
RETURN res.urn AS resource, g.action AS action,
       [n IN nodes(path) WHERE n:Role | n.urn] AS chain
"""

# Only simple paths: no node may appear twice.
_PATHS: LiteralString = """
MATCH path = (a:Actor {urn: $actor_urn})
             -[:ASSIGNED_TO|INHERITS_FROM|GRANTS*1..25]->(res:Resource {urn: $resource_urn})
WHERE all(n IN nodes(path) WHERE size([m IN nodes(path) WHERE m = n]) = 1)
RETURN [n IN nodes(path) | n.urn] AS nodes, last(relationships(path)).action AS action
"""

_INHERITANCE_EDGES: LiteralString = """
MATCH (c:Role)-[:INHERITS_FROM]->(p:Role)
RETURN c.urn AS child, p.urn AS parent
"""


def actor_exists(driver: Driver, actor_urn: str) -> bool:
    with driver.session() as session:
        return session.run(_ACTOR_EXISTS, actor_urn=actor_urn).single() is not None


def effective_permissions(driver: Driver, actor_urn: str) -> list[Permission]:
    """All (resource, action) pairs the actor holds, with the shortest delegation chain."""
    with driver.session() as session:
        rows = [
            (str(r["resource"]), str(r["action"]), [str(u) for u in r["chain"]])
            for r in session.run(_PERMISSIONS, actor_urn=actor_urn)
        ]
    shortest: dict[tuple[str, str], list[str]] = {}
    for resource, action, chain in rows:
        key = (resource, action)
        if key not in shortest or len(chain) < len(shortest[key]):
            shortest[key] = chain
    return [
        Permission.model_validate(
            {"resource_urn": resource, "action": action, "delegation_chain": chain}
        )
        for (resource, action), chain in sorted(shortest.items())
    ]


def find_paths(driver: Driver, actor_urn: str, resource_urn: str) -> list[AccessPath]:
    """Every simple path from the actor to the resource, shortest first."""
    with driver.session() as session:
        rows = [
            ([str(u) for u in r["nodes"]], str(r["action"]))
            for r in session.run(_PATHS, actor_urn=actor_urn, resource_urn=resource_urn)
        ]
    rows.sort(key=lambda row: (len(row[0]), row[0]))
    return [AccessPath.model_validate({"path": nodes, "action": action}) for nodes, action in rows]


def fetch_inheritance_edges(driver: Driver) -> list[tuple[str, str]]:
    with driver.session() as session:
        return [(str(r["child"]), str(r["parent"])) for r in session.run(_INHERITANCE_EDGES)]


def detect_cycles(driver: Driver) -> list[list[str]]:
    return find_cycles(fetch_inheritance_edges(driver))
