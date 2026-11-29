"""FastAPI entry point for the vaccine supply-chain prototype."""

import asyncio
from contextlib import asynccontextmanager, suppress
from uuid import uuid4

from fastapi import FastAPI, Request

from app.chain.client import LocalSolanaReadClient
from app.core.config import PROJECT_ROOT, settings
from app.onchain_ai import OnChainAi
from app.routes.health import router as health_router
from app.routes.public import router as public_router
from app.routes.staff import router as staff_router
from app.routes.chain_actions import router as chain_actions_router
from app.routes.transfer_anomalies import router as transfer_anomalies_router



@asynccontextmanager
async def lifespan(app: FastAPI):
    models = OnChainAi(
        LocalSolanaReadClient(settings.solana_rpc_url, settings.solana_program_id),
        PROJECT_ROOT / ".runtime" / "onchain-ai.joblib",
    )
    app.state.onchain_ai = models
    task = asyncio.create_task(models.run(settings.onchain_ai_poll_seconds))
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(
    lifespan=lifespan,
    title="Pentavalent Vaccine Supply Chain API",
    version="0.1.0",
    description=(
        "Local prototype API. Operational data is off-chain; confirmed Solana "
        "events remain the traceability source of truth."
    ),
)


@app.middleware("http")
async def add_request_id(request: Request, call_next):  # type: ignore[no-untyped-def]
    """Attach a correlation ID without trusting a client-supplied identifier."""

    request.state.request_id = str(uuid4())
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    return response


app.include_router(health_router, prefix="/api/v1")
app.include_router(public_router, prefix="/api/v1")
app.include_router(staff_router, prefix="/api/v1")
app.include_router(chain_actions_router, prefix="/api/v1")
app.include_router(transfer_anomalies_router, prefix="/api/v1")



@app.get("/api/v1/ai/on-chain-status")
async def onchain_ai_status(request: Request) -> dict:
    return request.app.state.onchain_ai.status()
