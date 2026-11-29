import { useEffect, useState } from "react";
import type { FormEvent } from "react";

import { ActionPlanCard } from "./components/ActionPlanCard";
import { CentreActivityPanel } from "./components/CentreActivityPanel";
import { ForecastTransferPanel } from "./components/ForecastTransferPanel";
import { VerificationWorkspace } from "./components/VerificationWorkspace";
import { TransferAnomalyPanel } from "./components/TransferAnomalyPanel";
import { PublicVerifier } from "./components/PublicVerifier";
import { WalletPanel } from "./components/WalletPanel";
import { BenchmarkDashboard } from "./components/BenchmarkDashboard";
import { getLocalDemoActor, requestDoseConsumptionPlan, requestQuantityTransferPlan, requestRecallPlan, requestTemperatureCheckpointPlan, requestTransferPlan, requestVialOpeningPlan, type ChainActionPlan } from "./lib/api";
import type { KeyPairSigner } from "@solana/signers";
import { type LocalDemoRole } from "./lib/localDevelopmentSigner";
import { simulateActionPlan, type SimulationResult } from "./lib/simulation";
import { submitReviewedActionPlan, type SubmissionResult } from "./lib/submission";

const ACTOR_IDS_STORAGE_KEY = "pentavalent.local-demo.actor-ids.v1";
const LEGACY_ACTOR_ID_STORAGE_KEY = "pentavalent.local-demo.actor-id";
const BATCH_ID_STORAGE_KEY = "pentavalent.local-demo.batch-id";
type ActorIds = Record<LocalDemoRole, string>;

function getSavedActorIds(): ActorIds {
  const empty: ActorIds = { manufacturer: "", distributor: "", centre: "" };
  if (typeof window === "undefined") return empty;
  try {
    const saved = window.sessionStorage.getItem(ACTOR_IDS_STORAGE_KEY);
    if (saved) return { ...empty, ...(JSON.parse(saved) as Partial<ActorIds>) };
    // Preserve the active manufacturer actor from the prior one-key demo.
    return { ...empty, manufacturer: window.sessionStorage.getItem(LEGACY_ACTOR_ID_STORAGE_KEY) ?? "" };
  } catch { return empty; }
}

function ActionWorkspace(): React.JSX.Element {
  const [localSigner, setLocalSigner] = useState<KeyPairSigner | null>(null);
  const [activeRole, setActiveRole] = useState<LocalDemoRole>("manufacturer");
  const [actorIds, setActorIds] = useState<ActorIds>(getSavedActorIds);
  const actorId = actorIds[activeRole];
  const [batchId, setBatchId] = useState(() =>
    typeof window === "undefined" ? "" : window.sessionStorage.getItem(BATCH_ID_STORAGE_KEY) ?? ""
  );
  const [destinationActorId, setDestinationActorId] = useState("");
  const [transferQuantity, setTransferQuantity] = useState("100");
  const [checkpointStatus, setCheckpointStatus] = useState<"in_range" | "out_of_range" | "not_recorded">("in_range");
  const [vialOpeningAddress, setVialOpeningAddress] = useState("");
  const [doseQuantity, setDoseQuantity] = useState("1");
  const [plan, setPlan] = useState<ChainActionPlan | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [simulation, setSimulation] = useState<SimulationResult | null>(null);
  const [simulating, setSimulating] = useState(false);
  const [submission, setSubmission] = useState<SubmissionResult | null>(null);
  const [submissionError, setSubmissionError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (localSigner === null) return;
    void getLocalDemoActor(localSigner.address)
      .then((resolved) => setActorIds((current) => ({ ...current, [activeRole]: resolved.actor_id })))
      .catch(() => setActorIds((current) => ({ ...current, [activeRole]: "" })));
  }, [activeRole, localSigner]);

  useEffect(() => {
    window.sessionStorage.setItem(ACTOR_IDS_STORAGE_KEY, JSON.stringify(actorIds));
    window.sessionStorage.removeItem(LEGACY_ACTOR_ID_STORAGE_KEY);
  }, [actorIds]);

  useEffect(() => {
    window.sessionStorage.setItem(BATCH_ID_STORAGE_KEY, batchId);
  }, [batchId]);

  function setActorId(value: string): void {
    setActorIds((current) => ({ ...current, [activeRole]: value }));
  }

  function changeActiveRole(role: LocalDemoRole): void {
    setActiveRole(role);
    setLocalSigner(null);
    setPlan(null);
    setSimulation(null);
    setSubmission(null);
    setSubmissionError(null);
  }

  async function createPlan(work: () => Promise<ChainActionPlan>): Promise<void> {
    setError(null);
    setLoading(true);
    try {
      setPlan(await work());
      setSimulation(null);
      setSubmission(null);
      setSubmissionError(null);
    } catch (reason) {
      setPlan(null);
      setError(reason instanceof Error ? reason.message : "Unable to prepare the action plan.");
    } finally {
      setLoading(false);
    }
  }

  function showForecastPlan(next: ChainActionPlan): void {
    setPlan(next);
    setError(null);
    setSimulation(null);
    setSubmission(null);
    setSubmissionError(null);
  }

  async function simulate(): Promise<void> {
    if (plan === null) return;
    setSimulating(true);
    setSimulation(await simulateActionPlan(plan));
    setSimulating(false);
  }

  async function submit(): Promise<void> {
    if (plan === null || simulation?.ok !== true) return;
    setSubmission(null);
    setSubmissionError(null);
    setSubmitting(true);
    try {
      if (localSigner === null) throw new Error("The local development signer is still being created.");
      setSubmission(await submitReviewedActionPlan(plan, localSigner));
    } catch (reason) {
      setSubmissionError(reason instanceof Error ? reason.message : "The action was not submitted.");
    } finally {
      setSubmitting(false);
    }
  }

  function submitTemperatureCheckpoint(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const status = String(form.get("status")) as "in_range" | "out_of_range" | "not_recorded";
    const temperature = String(form.get("temperature_c"));
    void createPlan(() => requestTemperatureCheckpointPlan(actorId, batchId, {
      stage: String(form.get("stage")) as "manufacturer_release" | "distributor_receipt" | "distributor_dispatch" | "centre_receipt",
      public_facility_code: String(form.get("public_facility_code")),
      captured_at: `${String(form.get("captured_at"))}:00Z`,
      status,
      ...(status === "not_recorded" ? {} : { temperature_c: Number(temperature) })
    }));
  }

  return (
    <main>
      <header className="hero">
        <div>
          <p className="eyebrow">Local prototype · Solana localnet</p>
          <h1>Pentavalent vaccine traceability</h1>
          <p>Prepare, simulate, review, and explicitly approve each localnet wallet action.</p>
        </div>
        <WalletPanel
          activeRole={activeRole}
          onActiveRoleChange={changeActiveRole}
          onSignerReady={(role, signer) => { if (role === activeRole) setLocalSigner(signer); }}
        />
      </header>

      <section className="identity-card">
        <label htmlFor="actor-id">{activeRole === "centre" ? "Vaccination-centre" : `${activeRole.slice(0, 1).toUpperCase()}${activeRole.slice(1)}`} actor ID</label>
        <input id="actor-id" value={actorId} onChange={(event) => setActorId(event.target.value)} placeholder="Active actor UUID from local PostgreSQL" />
        <p>Each local demo identity remembers its own actor ID for this browser session. This is not a production login.</p>
      </section>

      <section className="workspace-grid">
        <div className="forms-column">
          <CentreActivityPanel batchId={batchId} connectedWallet={localSigner?.address ?? null} />
          <section className="form-card">
            <h2>Register a new batch</h2>
            <p>Use Batch verification to submit the claim and activate it after three approvals.</p>
          </section>

          <section className="form-card compact">
            <h2>Transfer or recall a batch</h2>
            {activeRole === "manufacturer" ? <p>Use Batch verification to dispatch to a distributor and register the receipt.</p> : null}
            <label>Batch ID<input value={batchId} onChange={(event) => setBatchId(event.target.value)} /></label>
            <label>Destination actor ID<input value={destinationActorId} onChange={(event) => setDestinationActorId(event.target.value)} placeholder="Active distributor/centre UUID" /></label>
            <div className="button-row">
              {activeRole !== "manufacturer" ? <button type="button" disabled={loading || !actorId.trim() || !destinationActorId.trim()} onClick={() => void createPlan(() => requestTransferPlan(actorId, batchId, destinationActorId))}>Prepare full-custody transfer</button> : null}
              <button type="button" className="danger" disabled={loading || !actorId.trim()} onClick={() => void createPlan(() => requestRecallPlan(actorId, batchId))}>Prepare recall plan</button>
            </div>
          </section>

          <section className="form-card compact">
            <h2>Record a manual temperature checkpoint</h2>
            <p className="safety-note">This is a simulated manual point observation, not sensor data or proof of continuous temperature control, potency, or clinical suitability.</p>
            <form onSubmit={submitTemperatureCheckpoint}>
              <label>Batch ID<input value={batchId} onChange={(event) => setBatchId(event.target.value)} required /></label>
              <label>Checkpoint stage
                <select name="stage" defaultValue="distributor_receipt">
                  <option value="manufacturer_release">Manufacturer release</option>
                  <option value="distributor_receipt">Distributor receipt</option>
                  <option value="distributor_dispatch">Distributor dispatch</option>
                  <option value="centre_receipt">Vaccination-centre receipt</option>
                </select>
              </label>
              <label>Public facility code<input name="public_facility_code" defaultValue="NCR-DIST-A" pattern="[A-Z0-9_-]{2,32}" required /></label>
              <label>Captured at (UTC)<input name="captured_at" type="datetime-local" defaultValue={new Date().toISOString().slice(0, 16)} required /></label>
              <label>Status
                <select name="status" value={checkpointStatus} onChange={(event) => setCheckpointStatus(event.target.value as typeof checkpointStatus)}>
                  <option value="in_range">In range (2–8 °C)</option>
                  <option value="out_of_range">Out of range</option>
                  <option value="not_recorded">Not recorded</option>
                </select>
              </label>
              <label>Observed temperature (°C)<input name="temperature_c" type="number" min="-3276.8" max="3276.7" step="0.1" defaultValue="5.2" disabled={checkpointStatus === "not_recorded"} required={checkpointStatus !== "not_recorded"} /></label>
              <button type="submit" disabled={loading || !actorId.trim()}>Prepare checkpoint plan</button>
            </form>
          </section>

          <section className="form-card compact">
            <h2>Vaccination-centre vial actions</h2>
            <p className="next-step">Only an authorised vaccination-centre wallet can use these actions. Solana checks available inventory, recall status, batch expiry, and the configured open-vial window.</p>
            <label>Batch ID<input value={batchId} onChange={(event) => setBatchId(event.target.value)} required /></label>
            <button type="button" disabled={loading || !actorId.trim() || !batchId.trim()} onClick={() => void createPlan(() => requestVialOpeningPlan(actorId, batchId))}>Prepare vial-opening plan</button>
            <hr />
            <label>Vial-opening PDA<input value={vialOpeningAddress} onChange={(event) => setVialOpeningAddress(event.target.value)} placeholder="Confirmed vial-opening account address" /></label>
            <label>Doses consumed<input type="number" min="1" step="1" value={doseQuantity} onChange={(event) => setDoseQuantity(event.target.value)} /></label>
            <button type="button" disabled={loading || !actorId.trim() || !batchId.trim() || !vialOpeningAddress.trim() || !Number.isSafeInteger(Number(doseQuantity)) || Number(doseQuantity) <= 0} onClick={() => void createPlan(() => requestDoseConsumptionPlan(actorId, batchId, vialOpeningAddress.trim(), Number(doseQuantity)))}>Prepare dose-consumption plan</button>
            <p className="safety-note">No patient identity or clinical record is collected. This action only reduces the centre's on-chain aggregate dose quantity.</p>
          </section>

          <section className="form-card compact">
            <h2>Transfer a quantity of doses</h2>
            <p className="next-step">This moves only the entered quantity between on-chain facility inventories. The Solana program checks the real source balance when the wallet submits it.</p>
            <label>Batch ID<input value={batchId} onChange={(event) => setBatchId(event.target.value)} /></label>
            <label>Destination actor ID<input value={destinationActorId} onChange={(event) => setDestinationActorId(event.target.value)} placeholder="Active distributor/centre UUID" /></label>
            <label>Doses to transfer<input type="number" min="1" step="1" value={transferQuantity} onChange={(event) => setTransferQuantity(event.target.value)} required /></label>
            <button type="button" disabled={loading || !actorId.trim() || !destinationActorId.trim() || !Number.isSafeInteger(Number(transferQuantity)) || Number(transferQuantity) <= 0} onClick={() => void createPlan(() => requestQuantityTransferPlan(actorId, batchId, destinationActorId, Number(transferQuantity)))}>Prepare quantity-transfer plan</button>
            {activeRole === "centre" || activeRole === "distributor" ? (
              <ForecastTransferPanel key={JSON.stringify([activeRole, actorId, batchId, destinationActorId])}
                sourceRole={activeRole}
                actorId={actorId} batchId={batchId} destinationId={destinationActorId}
                disabled={loading || simulating || submitting || !localSigner}
                onPlan={showForecastPlan} />
            ) : null}
          </section>
          <TransferAnomalyPanel key={JSON.stringify([activeRole, actorId, batchId])} actorId={actorId} batchId={batchId} />
        </div>

        <aside>
          {error ? <section className="error-card" role="alert">{error}</section> : null}
          {plan ? <ActionPlanCard key={plan.request_id} plan={plan} connectedWallet={localSigner?.address ?? null} supportsTransactionV0={localSigner !== null} onSimulate={() => void simulate()} simulating={simulating} simulation={simulation} onSubmit={() => void submit()} submitting={submitting} submission={submission} submissionError={submissionError} /> : (
            <section className="empty-card"><h2>Nothing prepared yet</h2><p>Choose an authorised local actor and prepare an action plan. This screen will then show exactly what the connected wallet would be asked to sign.</p></section>
          )}
        </aside>
      </section>
    </main>
  );
}

export default function App(): React.JSX.Element {
  const [view, setView] = useState<"staff" | "public" | "benchmark" | "verification">("public");

  return (
    <>
      <nav className="app-nav" aria-label="Application views">
        <span className="app-name">Pentavalent Trace</span>
        <div>
          <button type="button" className={view === "public" ? "nav-active" : "nav-button"} onClick={() => setView("public")}>Public verification</button>
          <button type="button" className={view === "staff" ? "nav-active" : "nav-button"} onClick={() => setView("staff")}>Staff workspace</button>
          <button type="button" className={view === "verification" ? "nav-active" : "nav-button"} onClick={() => setView("verification")}>Batch verification</button>
          <button type="button" className={view === "benchmark" ? "nav-active" : "nav-button"} onClick={() => setView("benchmark")}>Benchmark dashboard</button>
        </div>
      </nav>
      {view === "public" ? <PublicVerifier /> : view === "staff" ? <ActionWorkspace /> : view === "verification" ? <VerificationWorkspace /> : <BenchmarkDashboard />}
    </>
  );
}
