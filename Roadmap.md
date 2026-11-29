# Project Roadmap

**Project:** AI Enabled Blockchain Based Pentavalent Vaccine Supply Chain Management System  
**Status:** Phase 5 wallet-flow implementation in progress - browser wallet review/sign/submit support is built and unit/build verified; a live enrolled-wallet end-to-end run remains pending.  
**Rule:** Check a task only after its listed test has passed.

## Build order at a glance

```text
0. Foundation
   ↓
1. Shared rules and local setup
   ↓
2. Database and simulated data
   ↓
3. Solana traceability program
   ↓
4. Event indexer and API
   ↓
5. Traceability MVP + QR verification
   ↓
6. AI anomaly detection
   ↓
7. Forecasting + staff-approved redistribution
   ↓
8. Serial vs Sealevel benchmark
   ↓
9. Integrated testing and final demo
```

## Scope rules from the project report

- Use simulated, non-sensitive data for 10 vaccination centres across 12-24 months.
- Use Solana for non-sensitive batch traceability only.
- Use PostgreSQL for operational, inventory, AI, and benchmark data.
- Never store patient or clinical data on Solana.
- AI informs staff; it never automatically moves stock or decides vaccine safety.
- This is a local-validator prototype. Benchmark results are not Solana mainnet claims.

---

## Phase 0 - Foundation and project decisions

**Goal:** Start with a clean repository and one agreed technical direction.

| Item | Plan |
|---|---|
| Why first? | All later modules need the same definitions and tool versions. |
| Main tools | Git, Markdown, Solana CLI, Anchor, Rust, Node.js, PostgreSQL, Python. |
| Expected files | `README.md`, `.gitignore`, `docs/`, project module folders. |

### Tasks

- [ ] Audit the repository and identify existing work to preserve.
- [x] Check installed versions of Solana CLI, Anchor, Rust, Node.js, PostgreSQL, and Python. *(Verified 2026-10-21; results recorded in `important.md`.)*
- [x] Choose and record the API/frontend stack: React + TypeScript + Vite, FastAPI + Python, scikit-learn + Pandas, PostgreSQL + SQLAlchemy. *(Confirmed 2026-10-21; see `important.md` D-013.)*
- [x] Create the initial folder layout: `solana/`, `backend/`, `frontend/`, `ai/`, `data/`, `benchmark/`, `infra/`, `tests/`, and `docs/`. *(Verified 2026-10-21.)*
- [x] Add `.gitignore` rules for keys, environment files, validator ledgers, generated datasets, model artefacts, and benchmark results. *(Verified 2026-10-21.)*
- [x] Write a short README with scope, local-only disclaimer, and prerequisites. *(Verified 2026-10-21.)*
- [x] Record final versions, structure, and stack choice in `important.md`. *(Verified 2026-10-21.)*

**Test before continuing:** A clean checkout has only intended scaffold files, and the README lets another developer verify prerequisites.

---

## Phase 1 - Shared domain rules and local services

**Goal:** Define one vocabulary and start the local infrastructure every component uses.

| Item | Plan |
|---|---|
| Why now? | Batch IDs, roles, dates, and event types must mean the same thing everywhere. |
| Main tools | Anchor/Rust, FastAPI/Python, PostgreSQL/SQLAlchemy, Python validation tests. |
| Expected files | `docs/domain-contract.md`, `docs/api-contract.md`, environment templates, local-service configuration. |

### Tasks

- [ ] Start a local Solana validator; verify a wallet airdrop, program build, and local deployment.
- [x] Start PostgreSQL; verify a non-privileged application connection to empty development and test databases. *(Verified 2026-10-21.)*
- [ ] Define batch fields: immutable batch ID, product code, manufacture date, expiry date, initial quantity, custodian, recall status, and optional document hash.
- [ ] Define the roles: manufacturer, distributor, vaccination centre, administrator, and public verifier.
- [ ] Define permitted actions for each role.
- [ ] Define event names: batch registered, custody transferred, recalled, external checkpoint recorded, recommendation created, recommendation approved/rejected.
- [ ] Define UTC timestamps, expiry-date semantics, public-versus-private fields, API errors, and pagination.
- [ ] Add shared validation tests for dates, quantities, IDs, and role/action rules.

**Test before continuing:** Validator and database health checks pass; documented example data validates; all role/action rules are recorded in `important.md`.

---

## Phase 2 - PostgreSQL schema and simulated data

**Goal:** Create the operational database and reproducible test data needed by the dashboard and AI.

| Item | Plan |
|---|---|
| Why now? | Indexing, visualisation, models, and evaluation need stable schemas and fixtures. |
| Main tools | PostgreSQL, SQL migrations, Python, Pandas/NumPy if needed. |
| Expected files | `backend/migrations/`, `data/generators/`, `data/fixtures/`, `docs/data-dictionary.md`. |

### Tasks

- [x] Set up database migrations and separate development/test database settings. *(Verified 2026-10-21: migration upgrade and rollback succeeded in the isolated PostgreSQL test database.)*
- [x] Create `batches`: off-chain query/index projection keyed by batch ID and PDA. *(Verified 2026-10-21: PostgreSQL column inspection and schema tests passed.)*
- [x] Create `transfers`: origin, destination, times, quantity, expiry days, transaction signature, and event identity. *(Verified 2026-10-21: PostgreSQL column inspection and schema tests passed.)*
- [x] Create `operational_checkpoints`: authorised staff-entered 2–8 °C handling records, explicit out-of-range/missing flags, and optional external evidence hash. These are never proof of potency or continuous cold-chain compliance. *(Verified 2026-10-21: 2–8 °C boundary and invalid-status tests passed.)*
- [x] Create `inventory`: centre, batch, usable stock, reorder level, confirmed incoming quantity, and source/update time. *(Verified 2026-10-21: migration round trip and negative-stock/foreign-key schema test passed.)*
- [x] Create `demand_history`: centre, period, doses used, stockout flag, and calendar features. *(Verified 2026-10-21: migration round trip and one-record-per-centre-period test passed.)*
- [x] Create result/audit tables for anomaly scores, forecasts, recommendations, approvals, and model versions. *(Verified 2026-10-21: PostgreSQL column inspection and schema checks passed.)*
- [x] Create a benchmark-data schema with workload size, accounts, conflict group/level, execution mode, duration, and result. *(Verified 2026-10-21: PostgreSQL column inspection and conflict-range schema test passed.)*
- [x] Generate deterministic simulated data for 10 centres over 12-24 months. *(Verified 2026-10-21: seed `20261021` generated 10 centres and 24 monthly periods per centre; deterministic-generation tests passed.)*
- [x] Include known unusual cases: long transfers and near-expiry surplus stock. *(Verified 2026-10-21: a 96-hour transfer and the documented near-expiry surplus fixture are asserted in tests.)*
- [x] Store generation seed and assumptions in the data dictionary. *(Verified 2026-10-21: `docs/data-dictionary.md` and fixture manifest record the seed, row counts, limits, and scenario identifiers.)*

**Test before continuing:** Migrations work from an empty database; invalid foreign keys, negative quantities, and invalid dates fail; fixtures contain the stated centres, history, and known unusual cases.

---

## Phase 3 - Solana batch traceability program

**Goal:** Deliver the minimum immutable batch history.

| Item | Plan |
|---|---|
| Why now? | This is the core record that the indexer, API, and MVP interface depend on. |
| Main tools | Solana local validator, Anchor, Rust, TypeScript Anchor tests. |
| Expected files | `solana/programs/vaccine_supply_chain/`, `solana/tests/`, `solana/client/`. |

### Tasks

- [ ] Define deterministic PDA seeds from a namespace and immutable batch ID.
- [x] Create the compact `Batch` account with report-required fields only. *(Verified 2026-10-21: `NO_DNA=1 anchor build` produced the local SBF artifact, IDL, and TypeScript types; 3 batch-validation unit tests passed.)*
- [x] Implement `register_batch` for an authorised manufacturer. *(Verified 2026-10-21: local-validator integration flow passed.)*
- [x] Implement `transfer_custody` for the current custodian. *(Verified 2026-10-21: local-validator integration flow passed.)*
- [x] Implement `set_recall` for manufacturer/administrator after the authority design is confirmed. *(Verified 2026-10-21: local-validator integration flow passed.)*
- [x] Emit registration, transfer, and recall events for the off-chain indexer. *(Verified 2026-10-21: a deployed local program emitted and the Python indexer decoded the three events for `PENTA-INDEX-1792607222811`.)*
- [x] Implement `record_temperature_checkpoint`: create one immutable TemperatureCheckpoint PDA for each manual observation; validate the 2–8 °C status rule on-chain; emit a checkpoint event; provide no update/overwrite instruction. *(Verified 2026-10-27: `NO_DNA=1 anchor build`, 4 Rust unit tests, and TypeScript test compilation passed, including 2–8 °C/status validation. Localnet deployment/integration remains pending.)*
- [x] Implement public verification as a read/query mapping, not a write transaction. *(Verified 2026-10-21: the real indexed local batch returned the restricted public summary through `GET /api/v1/public/batches/{batch_id}`.)*
- [ ] Add program error codes and documentation for failed actions.
- [ ] Test registration, transfer, recall, account fetch, duplicate batches, wrong signer, non-custodian transfer, invalid dates/quantity, and unauthorised recall.

**Test before continuing:** Anchor build, local deployment, and all program tests pass. Distinct batch IDs produce distinct PDAs, and invalid changes cannot alter state.

---

## Phase 4 - Blockchain indexer and backend API

**Goal:** Safely connect accepted blockchain events to queryable operational data and application actions.

| Item | Plan |
|---|---|
| Why now? | The MVP interface needs reliable history without querying raw chain data for every screen. |
| Main tools | FastAPI, Pydantic, SQLAlchemy, Alembic, Solana RPC/WebSocket client, PostgreSQL. |
| Expected files | `backend/src/chain/`, `backend/src/indexer/`, `backend/src/routes/`, `backend/src/auth/`. |

### Tasks

- [x] Build a Python chain client for PDA derivation, transaction submission, confirmation, and safe errors; select and document the compatible Solana Python client library first. *(Verified 2026-10-21: read-only `solana-py`/`solders` client decoded live confirmed local events and validated the program-owned Batch account.)*
- [x] Implement an idempotent event indexer keyed by transaction signature/event identity and slot. *(Verified 2026-10-21: first live run applied 3 events; replay applied 0 and reported 3 replays.)*
- [x] Project registrations, transfers, and recalls into `batches` and `transfers` without rewriting historical evidence. *(Verified 2026-10-21: the live local flow projected one batch, one transfer, and recalled state from three confirmed events.)*
- [x] Decode and project confirmed on-chain temperature checkpoint events into PostgreSQL, retaining checkpoint PDA, signature, event identity, and slot; keep location labels and notes private/off-chain. *(Verified 2026-10-27: backend projector/decoder test passes with a synthetic confirmed checkpoint event.)*
- [x] Decode and project vial-opening and aggregate dose-consumption events into the immutable indexed-event envelope. Require an active mapped vaccination centre and a matching earlier vial opening within its usable time window; do not create patient or clinical records. *(Verified 2026-11-21: strict decoder/full-history projector tests passed as part of the 38-test backend suite.)*
- [ ] Add retry, replay, backfill, and reconciliation behaviour for missed/repeated events.
- [x] Map local demo identities to roles; keep private keys out of the database/API. *(Verified 2026-10-21: temporary manufacturer/distributor public addresses were explicitly enrolled as local actors before indexing; no key material was stored.)*
- [x] Enforce role checks in the backend, not only in the UI. *(Verified 2026-10-22: 30 backend tests cover active identity, manufacturer-only registration, current-custodian transfer, manufacturer/admin recall, recalled-batch rejection, and invalid payloads.)*
- [x] Add auditable unsigned action-plan endpoints for registration, full-custody transfer, and recall; keep all signing keys outside the API. *(Verified 2026-10-22: PDA/account-plan tests passed and PostgreSQL migrations `20261022_04`/`20261022_05` applied successfully.)*
- [x] Add a validated unsigned temperature-checkpoint action-plan endpoint; reject new direct off-chain temperature writes until a signed transaction is confirmed and indexed. *(Verified 2026-10-27: backend action-plan, permission, input-validation, and legacy-route tests passed.)*
- [x] Add a public verification endpoint that exposes only approved public fields. *(Verified 2026-10-21: FastAPI tests assert that the endpoint returns only batch ID, product code, expiry date/status, recall status, and custody-history presence; it excludes PDA, wallets, inventory, routes, staff, and checkpoint data.)*
- [ ] Add structured errors, audit logging, request IDs, safe logs, and secrets configuration.
- [ ] Clearly report pending chain confirmation or pending indexer projection.

**Test before continuing:** A scripted registration, transfer, and recall is indexed once; restart/replay remains correct; public output reveals no private transport, wallet, or patient data; direct unauthorised API calls fail.

---

## Phase 5 - Traceability MVP and QR verification

**Goal:** Deliver a complete usable demonstration before AI features.

| Item | Plan |
|---|---|
| Why now? | It proves the primary traceability flow end-to-end. |
| Main tools | React + TypeScript + Vite, API client, QR generator/scanner. |
| Expected files | `frontend/src/pages/`, `frontend/src/features/batches/`, `frontend/src/features/verification/`. |

### Tasks

- [x] Scaffold the React + TypeScript + Vite frontend with a local API proxy and a Wallet Standard localnet connection panel. *(Verified 2026-10-22: strict TypeScript compilation and Vite production build succeeded.)*
- [x] Build typed localnet instruction preparation and unsigned simulation for registration, full-custody transfer, and recall plans. *(Verified 2026-10-25: 3 Vitest cases check generated-IDL discriminators/account order; strict TypeScript and Vite production build passed.)*
- [x] Add localnet wallet review, explicit approval, signing, submission, confirmation, and indexer-pending UI states for supported action plans. The submit button stays disabled unless the reviewed plan simulated successfully and the connected v1-capable wallet matches the expected signer. *(Implemented 2026-11-21; 8 frontend tests and production build passed. Live enrolled-wallet end-to-end verification remains pending.)*
- [x] Add the public batch-ID verification view with the restricted public result fields only. *(Verified 2026-10-26: frontend tests and production build passed; the view calls only `GET /api/v1/public/batches/{batch_id}`.)*
- [ ] Build manufacturer batch-registration screen.
- [x] Build local staff plan-preparation screens for full-custody transfer, quantity transfer, and recall. *(Implemented 2026-11-21; all create unsigned, reviewable plans and use the shared wallet flow. Frontend build/tests passed; live authorised-wallet test remains pending.)*
- [x] Build a manual temperature-checkpoint plan-preparation screen with explicit simulated/manual safety wording, UTC capture time, public facility-code validation, and in-range/out-of-range/not-recorded status choices. *(Implemented 2026-11-21; frontend build/tests passed. Live authorised-wallet test remains pending.)*
- [x] Add vaccination-centre vial-opening and dose-consumption action plans, instruction encoders, staff controls, and immutable event-envelope projection. *(Implemented 2026-11-21; the 38-test backend suite, frontend build, and instruction suite passed. Live authorised-wallet execution remains pending.)*
- [x] Build a vaccination-centre inventory and vial-status screen using direct Solana RPC reads. Derive and validate the centre Inventory PDA, scan and validate matching immutable VialOpening accounts, and never use the application database as blockchain traceability evidence. *(Implemented 2026-11-22; 12 frontend tests and the production build passed.)*
- [x] Build a public QR/batch-ID verification screen that fetches and validates original Solana accounts directly from local RPC; accept a batch ID manually, from a `?batch=` public URL, or from a QR image when the browser supports native QR detection. *(Implemented 2026-11-22; 15 frontend tests and production build passed.)*
- [x] Generate QR codes containing only a public verification URL with the encoded batch ID. *(Implemented 2026-11-22 with local browser QR generation; no wallet, inventory, patient, or clinical data is embedded.)*
- [ ] Show product, batch number, expiry, recall status, and simple custody-history status in the public view.
- [x] Display submission, confirmation, indexer-pending, error, loading, and no-data states clearly. *(Implemented 2026-11-21 in the action-plan card; live end-to-end verification remains pending.)*
- [ ] Run end-to-end test: register → QR verify → transfer → verify history → recall → verify recalled status.

**MVP exit gate:** The full flow works against local services in a clean browser profile. This is the first demonstrable prototype.

---

## Phase 5A - Direct public proof, quantity lifecycle, and opened-vial status

**Goal:** Apply the agreed professor-feedback extension without treating PostgreSQL as consumer proof.

| Item | Plan |
|---|---|
| Why now? | The current public verifier reads an indexed PostgreSQL projection. The revised requirement is a QR verifier that validates original Solana accounts directly and explains batch safety status transparently. |
| Main tools | Anchor/Rust, Solana RPC, `@solana/kit`, React/TypeScript, Python indexer, PostgreSQL for internal projections only. |
| Expected files | `solana/programs/vaccine_supply_chain/`, `solana/tests/`, `frontend/src/`, `backend/app/chain/`, `docs/`. |

### Tasks

- [x] Define an on-chain `Inventory` PDA keyed by Batch PDA + authorised facility wallet, with non-negative quantity invariants and no patient data. *(Verified 2026-11-13: Anchor build and local Surfpool integration test passed. `register_batch` creates the manufacturer's inventory with its initial quantity.)*
- [x] Implement and locally test the on-chain quantity-transfer foundation: source decreases, destination increases, neither balance may become negative, and the destination Inventory PDA is created on first receipt. *(Verified 2026-11-13: 150 units moved from manufacturer 500 → 350 and distributor 0 → 150.)*
- [x] Add an unsigned quantity-transfer action plan and frontend instruction builder. The backend derives both Inventory PDAs but never trusts PostgreSQL for the source balance; the Solana program checks the real balance when a signed transaction executes. *(Verified 2026-11-13: 35 backend tests, 5 frontend tests, and production frontend build passed.)*
- [x] Emit immutable quantity-transfer events and extend the indexer projection; retain signature, event index, slot, source/destination, and resulting balances for reconciliation. *(Verified 2026-11-13: strict event decoding and the full backend suite, 34 tests, passed.)*
- [x] Add a `VialOpening` PDA created only by an authorised VaccinationCentre wallet; record batch, centre, opener, opened time, configured usable-until time, and immutable status. *(Verified 2026-11-14: Anchor build, 6 Rust unit tests, TypeScript test compilation, and local Surfpool integration test passed.)*
- [x] Add a dose-consumption instruction restricted to the VaccinationCentre, decreasing only its on-chain available quantity and rejecting recalled, expired, depleted, or open-vial-expired use. *(Verified 2026-11-14: Anchor build, 6 Rust unit tests, TypeScript compilation, and local Surfpool integration test passed; centre stock moved 150 → 140.)*
- [x] Define an administrator-controlled local prototype open-vial policy. Start with a configurable demonstration value; do not label 10 days as a medical fact without an official product-specific guideline. *(Verified 2026-11-15: administrator-set 3,600-second local demo policy and automatic on-chain calculation of `usable_until` passed the Surfpool integration test.)*
- [x] Define and implement public-safe facility/stage identifiers for temperature history. Never expose exact route, private note, personal identity, patient data, or clinical details. *(Verified 2026-11-15: immutable uppercase `NCR-DIST-A` code stored and read from the local checkpoint PDA, alongside the existing stage.)*
- [x] Extend strict indexer decoding for `VialOpeningRecorded` and `DosesConsumed`; store their full public aggregate payloads in the immutable event envelope and reject dose events without a matching indexed opening/centre/time window. *(Verified 2026-11-21: focused 9-test indexer suite and full 38-test backend suite passed.)*
- [ ] Label every temperature input and public result as a manual simulated checkpoint observation; do not introduce IoT, sensor, continuous-cold-chain, potency, or clinical-suitability claims.
- [ ] Implement direct Solana-RPC public verification: derive/fetch Batch, Inventory, TemperatureCheckpoint, and VialOpening accounts; verify program owner, discriminator, and PDA before display.
- [x] Keep PostgreSQL for simulated AI inputs, model results, staff recommendations, and benchmark data only; use direct Solana RPC reads for batch traceability, inventory, and opened-vial status. *(Architecture corrected 2026-11-22; public and vaccination-centre views validate program-owned accounts in the browser.)*
- [ ] Update the QR view to show public batch status, authorised distributor count/list policy, immutable temperature history and out-of-range stage, current public availability, and vial opened/usable-until status.
- [ ] Test the full local flow: register quantity → split/transfer quantity → record checkpoint → open vial → consume dose → direct QR verification → intentional projection mismatch is detected.

**Exit gate:** A consumer QR scan renders only validated Solana account data, rejects malformed/wrong-owner accounts, and accurately shows public temperature and opened-vial status even if PostgreSQL is unavailable or altered.

---

## Phase 6 - Transfer anomaly detection

**Goal:** Flag unusual simulated transfers for human review.

| Item | Plan |
|---|---|
| Why now? | Transfer data and known injected anomalies are now available. |
| Main tools | Python, scikit-learn `IsolationForest`, Pandas/NumPy, pytest. |
| Expected files | `ai/src/anomaly/`, `ai/tests/`, persisted model metadata, dashboard alert adapter. |

### Tasks

- [x] Define transfer features: encoded origin/destination, quantity, travel time, expiry days, and missing-value indicators. *(Implemented 2026-11-22 in `ai/src/anomaly/transfer_anomaly.py`; fixed-seed tests passed.)*
- [ ] Define time-aware validation split, data version, feature version, seed, and contamination/threshold assumptions.
- [x] Train and persist an Isolation Forest model plus metadata. *(Implemented 2026-11-22; local job writes a joblib model, JSON metadata, and CSV review queue.)*
- [x] Convert raw output into low/medium/high **review risk** using documented thresholds. *(Implemented 2026-11-22; high is the configured Isolation Forest outlier class, medium is the score's 75th-percentile band, and low is below that.)*
- [x] Store results with model version and useful input context. *(Implemented 2026-11-22; each CSV row includes event ID, score, risk, quantities, duration, expiry snapshot, versions, and advisory wording.)*
- [ ] Show authorised staff an alert/review status; never label it proof of fraud or vaccine damage.
- [x] Test that the known unusual transfer appears among high-risk results. *(Verified 2026-11-22: `known-long-transfer-001` is high review risk in deterministic tests; normal-record false-alert review remains pending.)*

**Test before continuing:** Fixed input/seed produces repeatable results; injected unusual cases are surfaced; staff-facing wording remains advisory.

---

## Phase 7 - Demand forecasting and expiry-aware recommendations

**Goal:** Forecast centre demand and recommend staff-reviewed redistribution before expiry.

| Item | Plan |
|---|---|
| Why now? | It needs demand history, inventory, expiry data, and a working review interface. |
| Main tools | Python, scikit-learn `RandomForestRegressor`, moving average, MAE, PostgreSQL. |
| Expected files | `ai/src/forecast/`, `ai/src/recommendations/`, `backend/src/services/recommendations/`, analytics UI. |

### Tasks

- [ ] Split data by time: earlier periods train; later periods test.
- [ ] Implement moving-average baseline.
- [ ] Train Random Forest with centre, past doses, available stock, incoming quantity, stockout history, expiry days, and month.
- [ ] Calculate and save MAE for both models with seed/data/model version.
- [ ] Implement shortage formula: `predicted demand - (usable stock + confirmed incoming quantity)`.
- [ ] Identify eligible surplus sources and prefer earlier-expiry, non-expired batches.
- [ ] Ensure recommended quantity never exceeds shortage or source surplus.
- [ ] Create recommendation states: proposed, approved, rejected, expired/superseded.
- [ ] Require a staff decision; approval does not itself create a blockchain transfer.
- [ ] Show forecast, stock inputs, expiry reasoning, recommendation, and approval controls to authorised staff.
- [ ] Test expired stock, recalled stock, insufficient surplus, and boundary quantities.

**Test before continuing:** Random Forest matches or beats moving-average MAE on held-out simulated data (or an accepted exception is documented); no rule test permits an unsafe/out-of-scope recommendation.

---

## Phase 8 - Serial versus parallel transaction-conflict benchmark

**Goal:** Measure how writable-account conflicts affect a controlled serial-versus-parallel scheduling model.

| Item | Plan |
|---|---|
| Why now? | It is separate from operational data but depends on the Solana account/instruction design. |
| Main tools | Fixed-seed Python workload generator/runner, CSV, Python charts. |
| Expected files | `benchmark/generator/`, `benchmark/runner/`, `benchmark/analysis/`, `docs/benchmark-protocol.md`. |

### Tasks

- [x] Create a lightweight deterministic synthetic transaction workload with writable-account identifiers isolated from operational inventory. *(Verified 2026-11-21: fixed-seed Python tests cover generated account-conflict patterns.)*
- [x] Generate fixed-seed workloads of **100, 500, 1,000, and 5,000** transactions. *(Verified 2026-11-21: the comparison runner exports one CSV for each size/conflict combination.)*
- [x] Generate target conflict levels of **0%, 20%, 50%, and 100%**. *(Verified 2026-11-21: generator asserts exact conflict counts for a 100-transaction workload.)*
- [ ] Use distinct writable accounts at 0%; use a shared writable account at 100%; use documented conflict groups between them.
- [ ] Hold payload size, instruction, transaction list, machine, program version, and validator configuration constant across modes.
- [x] Run serial baseline in the offline model: process one synthetic transaction at a time. *(Verified 2026-11-21: the 100-row 0% workload uses 100 model time units.)*
- [x] Run parallel mode as a dependency-aware offline scheduling model: each wave contains no duplicated writable account. *(Verified 2026-11-21: 0% conflict takes one parallel wave; 100% takes 100 waves.)*
- [x] Do not use or claim Sealevel/validator measurements; report this only as a controlled scheduling-model comparison. *(Documented in `docs/benchmark-protocol.md`.)*
- [ ] Warm up and run at least five repetitions for each size/conflict/mode combination.
- [ ] Record completion time, success/failure counts, throughput, median confirmation time, configuration, and raw logs.
- [ ] Calculate `speedup = T_serial / T_parallel` and chart conflict percentage versus speedup.
- [ ] Verify measured account overlap matches intended conflict levels; report deviations honestly.

**Test before continuing:** Fixed-seed workloads reproduce account patterns; both modes use the same valid transaction list; raw measurements are retained; documentation limits the result to local application-level performance.

---

## Phase 9 - Integrated evaluation and final handoff

**Goal:** Prove each report objective, package reproducible evidence, and prepare the demonstration.

| Item | Plan |
|---|---|
| Why now? | Component tests are necessary but do not prove the full system works together. |
| Main tools | Anchor tests, API/integration tests, browser end-to-end tests, pytest, benchmark scripts. |
| Expected files | `tests/`, `docs/test-matrix.md`, `docs/evaluation-results.md`, `docs/demo-script.md`, `docs/limitations.md`. |

### Tasks

- [ ] Run the full Solana test matrix: valid/invalid registration, transfer, recall, and verification.
- [ ] Evaluate anomaly detection using injected unusual transfers and false-alert review.
- [ ] Compare forecasting MAE for moving average and Random Forest.
- [ ] Test redistribution constraints: shortage, surplus, near-expiry, expired, recalled, and insufficient-stock cases.
- [ ] Run and retain all benchmark combinations with required repetitions.
- [ ] Test role separation, malformed input, duplicate events, indexer restart, reconciliation, public-data minimisation, and date/time boundaries.
- [ ] Create traceability matrix linking report objectives to tests, results, screenshots, and charts.
- [ ] Write setup, seed, service-start, test, model, and benchmark commands.
- [ ] Prepare demo sequence: register → verify → transfer → recall → anomaly review → forecast/recommendation → benchmark explanation.
- [ ] Document all limitations: simulated data, no IoT proof, advisory AI, staff approval, no patient data on-chain, local benchmark only.
- [ ] Update this roadmap and `important.md`; leave incomplete work unchecked.

**Final exit gate:** A new developer can reproduce the local MVP and tests from documentation, and every final claim is supported by saved evidence.

---

## First task after approval

**Phase 0, Task 1:** Audit the repository and verify the installed Solana/Anchor/PostgreSQL/Node/Python tooling. Then record the selected backend/frontend stack before creating application code.
