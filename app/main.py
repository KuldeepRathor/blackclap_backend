from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.core.cache.redis_cache import cache
from app.core.config.settings import settings
from app.core.websocket.pubsub import pubsub
from app.modules.account.router import router as account_router
from app.modules.admin.router import router as admin_router
from app.modules.auth.router import router as auth_router
from app.modules.chat.router import router as chat_router
from app.modules.comments.router import router as comments_router
from app.modules.follows.router import router as follows_router
from app.modules.likes.router import router as likes_router
from app.modules.media.router import router as media_router
from app.modules.moderation.router import router as moderation_router
from app.modules.notifications.router import router as notifications_router
from app.modules.posts.router import router as posts_router
from app.modules.realtime.router import router as realtime_router
from app.modules.saves.router import router as saves_router
from app.modules.search.router import router as search_router
from app.modules.uploads.router import router as uploads_router
from app.modules.users.router import router as users_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    await pubsub.start()
    await cache.start()
    try:
        yield
    finally:
        await cache.stop()
        await pubsub.stop()


app = FastAPI(
    title="BlackClap API",
    version="1.0.0",
    # Interactive API docs are dev-only — in production they'd publish the
    # full endpoint map (admin routes included) to anyone.
    docs_url="/api/v1/docs" if settings.DEBUG else None,
    redoc_url="/api/v1/redoc" if settings.DEBUG else None,
    openapi_url="/api/v1/openapi.json" if settings.DEBUG else None,
    lifespan=lifespan,
)

# CORS Middleware — restricted to known web origins. The mobile app is
# unaffected (CORS only applies to browsers). Auth uses Bearer tokens, not
# cookies, so credentialed cross-origin requests are unnecessary.
_cors_origins = [
    origin.strip()
    for origin in settings.CORS_ALLOWED_ORIGINS.split(",")
    if origin.strip()
]
if settings.DEBUG:
    _cors_origins += ["http://localhost:3000", "http://127.0.0.1:3000"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)

# Static files serving (dev local-upload emulator only — never mounted in prod)
if settings.DEBUG:
    app.mount("/static", StaticFiles(directory="static"), name="static")

# Include Routers
app.include_router(auth_router, prefix="/api/v1")
app.include_router(users_router, prefix="/api/v1")
app.include_router(media_router, prefix="/api/v1")
app.include_router(uploads_router, prefix="/api/v1")
app.include_router(posts_router, prefix="/api/v1")
app.include_router(follows_router, prefix="/api/v1")
app.include_router(likes_router, prefix="/api/v1")
app.include_router(comments_router, prefix="/api/v1")
app.include_router(saves_router, prefix="/api/v1")
app.include_router(search_router, prefix="/api/v1")
app.include_router(chat_router, prefix="/api/v1")
app.include_router(realtime_router, prefix="/api/v1")
app.include_router(moderation_router, prefix="/api/v1")
app.include_router(notifications_router, prefix="/api/v1")
app.include_router(admin_router, prefix="/api/v1")

# Public browser-facing account-deletion pages (served at the site root, no
# /api/v1 prefix) — required for the Google Play Data Deletion policy.
app.include_router(account_router)


@app.get("/")
async def root() -> dict[str, str]:
    return {"message": "Welcome to BlackClap API", "version": "1.0.0"}


@app.get("/api/v1/health")
async def health_check() -> dict[str, str]:
    return {"status": "healthy"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
