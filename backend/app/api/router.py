from fastapi import APIRouter

from app.api.routes.auth import router as auth_router
from app.api.routes.catalog import router as catalog_router
from app.api.routes.chat import router as chat_router
from app.api.routes.commerce import router as commerce_router
from app.api.routes.health import router as health_router
from app.api.routes.profiles import router as profiles_router
from app.api.routes.search import router as search_router
from app.api.routes.tokens import router as tokens_router

router = APIRouter(prefix="/api")
router.include_router(health_router)
router.include_router(auth_router)
router.include_router(chat_router)
router.include_router(profiles_router)
router.include_router(tokens_router)
router.include_router(catalog_router)
router.include_router(commerce_router)
router.include_router(search_router)
