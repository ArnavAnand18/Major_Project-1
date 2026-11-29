"""Process-level health endpoints."""

from fastapi import APIRouter


router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
def live() -> dict[str, str]:
    """Confirm that the FastAPI process is running."""

    return {"status": "ok"}
