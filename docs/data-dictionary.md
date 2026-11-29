# Simulated Data Dictionary

**Status:** Initial deterministic fixture specification  
**Data classification:** Simulated, non-sensitive, local prototype data only

## Reproducibility settings

| Item | Value |
|---|---|
| Seed | `20261021` |
| Reference date | 2026-10-21 |
| Demand history | 24 monthly periods, 2024-11-01 through 2026-10-01 |
| Vaccination centres | 10 simulated centres |
| Product code | `PENTAVALENT` |

Run `.venv/bin/python -m data.generators.generate_simulated_data` from the project root to regenerate the fixture CSV files and `manifest.json`.

## Fixture tables

| File / table | Purpose | Key fields |
|---|---|---|
| `actors.csv` / `actors` | Simulated supply-chain organisations | `id`, `role`, `display_name` |
| `batches.csv` / `batches` | Indexed simulated batch state | `batch_id`, `pda_address`, dates, initial quantity, custodian |
| `custody_transfers.csv` / `custody_transfers` | Simulated confirmed custody history | origin/destination, quantity, expiry-days snapshot, requested/confirmed time, event identity |
| `operational_checkpoints.csv` / `operational_checkpoints` | Manual external checkpoint examples | stage, captured time, temperature/status, optional evidence context |
| `inventory.csv` / `inventory` | Current simulated centre stock | centre, batch, usable/incoming quantity, reorder level |
| `demand_history.csv` / `demand_history` | Monthly simulated doses used | centre, period, doses used, stockout flag, calendar month |

## Known evaluation scenarios

| Scenario | Fixture identifier | Meaning |
|---|---|---|
| Long transfer | `chain_event_id = known-long-transfer-001` | A synthetic 96-hour distributor-to-centre transfer for anomaly-detection evaluation. It is not proof of a real delay or vaccine problem. |
| Near-expiry surplus | `batch_id = PENTA-NEAR-EXPIRY-001` at Simulated Vaccination Centre 01 | 850 usable doses with expiry 2026-11-15 relative to reference date 2026-10-21. Used to test staff-reviewed redistribution logic. |

## Assumptions and limits

- Quantities represent whole doses and are synthetic.
- `confirmed_at - requested_at` is a simulated transfer-duration proxy; it does not prove real transport time.
- Manual checkpoint values represent staff-entered observations, not IoT readings or continuous temperature evidence.
- A stockout flag represents a simulated stock condition. It does not refer to any real vaccination centre or patient.
- These CSV files support later loading and testing. They are not automatically inserted into PostgreSQL yet.
