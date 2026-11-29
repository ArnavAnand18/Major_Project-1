# Pentavalent Vaccine Supply Chain Management System

Local prototype for transparent Pentavalent vaccine batch traceability, AI-assisted operational review, and a controlled Solana Sealevel benchmark.

## Current status

Environment and project scaffolding are in progress. No application features, database schema, frontend, or smart contract have been implemented yet.

## Confirmed stack

| Layer | Technology |
|---|---|
| Frontend | React + TypeScript + Vite |
| Backend | FastAPI + Python |
| Database | PostgreSQL + SQLAlchemy + Alembic |
| AI/ML | Pandas + scikit-learn |
| Blockchain | Anchor/Rust + local Solana validator |

## Local setup already verified

- PostgreSQL 16 is running with separate development and test databases.
- Python dependencies are isolated in `.venv/` and pinned in `requirements.lock`.
- Rust, Anchor, and a compatible local Solana validator are installed.

Activate the Python environment before running future backend, AI, or test commands:

```bash
source .venv/bin/activate
```

For the local wallet demonstration, run the FastAPI backend on port `8001`.
Port `8000` may be allocated by the local Solana validator.

```bash
uvicorn backend.app.main:app --reload --port 8001
```

Browser wallets normally advertise Devnet rather than `solana:localnet`. For
this local-only prototype, the frontend uses the wallet's Devnet identity for
discovery while its RPC endpoint remains the local validator at
`http://127.0.0.1:8899`. Use a disposable development wallet; never import or
enter a production secret phrase into the application.

## Project layout

```text
ai/          AI models, feature preparation, and recommendation rules
backend/     FastAPI application, database access, and tests
benchmark/   Synthetic serial-versus-Sealevel benchmark
data/        Simulated-data generators and fixtures
docs/        Domain, API, architecture, and evaluation documentation
frontend/    React + TypeScript + Vite application
infra/       Local service and environment configuration
solana/      Anchor program and Solana client code
tests/       Cross-service integration and browser end-to-end tests
```

## Guardrails

- Use simulated, non-sensitive data only.
- Keep patient, clinical, and detailed private transport data off-chain.
- Treat AI output as staff decision support, not automatic action.
- Do not store credentials in Git; `.env` is ignored.
- See `Roadmap.md` for ordered work and `important.md` for decisions and open questions.
