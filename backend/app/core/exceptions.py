from collections.abc import Mapping
from http import HTTPStatus

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from app.core.logging import logger
from app.schemas.catalog import CatalogQuery


class CommerceError(HTTPException):
    """An HTTP error with a fixed, client-safe commerce message."""

    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        required_action: str | None = None,
        details: Mapping[str, int | str | None] | None = None,
        policy_category: str | None = None,
    ) -> None:
        super().__init__(status, detail=message)
        self.code = code
        self.required_action = required_action
        self.details = details
        self.policy_category = policy_category


def error_response(
    request: Request,
    status: int,
    code: str,
    message: str,
    headers: Mapping[str, str] | None = None,
    *,
    required_action: str | None = None,
    details: Mapping[str, int | str | None] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        headers={"Cache-Control": "no-store", **(headers or {})},
        content={
            "error": {
                "code": code,
                "message": message,
                "request_id": request.state.request_id,
                **({"required_action": required_action} if required_action else {}),
                **({"details": dict(details)} if details else {}),
            }
        },
    )


async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
    if isinstance(exc, CommerceError):
        return error_response(
            request,
            exc.status_code,
            exc.code,
            exc.detail,
            required_action=exc.required_action,
            details=exc.details,
        )
    try:
        status = HTTPStatus(exc.status_code)
        return error_response(
            request, status, status.name.lower(), status.phrase, headers=exc.headers
        )
    except ValueError:
        return error_response(request, exc.status_code, "http_error", "Request failed")


async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    message = "Request validation failed"
    if "catalogue" in getattr(request.scope.get("route"), "tags", ()):
        parameters = CatalogQuery.model_fields.keys() | {"dish_id", "restaurant_id"}
        errors = exc.errors()
        fields = sorted(
            {str(part) for error in errors for part in error["loc"] if part in parameters}
        )
        if fields:
            message = "Invalid catalogue parameters: " + ", ".join(fields)
        elif any(error["type"] == "extra_forbidden" for error in errors):
            message = "Unsupported catalogue query parameter"
        elif any(error["type"] == "value_error" for error in errors):
            message = "Catalogue minimum values must not exceed maximum values"
    return error_response(request, 422, "validation_error", message)


async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    logger.error(
        "request_failed",
        extra={"request_id": request.state.request_id, "error_type": type(exc).__name__},
    )
    return error_response(request, 500, "internal_error", "Internal server error")
