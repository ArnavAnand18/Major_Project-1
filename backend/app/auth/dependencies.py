"""Request identity dependencies for protected local staff routes."""

from uuid import UUID

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.db.dependencies import get_session
from app.models.entities import Actor


def require_active_actor(
    request: Request,
    actor_id: str | None = Header(default=None, alias="X-Actor-ID"),
    session: Session = Depends(get_session),
) -> Actor:
    """Resolve an explicitly supplied local actor ID; no secrets are accepted.

    This is deliberately a development-only identity boundary. It proves only
    that a known local actor was selected, not that a real person authenticated.
    """

    if actor_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "error": {
                    "code": "unauthenticated",
                    "message": "X-Actor-ID is required for staff routes.",
                    "request_id": getattr(request.state, "request_id", "unknown"),
                }
            },
        )
    try:
        parsed_id = UUID(actor_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "error": {
                    "code": "unauthenticated",
                    "message": "X-Actor-ID must be a valid actor UUID.",
                    "request_id": getattr(request.state, "request_id", "unknown"),
                }
            },
        ) from exc
    actor = session.get(Actor, parsed_id)
    if actor is None or not actor.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "error": {
                    "code": "unauthenticated",
                    "message": "The supplied actor is not active.",
                    "request_id": getattr(request.state, "request_id", "unknown"),
                }
            },
        )
    return actor
