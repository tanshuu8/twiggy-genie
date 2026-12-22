from typing import Literal

from pydantic import BaseModel

DependencyStatus = Literal["available", "unavailable", "not_configured"]


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


class Dependencies(BaseModel):
    postgresql: DependencyStatus
    redis: DependencyStatus
    elasticsearch: DependencyStatus


class SearchCapabilities(BaseModel):
    lexical: DependencyStatus
    semantic: Literal["disabled", "cold", "available", "unavailable"]
    cache: DependencyStatus
    mode: Literal["postgres", "lexical", "semantic", "hybrid"]


class ReadinessResponse(BaseModel):
    status: Literal["ready", "degraded", "not_ready"]
    dependencies: Dependencies
    search: SearchCapabilities | None = None
