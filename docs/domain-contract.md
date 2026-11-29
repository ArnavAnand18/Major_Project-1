# Shared Domain Contract

**Status:** Implemented baseline plus Inventory-PDA foundation; remaining Phase 5A direct-public-proof extension pending  
**Last updated:** 2026-11-13

## 1. What this contract solves

Every layer must use the same meaning for a vaccine batch, custody transfer, role, expiry date, and recommendation.

```text
Authorised staff event
        ↓
Wallet signs a role-authorised Solana instruction
        ↓
Solana records permitted batch/custody state change
        ↓
Indexer copies confirmed event into PostgreSQL
        ↓
Dashboard, AI, and staff review use PostgreSQL projection

Consumer QR verification reads and validates public Solana accounts directly.
```

Solana is the traceability source of truth. PostgreSQL is the query-friendly operational projection. A database update must never be presented as an accepted custody change until the related Solana transaction is confirmed. A consumer-facing result must not treat a PostgreSQL copy as cryptographic proof.

## 2. Terms

| Term | Meaning |
|---|---|
| **Batch** | One manufacturing lot of Pentavalent vaccine. It is the smallest on-chain traceability unit. |
| **Batch ID** | Human-readable unique identifier for a batch. It appears in QR verification and off-chain records. |
| **Batch PDA** | The Solana program-controlled account for one batch. |
| **Custody** | Which authorised supply-chain wallet is currently responsible for the recorded batch. It does not prove physical possession. |
| **Transfer** | A confirmed change from the current custodian to the next custodian. |
| **Recall** | A manufacturer/admin status flag warning that the batch must not be used. |
| **Operational projection** | PostgreSQL records copied from confirmed chain events plus private operational data. |
| **Recommendation** | Staff-reviewable advice; it never moves stock by itself. |

## 3. Actors and permissions

### Physical supply chain

```text
Manufacturer → Distributor / Warehouse → Vaccination Centre
```

### System actors

| Actor | Main responsibility | Can change on-chain batch state? | Public/private access |
|---|---|---:|---|
| Manufacturer | Creates a batch and initiates the first custody record. | Yes: register; recall according to policy. | Authorised private view. |
| Distributor / warehouse | Receives and transfers batches in transit/storage. | Yes: only while current custodian. | Authorised private view. |
| Vaccination centre / authorised clinician | Receives batches, tracks usable stock, records a vial opening, and records dose consumption. | Yes: only under the program's quantity, expiry, recall, and open-vial rules. | Authorised private view; selected aggregate/status fields may be public. |
| Administrator | System oversight, especially exceptional recall action. | Yes: recall only, after final authority design. | Authorised private view. |
| Consumer / public verifier | Checks a QR code or batch ID directly against Solana RPC. | No. | Read-only public chain-derived summary only. |

### Permission matrix

| Action | Manufacturer | Distributor | Vaccination centre | Administrator | Public verifier |
|---|:---:|:---:|:---:|:---:|:---:|
| Register batch | Yes | No | No | No | No |
| Transfer custody | Only if current custodian | Only if current custodian | Only if current custodian | No | No |
| Mark recalled | Yes | No | No | Yes | No |
| Read authorised history/inventory | Own/authorised scope | Own/authorised scope | Own/authorised scope | Yes | No |
| Add external checkpoint | Authorised scope | Authorised scope | Authorised scope | Yes | No |
| Record vial opening | No | No | Yes | No | No |
| Record dose consumption | No | No | Yes | No | No |
| Review AI/recommendation | Yes | Yes | Yes | Yes | No |
| Approve redistribution recommendation | Proposed: authorised staff only | Proposed: authorised staff only | Proposed: authorised staff only | Yes | No |
| Public verification | Yes | Yes | Yes | Yes | Yes |

**Report-confirmed:** manufacturer registration, current-custodian transfer, manufacturer/admin recall, and public verification.  
**Proposal:** the exact operational approval policy for redistribution will be finalised before its feature is built.

### Report-defined Solana instruction names

| Instruction | Meaning in this contract |
|---|---|
| `register_batch` | Manufacturer creates the Batch PDA and records immutable initial details. |
| `transfer_custody` | Current custodian changes `current_custodian` and emits a transfer event. |
| `set_recall` | Manufacturer or administrator changes recall status from false to true. |
| `verify_batch` | Read/query operation returning the permitted batch, expiry, recall, and custody-summary data. |

## 4. Batch lifecycle

```text
Registered
   ↓
In custody of manufacturer
   ↓ transfer
In custody of distributor / warehouse
   ↓ transfer
In custody of vaccination centre
   ↓
Quantity received/transferred/consumed through per-facility on-chain inventory accounts

At any recorded custody stage: administrator or manufacturer may set Recall = true.
```

### Lifecycle invariants

1. A batch ID maps to exactly one Batch PDA.
2. A batch can be registered once only.
3. Only the stored current-custodian wallet may transfer custody.
4. A transfer cannot choose the same current and destination custodian.
5. Initial quantity is positive; every recorded quantity is non-negative.
6. Manufacture date cannot be after expiry date.
7. Recall can only move from `false` to `true` in the MVP; unrecalling requires a separately approved future policy.
8. A recalled or expired batch may be displayed for traceability, but it must not be suggested for redistribution.
9. A public response contains no wallet addresses, exact route, private notes, patient data, or clinical data.
10. Consumer proof is read from validated program-owned Solana accounts, not trusted from a PostgreSQL projection.

## 5. Data ownership and visibility

### On-chain Batch account

| Field | Mutable? | Why it belongs on-chain | Visibility |
|---|:---:|---|---|
| `batch_id` | No | Links the account to a traceable manufacturing lot. | Public only through limited verifier response. |
| `product_code` | No | Identifies the product without patient data. | Public summary. |
| `manufacture_date` | No | Supports history and expiry checking. | Public summary. |
| `expiry_date` | No | Supports verification and expiry-aware rules. | Public summary. |
| `initial_quantity` | No | Preserves original recorded quantity. | Authorised view; not public by default. |
| `current_custodian` | Yes | Enforces who may transfer next. | Not exposed by public verifier. |
| `recall_status` | Yes, false → true | Critical safety/verification state. | Public summary. |
| `document_hash` | Optional, no | Links a non-sensitive external document without storing it. | Authorised view by default. |
| `activity_version` and activity counters | Yes | Count confirmed checkpoint, quantity-transfer, vial-opening, dose-consumption, custody, and recall lifecycle changes. They are also used by the local Sealevel study to create real batch-write contention. | Internal; not part of consumer verification. |
| `account_version` | No after creation | Enables safe account-layout evolution. | Internal. |

### Phase 5A on-chain accounts

| Account | Purpose | Public visibility |
|---|---|---|
| `Inventory` PDA | **Implemented foundation:** per-batch, per-facility record for available quantity, total received quantity, and version. Registration creates the manufacturer's first record; `transfer_quantity` moves positive stock between authorised facilities and creates a receiver record on first receipt. `consume_doses` decreases only an authorised centre's available quantity after on-chain safety checks. | Only approved aggregate/status policy; no staff identity or patient data. |
| `VialOpening` PDA | **Implemented foundation:** immutable record created only by a VaccinationCentre holding positive on-chain inventory. It stores batch, centre/opener, on-chain opened time, automatically calculated usable-until time, and `opened` status. `consume_doses` requires a matching unexpired opening. | Opened/usable-until status only. |
| `OpenVialPolicy` PDA | **Implemented:** administrator-controlled local-prototype duration in seconds. The opening instruction uses it with Solana `Clock` to calculate usable-until. It is configuration only, not clinical guidance. | Policy duration may be shown with a prototype/non-clinical label. |
| `TemperatureCheckpoint` PDA | **Implemented:** immutable manual temperature point observation with a public-safe stage and uppercase facility code such as `NCR-DIST-A`, never an address or staff identity. | Public stage/facility policy, time, temperature/status; no private notes or exact route. |

### Off-chain PostgreSQL records

| Dataset | Main fields | Why off-chain |
|---|---|---|
| `batches` | Batch/PDA index, current indexed state, chain signature/slot | Fast dashboard queries and reconciliation. |
| `transfers` | Origin/destination, recorded/requested times, quantity, expiry-days snapshot, chain event identity | Operational history and anomaly-model inputs. |
| `inventory` | Centre, batch, usable stock, reorder level, incoming quantity | Frequently updated; not public. |
| `demand_history` | Centre, period, doses used, stockout flag, calendar features | AI training/evaluation. |
| `operational_checkpoints` | Indexed manual storage/transport checks plus historical fixtures; checkpoint PDA/signature/event/slot when chain-confirmed | The report excludes live IoT proof; private notes/location remain off-chain. |
| `anomaly_results` | Risk level, model/data version, review status | Human review; not blockchain validity. |
| `forecasts` | Predicted demand, baseline/model MAE, model/data version | AI decision support. |
| `recommendations` | Source, destination, amount, expiry rationale, staff decision | Auditable staff review. |
| `benchmark_runs` | Synthetic accounts, conflict level, timings, mode, success/failure | Isolated Sealevel experiment. |

## 6. Event contract

| Event | Origin | Required payload | Result |
|---|---|---|---|
| `batch_registered` | Solana program | Batch ID/PDA, product, dates, quantity, manufacturer, document hash | Indexer creates/updates batch projection. |
| `custody_transferred` | Solana program | Batch ID/PDA, previous custodian, next custodian, transaction signature, slot | Indexer appends immutable transfer projection. |
| `batch_recalled` | Solana program | Batch ID/PDA, actor, transaction signature, slot | Indexer marks indexed batch recalled. |
| `temperature_checkpoint_recorded` | Solana program | Checkpoint PDA, batch PDA, custodian wallet, stage, capture time, temperature/status, optional evidence hash | Indexer creates an immutable operational projection. |
| `quantity_transferred` | Solana program | Batch/inventory PDAs, source/destination, quantity, resulting balances, signature/event identity | Indexer projects rebuildable operational balances. |
| `vial_opened` | Solana program | VialOpening PDA, batch, centre, opened time, usable-until time | Consumer verifier displays open-vial status. |
| `dose_consumed` | Solana program | Centre inventory PDA, batch, quantity, resulting balance, timestamp | Indexer projects internal consumption history; no patient record. |
| `anomaly_scored` | AI job | Transfer ID, risk, feature/model/data versions | Creates staff-review item. |
| `forecast_created` | AI job | Centre, period, prediction, model/data versions | Creates dashboard forecast. |
| `recommendation_created` | Rules service | Source/destination, quantity, shortage/surplus, expiry rationale | Creates staff-review item. |
| `recommendation_decided` | Authorised staff | Recommendation ID, approval/rejection, actor, timestamp | Records decision; does not transfer custody. |

## 7. Date, time, and quantity rules

| Rule | Design decision |
|---|---|
| Event timestamps | Store as timezone-aware UTC timestamps. Display in the user interface as Asia/Kolkata by default. |
| Expiry date | Store as ISO date (`YYYY-MM-DD`), not a timestamp. A batch remains eligible through the final second of that operational date in Asia/Kolkata; it is expired at the next local day boundary. |
| Manufacture date | Store as ISO date. |
| Quantities | Use non-negative whole-dose integers. Do not use floating-point numbers. |
| Batch ID | **Open implementation detail:** must be human-readable, immutable, globally unique for this prototype, and safe for QR use. The proposed PDA design hashes it before use as a seed. |
| Time ordering | A transfer’s recorded time cannot be earlier than batch registration in the operational projection. |

## 8. Manual cold-chain checkpoint rules

These are **simulated, staff-entered manual point observations**, not scanner or IoT readings. Each new observation is stored in its own immutable on-chain checkpoint PDA and read directly from Solana for verification. The local prototype has no hardware sensor, data logger, or live telemetry connection.

| Field | Rule |
|---|---|
| Checkpoint stages | Manufacturer release, distributor receipt, distributor dispatch, and vaccination-centre receipt. |
| Temperature value | One observed temperature in Celsius when it was recorded manually. The inclusive target range is 2.0–8.0 °C. |
| Status | `in_range` only for a supplied 2.0–8.0 °C value; `out_of_range` only for a supplied value below 2.0 °C or above 8.0 °C; `not_recorded` only when no value is supplied. |
| Supporting context | Optional non-sensitive evidence hash is on-chain. Private location label and staff notes stay off-chain and are not sent in the checkpoint transaction. |
| Safety meaning | An in-range entry means an authorised actor entered a simulated/manual value in range. It does not prove continuous storage temperature, sensor authenticity, potency, or clinical suitability. |
| Out-of-range or missing value | The UI must flag it for staff review. The system must not automatically declare the batch safe, unsafe, or clinically unusable. |

Private checkpoint details are authorised-only. A public verifier receives only the explicitly approved public checkpoint fields. A checkpoint PDA is immutable in this program: there is no update instruction, so later custody transfer cannot overwrite an older observation.

## 9. Public verifier contract

The public verifier may show only:

```text
Product name/code and batch ID
Expiry date and derived expiry status
Recall status
Approved distributor/facility visibility policy
Public immutable temperature history, including the stage/facility policy for any out-of-range entry
Vial-opened and usable-until status
```

It must not show:

```text
Wallet addresses
Private inventory/route details or demand forecasting
Exact location and private checkpoint notes
Staff identities and patient/clinical information
```

## 10. AI and redistribution boundaries

- Isolation Forest detects unusual **records**, not fraud or vaccine damage.
- Random Forest forecasts dose demand and is compared with a moving-average baseline using MAE.
- Expected shortage is: `predicted demand - (usable stock + confirmed incoming quantity)`.
- A recommendation needs positive shortage, eligible source surplus, non-expired/not-recalled stock, and an amount no greater than shortage or surplus.
- Staff approval is mandatory. Approval creates an auditable decision, not an automatic Solana transfer.

## 11. Open items before implementation

| ID | Question | Current proposal | Blocks |
|---|---|---|---|
| O-01 | How is a manufacturer/distributor/centre wallet enrolled? | Local allowlist/role registry for the prototype. | Final Anchor role constraints and app authentication. |
| O-02 | How is administrator recall authority represented? | Configuration PDA holding one local admin public key. | `set_recall` account constraints. |
| O-03 | Exact Batch ID pattern and maximum length? | Normalised manufacturer/lot string; hash it for PDA seed use. | PDA derivation and QR validation. |
| O-04 | Who can approve a redistribution recommendation? | Authorised receiving/sending-centre staff or administrator; never automatic. | Recommendation authorisation policy. |
| O-05 | Which Python Solana client library will FastAPI use? | Evaluate a maintained Python client compatible with Anchor/Solana 3.1.10. | Backend chain client. |
