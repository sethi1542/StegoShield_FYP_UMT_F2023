"""Minimal FastAPI application for the StegoShield foundation milestone."""

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .accounts import current_user, require_origin
from .routes.auth import router as auth_router
from .routes.video import router as video_router

app = FastAPI(
    title="StegoShield API",
    version="0.1.0",
    description="Local-first API foundation for StegoShield.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "X-Payload-Media-Type"],
)

app.include_router(auth_router)
app.include_router(video_router, dependencies=[Depends(require_origin), Depends(current_user)])


@app.get("/health", tags=["health"])
def health_check() -> dict[str, str]:
    """Report that the API process is responsive."""
    return {"status": "ok", "service": "stegoshield-api"}
