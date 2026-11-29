# Run the forecast integration

Use the isolated validator and dedicated API database in
[the verification demo runbook](../VERIFICATION-DEMO.md). Start the API and
frontend from this directory in separate terminals.

```sh
PYTHONPATH=backend:. ../.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8003
```

```sh
VITE_QUANTITY_TRANSFER_SEPARATE_PAYER=true npm --prefix frontend run dev -- --host 127.0.0.1
```

1. Open `http://127.0.0.1:5175` and choose **Staff workspace → Distributor**
   to forecast a replenishment shipment. Choose **Vaccination centre** to
   preview redistribution between two centres.
2. Use two enrolled actors with distinct wallets and on-chain roles. The
   destination is a vaccination centre and does not need to sign. For the
   distributor demo, complete the manufacturer's dispatch and distributor receipt before
   preparing the forecast.
3. Under **Transfer a quantity of doses**, enter an unrecalled batch held by the
   source plus the destination centre's actor ID. Choose a batch eligible next
   month. A source with a few hundred doses and a destination with zero doses
   gives the planner room to suggest a move.
4. Choose **Preview forecast**. The page labels whether the estimate uses
   finalized Solana consumption or the saved synthetic demo history. The
   planner caps the shipment at the source's confirmed stock and the
   recipient's shortage before the selected batch expires. Centre-to-centre
   redistribution also reserves the source centre's estimated usage.
5. Choose **Review and prepare transfer**. The API reads confirmed inventory
   again and rejects a stale review. PostgreSQL records the reviewed forecast
   with the unsigned transfer request.
6. Simulate the plan, review the accounts and quantity, tick the approval box,
   and sign only when ready to change the local ledger. After confirmation,
   use the on-chain inventory panel to read the updated balances.

## Review transfer anomalies

After a quantity transfer confirms, keep its Batch ID selected and choose
**AI transfer anomaly review → Review confirmed transfers**. The API checks up
to 25 recent signatures for that batch, reads successful quantity-transfer
events directly from Solana, and ranks the records for staff review. Results
include the dose quantity, UTC days until expiry at the block time, and
transaction signature. The panel reports when recent transaction details are
unavailable. The review creates no wallet request or on-chain changes.

## Watch finalized training history update

The API polls Solana RPC every 15 seconds by default. Set
`ONCHAIN_AI_POLL_SECONDS` before launching the API to change that interval.
It uses finalized program events and reads the matching batch accounts
directly. A saved chain cursor prevents counting a signature and event twice.
Python trains the models locally and saves the training snapshot in
`.runtime/onchain-ai.joblib`. The status line above transfer review reports
the finalized slot, event counts, ready forecast series, and anomaly model ID.

- **Transfers.** With 20 or more finalized quantity transfers, the Isolation
  Forest learns from the earlier 80% of records. The newest records form a
  chronological holdout. A new eligible transfer changes the training snapshot
  on the next refresh. Unusual scores are priorities for staff review.
- **Consumption.** The usage forecast learns separately for each centre wallet
  and product from at least six consecutive closed months of observed
  consumption. It uses three prior months to predict usage and checks the
  latest closed month as a holdout before refitting. Opening stock and
  stockouts can affect observed usage. A newly closed month can update the
  forecast once its observations are available.
- **Demo fallback.** The page identifies synthetic training when a current
  on-chain model is unavailable for the selected action. It still reads
  the batch balances and recent transfers from the configured validator.

To regenerate the synthetic anomaly fallback, run from this copy:

```sh
PYTHONPATH=. ../.venv/bin/python -m ai.src.anomaly.localnet_transfer
```

The generated dataset is in `data/anomaly/localnet_transfers.csv`. The
model and evaluation JSON are in `ai/artifacts/anomaly/`. Restart the
integration API after regenerating the model.
