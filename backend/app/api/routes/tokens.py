from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.api.identity import AppSettings, CookieMutation, CookieUser, Db, no_store, request_peer
from app.core.identity import TokenPurpose
from app.schemas.identity import (
    EvaluationProfile,
    EvaluationToken,
    TokenCreate,
    TokenCreated,
    TokenMetadata,
)
from app.services import accounts, evaluation
from app.services.auth_limits import enforce_rate_limit

router = APIRouter(tags=["tokens"], dependencies=[Depends(no_store)])


@router.post("/mcp/tokens", status_code=201)
async def create_token(
    data: TokenCreate, db: Db, user: CookieMutation, settings: AppSettings
) -> TokenCreated:
    token, raw = await accounts.issue_api_token(
        db, user, TokenPurpose.MCP, data.label, settings.mcp_token_ttl_seconds
    )
    await db.commit()
    return TokenCreated(token=raw, metadata=TokenMetadata.model_validate(token))


@router.get("/mcp/tokens")
async def list_tokens(db: Db, user: CookieUser) -> list[TokenMetadata]:
    return [TokenMetadata.model_validate(row) for row in await accounts.list_api_tokens(db, user)]


@router.delete("/mcp/tokens/{token_id}", status_code=204)
async def revoke_token(token_id: UUID, db: Db, user: CookieMutation) -> None:
    await accounts.revoke_api_token(db, user, token_id)


@router.post("/eval/token")
async def evaluation_token(
    data: EvaluationProfile, request: Request, db: Db, settings: AppSettings
) -> EvaluationToken:
    await enforce_rate_limit(
        db,
        settings.auth_rate_window_seconds,
        ((f"evaluation:{request_peer(request)}", settings.auth_eval_rate_limit),),
    )
    return EvaluationToken(
        token=await evaluation.create_evaluation_identity(db, data, settings.eval_token_ttl_seconds)
    )
