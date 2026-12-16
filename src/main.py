from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any, cast

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from neo4j import Driver, GraphDatabase
from neo4j.exceptions import AuthError, ServiceUnavailable
from pydantic import TypeAdapter, ValidationError

from src.config import settings
from src.graph.queries import (
    actor_exists,
    detect_cycles,
    effective_permissions,
    find_paths,
    toxic_combinations,
)
from src.graph.writer import IngestSummary, ingest_dataset
from src.models.domain import (
    Action,
    ActorUrn,
    CyclesResponse,
    EffectivePermissions,
    IamDataset,
    PathsResponse,
    ResourceUrn,
    ToxicCombinationsResponse,
)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # The driver connects lazily, so the API starts even if Neo4j is not up yet.
    app.state.driver = GraphDatabase.driver(
        settings.neo4j_uri, auth=(settings.neo4j_user, settings.neo4j_password)
    )
    yield
    app.state.driver.close()


app = FastAPI(
    title="edte-iam-service",
    version="0.1.0",
    description=(
        "Identity & Entitlement Resolver (security layer). Loads actors, roles and "
        "policies into Neo4j and answers who can access what, and through which roles."
    ),
    openapi_tags=[
        {"name": "IAM", "description": "Entitlement resolution and conflict detection"},
        {"name": "System", "description": "Service health"},
    ],
    lifespan=lifespan,
)


@app.exception_handler(ServiceUnavailable)
@app.exception_handler(AuthError)
async def neo4j_unavailable(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": f"Neo4j is not available: {exc}"})


def get_driver(request: Request) -> Driver:
    return cast(Driver, request.app.state.driver)


DriverDep = Annotated[Driver, Depends(get_driver)]

_UNAVAILABLE: dict[int | str, dict[str, Any]] = {
    503: {"description": "Neo4j is not reachable"}
}


@app.get("/health", tags=["System"], summary="Service health check")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post(
    "/api/v1/iam/ingest",
    response_model=IngestSummary,
    tags=["IAM"],
    summary="Ingest users, roles and policies",
    responses={**_UNAVAILABLE, 422: {"description": "A record failed validation"}},
)
def ingest(dataset: IamDataset, driver: DriverDep) -> IngestSummary:
    """Write a batch of actors, roles and grants. Safe to call repeatedly: every write is
    a MERGE on the URN, so re-loading the same data creates no duplicates. The response
    also lists any circular role inheritance found in the graph."""
    return ingest_dataset(driver, dataset)


@app.get(
    "/api/v1/iam/actors/{actor_urn}/effective-permissions",
    response_model=EffectivePermissions,
    tags=["IAM"],
    summary="Effective permissions of an actor",
    responses={**_UNAVAILABLE, 404: {"description": "Unknown actor"}},
)
def get_effective_permissions(actor_urn: ActorUrn, driver: DriverDep) -> EffectivePermissions:
    """Everything the actor can do, including permissions inherited through role chains.
    Each permission lists the delegation chain (shortest one if there are several)."""
    if not actor_exists(driver, actor_urn):
        raise HTTPException(status_code=404, detail=f"Actor not found: {actor_urn}")
    return EffectivePermissions(
        actor_urn=actor_urn, permissions=effective_permissions(driver, actor_urn)
    )


@app.get(
    "/api/v1/iam/paths",
    response_model=PathsResponse,
    tags=["IAM"],
    summary="Access paths from an actor to a resource",
    responses={**_UNAVAILABLE, 404: {"description": "Unknown actor"}},
)
def get_paths(actor_urn: ActorUrn, resource_urn: ResourceUrn, driver: DriverDep) -> PathsResponse:
    """Every simple path from the actor, through roles, to the resource (shortest first).
    An empty list means the actor has no access to the resource."""
    if not actor_exists(driver, actor_urn):
        raise HTTPException(status_code=404, detail=f"Actor not found: {actor_urn}")
    return PathsResponse(
        actor_urn=actor_urn,
        resource_urn=resource_urn,
        paths=find_paths(driver, actor_urn, resource_urn),
    )


@app.get(
    "/api/v1/iam/conflicts/cycles",
    response_model=CyclesResponse,
    tags=["IAM"],
    summary="Circular role inheritance",
    responses=_UNAVAILABLE,
)
def get_cycles(driver: DriverDep) -> CyclesResponse:
    """Groups of roles that inherit from each other in a circle. Safe on circular data."""
    return CyclesResponse(cycles=detect_cycles(driver))


_RESOURCE_URN: TypeAdapter[str] = TypeAdapter(ResourceUrn)

RuleQuery = Annotated[
    str,
    Query(
        description="ACTION:resource_urn",
        examples=["WRITE:urn:resource:billing_db:table:payments"],
    ),
]


def parse_rule(name: str, rule: str) -> tuple[Action, str]:
    action, _, resource = rule.partition(":")
    try:
        return Action(action), _RESOURCE_URN.validate_python(resource)
    except (ValueError, ValidationError) as exc:
        raise HTTPException(
            status_code=422, detail=f"{name} must be ACTION:resource_urn, got: {rule}"
        ) from exc


@app.get(
    "/api/v1/iam/conflicts/toxic-combinations",
    response_model=ToxicCombinationsResponse,
    tags=["IAM"],
    summary="Actors holding two conflicting permissions",
    responses={**_UNAVAILABLE, 422: {"description": "Malformed rule"}},
)
def get_toxic_combinations(
    rule_a: RuleQuery, rule_b: RuleQuery, driver: DriverDep
) -> ToxicCombinationsResponse:
    """Actors who hold both rules, directly or through inherited roles."""
    actors = toxic_combinations(
        driver, parse_rule("rule_a", rule_a), parse_rule("rule_b", rule_b)
    )
    return ToxicCombinationsResponse(rule_a=rule_a, rule_b=rule_b, actors=actors)
