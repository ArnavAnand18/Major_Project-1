"""Unauthenticated, privacy-safe batch verification routes."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.db.dependencies import get_session
from app.models.entities import Batch, CustodyTransfer


INDIA_TIMEZONE = ZoneInfo("Asia/Kolkata")

router = APIRouter(prefix="/public", tags=["public verification"])


class PublicBatchVerification(BaseModel):
    """The intentionally limited public view defined in the API contract."""

    batch_id: str
    product_code: str
    expiry_date: date
    expiry_status: str
    recall_status: bool
    custody_history_recorded: bool


def public_expiry_status(expiry_date: date, today: date) -> str:
    """Apply the documented Asia/Kolkata operational-date expiry convention."""

    return "expired" if expiry_date < today else "valid"


@router.get("/batches/{batch_id}", response_model=PublicBatchVerification)
def verify_batch(
    batch_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> PublicBatchVerification:
    """Return an approved public summary of one indexed batch.

    This read does not submit a transaction or reveal the batch PDA, wallets,
    stock, staff, routes, or cold-chain checkpoint details.
    """

    batch = session.scalar(select(Batch).where(Batch.batch_id == batch_id))
    if batch is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error": {
                    "code": "batch_not_found",
                    "message": "No indexed batch matches this batch ID.",
                    "request_id": getattr(request.state, "request_id", "unknown"),
                }
            },
        )

    history_exists = session.scalar(
        select(exists().where(CustodyTransfer.batch_id == batch.id))
    )
    return PublicBatchVerification(
        batch_id=batch.batch_id,
        product_code=batch.product_code,
        expiry_date=batch.expiry_date,
        expiry_status=public_expiry_status(
            batch.expiry_date, datetime.now(INDIA_TIMEZONE).date()
        ),
        recall_status=batch.recall_status,
        custody_history_recorded=bool(history_exists),
    )
