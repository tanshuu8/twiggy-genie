from fastapi import APIRouter, Request, Response

from app.infrastructure.readiness import Readiness
from app.schemas.health import HealthResponse, ReadinessResponse

router = APIRouter(tags=["health"])


@router.get("/health")
async def health(response: Response) -> HealthResponse:
    response.headers["Cache-Control"] = "no-store"
    return HealthResponse()


@router.get("/ready", responses={503: {"model": ReadinessResponse}})
async def ready(request: Request, response: Response) -> ReadinessResponse:
    readiness: Readiness = request.app.state.readiness
    result = await readiness.check()
    result.search = await request.app.state.search.capabilities(result.dependencies)
    response.headers["Cache-Control"] = "no-store"
    if result.status == "not_ready":
        response.status_code = 503
    return result
