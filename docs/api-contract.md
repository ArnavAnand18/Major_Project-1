# Planned API Contract

**Status:** The browser directly verifies public Batch, Inventory, checkpoint, and VialOpening accounts through local Solana RPC; it can also generate a public batch QR code and scan compatible QR image files. The backend provides unsigned wallet-action plans and AI/benchmark support only. A live enrolled-wallet end-to-end test remains pending.  
**Base path:** `/api/v1`  
**Source of rules:** `docs/domain-contract.md`

## 1. General conventions

| Topic | Rule |
|---|---|
| Format | JSON request and response bodies. |
| Authentication | Staff routes currently require `X-Actor-ID`, an active local actor UUID. This is a development-only identity selector, not production authentication. |
| Public access | Public verification is browser-side direct Solana RPC; it requires no application API call. |
| Timestamps | ISO 8601 UTC timestamps, for example `2026-10-21T12:00:00Z`. |
| Dates | ISO date strings, for example `2026-10-21`. |
| Quantities | Whole-dose integers. |
| IDs | Opaque UUID/string IDs except human-readable batch IDs. |
| Errors | `{ "error": { "code": "...", "message": "...", "request_id": "..." } }` |
| Chain actions | The API returns an audited `pending_signature` plan. The browser builds and simulates the instruction, requires explicit user approval, then asks the matched localnet wallet to sign and submit it. Localnet confirmation is shown separately; no indexer is required for direct account verification. |

## 2. Public verification

### Browser direct Solana-RPC verification

**Who can call it:** anyone.  
**Purpose:** QR/batch-ID verification without exposing operational data. The browser derives the Batch PDA from the batch ID, fetches program-owned accounts from local RPC, and validates the owner and Anchor discriminator before display. Generated QR codes carry only a public URL containing `?batch=<batch-id>`.

```json
{
  "batch_id": "PENTA-EXAMPLE-001",
  "product_code": "PENTAVALENT",
  "expiry_day": 20999,
  "recalled": false,
  "available_inventory": 500,
  "manual_checkpoint_count": 1,
  "opened_vial_count": 0
}
```

## 3. Staff traceability operations

| Endpoint | Role | Purpose | Expected chain state |
|---|---|---|---|
| `POST /chain-actions/register-batch` | Manufacturer | Validate and record an unsigned registration plan. | `pending_signature`; no chain change yet. |
| `GET /batches/{batch_id}` | Authorised staff | Read full permitted indexed batch view. | Read-only. |
| `GET /batches/{batch_id}/history` | Authorised staff | Read indexed custody history. | Read-only. |
| `POST /batches/{batch_id}/chain-actions/transfer` | Current custodian | Validate and record an unsigned full-custody transfer plan. | `pending_signature`; no chain change yet. |
| `POST /batches/{batch_id}/chain-actions/recall` | Original manufacturer/administrator | Validate and record an unsigned recall plan. | `pending_signature`; no chain change yet. |
| `POST /batches/{batch_id}/chain-actions/temperature-checkpoint` | Current custodian | Validate and record an unsigned immutable checkpoint-PDA plan. | `pending_signature`; no chain change yet. |
| `POST /batches/{batch_id}/chain-actions/vial-opening` | Vaccination centre | Generate a unique immutable vial-opening PDA plan using the configured prototype policy. | `pending_signature`; Solana checks centre inventory and recall state. |
| `POST /batches/{batch_id}/chain-actions/consume-doses` | Vaccination centre | Prepare aggregate dose consumption against a confirmed vial-opening PDA. | `pending_signature`; Solana checks quantity, expiry, recall, inventory, and usable-until time. |
| Centre inventory/vial status (frontend direct RPC) | Vaccination centre | Derive and fetch the centre's `Inventory` PDA and scan matching `VialOpening` accounts from the Solana program. | Browser verifies program owner, account discriminator, batch PDA, and centre wallet. No application API/database is used. |
| `POST /batches/{batch_id}/checkpoints` | Current custodian | Legacy route retained for a clear migration error. | Always `409 checkpoint_requires_chain_confirmation`; no write. |
| `GET /batches/{batch_id}/checkpoints` | Authorised staff | Read private indexed checkpoints. | Read-only projection of confirmed checkpoint events; historical fixture rows may lack chain metadata. |

### Registration request example

```json
{
  "batch_id": "PENTA-EXAMPLE-001",
  "product_code": "PENTAVALENT",
  "manufacture_date": "2026-10-01",
  "expiry_date": "2027-10-01",
  "initial_quantity": 500,
  "document_hash": "64-character optional non-sensitive SHA-256 hex digest"
}
```

### Transfer request example

```json
{
  "destination_actor_id": "b2a5fb48-2d05-4893-b348-a3c06c0c6a5c"
}
```

The implementation maps `destination_actor_id` to an active, authorised destination wallet. It does not accept arbitrary public keys from an untrusted client. The current Solana program represents custody as a full-batch change, so quantity is not accepted in this request.

### Unsigned chain-action response

Every current action endpoint records an off-chain audit event and returns a public action plan such as:

```json
{
  "request_id": "fbc12cee-e37e-4f37-86f2-5c3a7877c1c4",
  "action": "transfer_custody",
  "status": "pending_signature",
  "cluster": "localnet",
  "program_id": "489pznKdyZt6Z4C2tHy8GNrPmzYipAUnPSzTtGgV5NAv",
  "expected_signer_wallet": "<public wallet address>",
  "requires_wallet_signature": true,
  "instruction": "transfer_custody",
  "accounts": { "batch": "<PDA>", "current_custodian": "<public wallet>" },
  "args": {}
}
```

This response is not a signed transaction and does not mean the blockchain state changed. It includes no secret key, seed phrase, or signed payload.

### Temperature-checkpoint action-plan request example

```json
{
  "stage": "distributor_receipt",
  "captured_at": "2026-10-21T12:00:00Z",
  "temperature_c": 5.2,
  "status": "in_range",
  "evidence_hash": "64-character optional non-sensitive SHA-256 hex digest"
}
```

`temperature_c` is required for `in_range` and `out_of_range`; it must be omitted for `not_recorded`. The API accepts `in_range` only for values from 2.0 through 8.0 °C inclusive, requires whole-second UTC time, converts the value to integer tenths, and derives an immutable checkpoint PDA. The returned plan still needs a current-custodian wallet signature, confirmation, and indexing before the checkpoint is visible.

For this local prototype, only the active current custodian may create a checkpoint plan, matching the on-chain program. Any active staff actor may read the private staff batch/history/checkpoint routes; a public verifier cannot access them. Private `location_label` and `notes` are deliberately not included in the new chain action.

## 4. Inventory and decision-support operations

| Endpoint | Role | Purpose |
|---|---|---|
| `GET /inventory` | Authorised staff | Filtered usable/incoming stock view. |
| `POST /inventory/updates` | Authorised centre staff | Record permitted off-chain inventory update. |
| `GET /alerts/anomalies` | Authorised staff | List anomaly review items. |
| `GET /forecasts` | Authorised staff | List current centre-demand forecasts and model metadata. |
| `GET /recommendations` | Authorised staff | List pending/decided redistribution recommendations. |
| `POST /recommendations/{id}/decision` | Authorised approver | Record approve/reject decision only. |

## 5. Service and operational endpoints

| Endpoint | Audience | Purpose |
|---|---|---|
| `GET /health/live` | Local process manager | Process is running. |
| `GET /health/ready` | Local process manager | PostgreSQL, Solana RPC, and indexer dependencies are ready. |
| `GET /meta/chain-status` | Authorised staff | Latest indexed slot, indexer lag, and chain-connection state. |

## 6. Required rejection cases

| Condition | HTTP direction | Example error code |
|---|---:|---|
| Missing/invalid staff identity | 401 | `unauthenticated` |
| Role lacks permission | 403 | `forbidden` |
| Invalid request field | 422 | `validation_error` |
| Unknown batch | 404 | `batch_not_found` |
| Duplicate batch ID | 409 | `batch_already_exists` |
| Caller is not current custodian | 403 | `not_current_custodian` |
| Batch recalled/expired for recommendation | 409 | `batch_ineligible` |
| Chain confirmation pending | 202 | `pending_confirmation` |
| Chain transaction rejected | 409/502 | `chain_transaction_failed` |

## 7. Explicit non-goals

- No endpoint accepts or returns a private key or seed phrase.
- No public endpoint returns inventory, staff, transport, patient, or clinical data.
- No recommendation endpoint automatically sends a custody transfer.
- No API claim proves physical vaccine handling, temperature compliance, potency, or clinical suitability.
