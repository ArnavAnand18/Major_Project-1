import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { address, getAddressDecoder, getAddressEncoder } from "@solana/kit";
import type { KeyPairSigner } from "@solana/signers";

import { ActionPlanCard } from "./ActionPlanCard";
import { ShipmentVerification } from "./ShipmentVerification";
import { accountData, digest, encoder, hex, pda, PROGRAM, SYSTEM } from "../lib/verificationChain";
import type { ChainActionPlan } from "../lib/api";
import { getLocalDevelopmentIdentities, getLocalReviewSigners } from "../lib/localDevelopmentSigner";
import { simulateActionPlan, type SimulationResult } from "../lib/simulation";
import { submitReviewedActionPlan, type SubmissionResult } from "../lib/submission";

const reasons = ["Approved", "Batch details differ", "Quantity differs", "Issuer could not verify", "Other evidence problem"];
const dateString = (day: number) => new Date(day * 86_400_000).toISOString().slice(0, 10);
const dayNumber = (value: FormDataEntryValue | null) => Date.parse(String(value)) / 86_400_000;

type Claim = {
  batch_id: string;
  batch_id_digest_hex: string;
  product_code: string;
  manufacture_day: number;
  expiry_day: number;
  initial_quantity: number;
  document_hash_hex: string;
};
type Review = { manufacturer: string; claim: Claim; deadline: number; approved: number; rejected: number; reasons: number[]; status: string; council: string[] };

async function loadReview(key: string): Promise<Review> {
  const [bytes, councilBytes] = await Promise.all([
    accountData(key, "BatchReview"),
    pda("verifier_council").then((council) => accountData(council, "VerifierCouncil"))
  ]);
  const view = new DataView(bytes.buffer);
  const decoder = getAddressDecoder();
  const manufacturer = decoder.decode(bytes.slice(8, 40));
  const deadline = Number(view.getBigInt64(136, true));
  const approvalMask = bytes[144];
  const rejectionMask = bytes[145];
  const council = Array.from({ length: 5 }, (_, index) => decoder.decode(councilBytes.slice(8 + index * 32, 40 + index * 32)));
  const approved = council.filter((_, index) => (approvalMask & (1 << index)) !== 0).length;
  const rejected = council.filter((_, index) => (rejectionMask & (1 << index)) !== 0).length;
  const votes = council.map((_, index) => (approvalMask & (1 << index)) !== 0 ? 0 : (rejectionMask & (1 << index)) !== 0 ? bytes[146 + index] : -1);
  const status = bytes[152] ? "Activated" : bytes[151] ? "Withdrawn" : rejected >= 3 ? "Rejected"
    : deadline < Date.now() / 1000 ? "Expired" : approved >= 3 ? "Approved" : "Pending verification";
  let offset = 154;
  const string = (limit: number) => {
    const length = view.getUint32(offset, true);
    offset += 4;
    if (length > limit || offset + length > bytes.length) throw new Error("Invalid batch review data.");
    const value = new TextDecoder("utf-8", { fatal: true }).decode(bytes.slice(offset, offset + length));
    offset += length;
    return value;
  };
  const batchId = string(64);
  const productCode = string(32);
  const quantity = Number(view.getBigUint64(offset + 8, true));
  if (!Number.isSafeInteger(quantity)) throw new Error("Dose quantity is outside the range supported by this demo.");
  return { manufacturer, approved, rejected, status, deadline, reasons: votes, council, claim: {
    batch_id: batchId, batch_id_digest_hex: hex(bytes.slice(40, 72)), document_hash_hex: hex(bytes.slice(72, 104)),
    product_code: productCode, manufacture_day: view.getInt32(offset, true), expiry_day: view.getInt32(offset + 4, true),
    initial_quantity: quantity
  } };
}

export function VerificationWorkspace(): React.JSX.Element {
  const [wallets, setWallets] = useState<KeyPairSigner[]>([]);
  const [identity, setIdentity] = useState(0);
  const [reviewKey, setReviewKey] = useState("");
  const [review, setReview] = useState<Review | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [evidenceChecked, setEvidenceChecked] = useState(false);
  const [reason, setReason] = useState(1);
  const [plan, setPlan] = useState<ChainActionPlan | null>(null);
  const [simulation, setSimulation] = useState<SimulationResult | null>(null);
  const [submission, setSubmission] = useState<SubmissionResult | null>(null);
  const [working, setWorking] = useState(false);
  const [simulating, setSimulating] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const signer = wallets[identity];
  const pending = working || simulating || submitting;

  useEffect(() => {
    Promise.all([getLocalDevelopmentIdentities(), getLocalReviewSigners()]).then(
      ([actors, reviewers]) => setWallets([actors.manufacturer, ...reviewers, actors.distributor]),
      (cause) => setError(String(cause))
    );
  }, []);

  const setAction = (action: ChainActionPlan["action"], accounts: Record<string, string>, args: Record<string, unknown>) => {
    if (!signer) throw new Error("Select a local wallet.");
    setPlan({ request_id: crypto.randomUUID(), program_id: PROGRAM, action, instruction: action,
      status: "pending_signature", cluster: "localnet", expected_signer_wallet: signer.address, requires_wallet_signature: true,
      accounts, args, next_step: "Simulate and review the exact operation before signing." });
    setSimulation(null);
    setSubmission(null);
  };

  async function run(work: () => Promise<void>): Promise<void> {
    setWorking(true);
    setError(null);
    try { await work(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : String(cause)); }
    finally { setWorking(false); }
  }

  function prepareReview(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    void run(async () => {
      if (!signer || identity !== 0 || !file) throw new Error("Choose the manufacturer and an evidence file.");
      const id = String(form.get("batch_id")).trim();
      const product = String(form.get("product")).trim();
      const quantity = Number(form.get("quantity"));
      const manufacture = dayNumber(form.get("manufacture"));
      const expiry = dayNumber(form.get("expiry"));
      if (!id || encoder.encode(id).length > 64 || !product || encoder.encode(product).length > 32
          || !Number.isSafeInteger(quantity) || quantity <= 0 || !Number.isInteger(manufacture)
          || !Number.isInteger(expiry) || manufacture > expiry) throw new Error("Check the batch details.");
      const [batchHash, evidence] = await Promise.all([digest(encoder.encode(id).buffer), file.arrayBuffer().then(digest)]);
      const manufacturerKey = getAddressEncoder().encode(signer.address);
      const council = await pda("verifier_council");
      const role = await pda("role_assignment", manufacturerKey);
      const reviewPda = await pda("batch_review", manufacturerKey, batchHash, evidence);
      setReviewKey(reviewPda);
      setReview(null);
      setAction("submit_batch_review", {
        manufacturer: signer.address, role_assignment: role, council, review: reviewPda,
        manufacturer_hold: await pda("manufacturer_hold", manufacturerKey), system_program: SYSTEM
      }, {
        batch_id: id, batch_id_digest_hex: hex(batchHash), product_code: product,
        manufacture_day: manufacture, expiry_day: expiry, initial_quantity: quantity, document_hash_hex: hex(evidence)
      });
    });
  }

  async function prepareVote(approve: boolean): Promise<void> {
    if (!review || !signer || !review.council.includes(signer.address)) throw new Error("Use a verifier wallet listed in the on-chain council.");
    if (approve && (!file || !evidenceChecked || hex(await digest(await file.arrayBuffer())) !== review.claim.document_hash_hex)) {
      throw new Error("Review the evidence with its issuer and select the exact file committed to this claim.");
    }
    setAction("vote_batch_review", { verifier: signer.address, council: await pda("verifier_council"), review: reviewKey },
      { approve, reason: approve ? 0 : reason });
  }

  async function prepareActivation(): Promise<void> {
    if (!review || !signer || signer.address !== review.manufacturer) throw new Error("Select the manufacturer wallet that submitted this review.");
    const enc = getAddressEncoder();
    const manufacturerKey = enc.encode(signer.address);
    const batchHash = await digest(encoder.encode(review.claim.batch_id).buffer);
    const batch = await pda("vaccine_batch", batchHash);
    setAction("register_batch", {
      manufacturer: signer.address, role_assignment: await pda("role_assignment", manufacturerKey),
      review: reviewKey, manufacturer_hold: await pda("manufacturer_hold", manufacturerKey),
      batch, manufacturer_inventory: await pda("inventory", enc.encode(address(batch)), manufacturerKey),
      system_program: SYSTEM
    }, review.claim);
  }

  async function submit(): Promise<void> {
    if (!plan || !signer || simulation?.ok !== true) return;
    setSubmitting(true);
    setError(null);
    try {
      const result = await submitReviewedActionPlan(plan, signer);
      setSubmission(result);
      if (result.status === "confirmed" && plan.accounts.review) setReview(await loadReview(plan.accounts.review));
    } catch (cause) { setError(cause instanceof Error ? cause.message : String(cause)); }
    finally { setSubmitting(false); }
  }

  return (
    <main>
      <header className="hero"><div><h1>Batch verification</h1><p>Three independent approvals are required to activate a batch.</p></div></header>
      {error ? <p role="alert" className="error-text">{error}</p> : null}
      <div className="workspace-grid">
        <div className="forms-column">
          <section className="form-card compact">
            <h2>Local demonstration wallets</h2>
            <label>Act as<select disabled={pending || wallets.length === 0} value={identity} onChange={(event) => {
              setIdentity(Number(event.target.value)); setPlan(null); setFile(null); setEvidenceChecked(false);
            }}>
              <option value={0}>Manufacturer</option>
              {[1, 2, 3, 4, 5].map((index) => <option key={index} value={index}>Verifier {index}</option>)}
              <option value={6}>Distributor</option>
            </select></label>
            {signer ? <p style={{ overflowWrap: "anywhere" }}>{signer.address}</p> : null}
            {wallets.length === 7 ? <details><summary>Copy public addresses for council setup</summary>
              <textarea aria-label="Public addresses for setup" readOnly value={wallets.map((wallet) => wallet.address).join(" ")} />
            </details> : null}
          </section>
          {identity === 0 ? <section className="form-card compact">
            <h2>Submit a batch claim</h2>
            <form onSubmit={prepareReview}>
              <label>Batch ID<input name="batch_id" required maxLength={64} /></label>
              <label>Product code<input name="product" required defaultValue="PENTAVALENT" maxLength={32} /></label>
              <label>Manufactured<input name="manufacture" type="date" required /></label>
              <label>Expires<input name="expiry" type="date" required /></label>
              <label>Initial doses<input name="quantity" type="number" min="1" step="1" required /></label>
              <label>Evidence file<input type="file" required onChange={(event) => setFile(event.target.files?.[0] ?? null)} /></label>
              <p>Share the document securely with your reviewers. Only its hash goes on-chain.</p>
              <button disabled={pending || !signer} type="submit">Prepare batch submission</button>
            </form>
          </section> : null}
          <section className="form-card compact">
            <h2>Review status and votes</h2>
            <label>Review account address<input value={reviewKey} disabled={pending} onChange={(event) => {
              setReviewKey(event.target.value.trim()); setReview(null); setPlan(null); setEvidenceChecked(false);
            }} /></label>
            <button type="button" disabled={pending || !reviewKey} onClick={() => void run(async () => setReview(await loadReview(reviewKey)))}>Read review from localnet</button>
            {review ? <>
              <p><strong>{review.status}</strong> · {review.approved}/3 approvals · {review.rejected}/3 rejections</p>
              <p>{review.claim.batch_id} · {review.claim.product_code} · {review.claim.initial_quantity} doses</p>
              <p>Manufactured {dateString(review.claim.manufacture_day)} · Expires {dateString(review.claim.expiry_day)}</p>
              <p style={{ overflowWrap: "anywhere" }}>Evidence hash <code>{review.claim.document_hash_hex}</code></p>
              <ul>{review.council.map((key, index) => <li key={key} style={{ overflowWrap: "anywhere" }}>{key} · {review.reasons[index] === -1 ? "Awaiting vote" : reasons[review.reasons[index]]}</li>)}</ul>
              {identity > 0 && identity < 6 && review.status === "Pending verification" ? <>
                <label>Evidence file<input type="file" onChange={(event) => { setFile(event.target.files?.[0] ?? null); setEvidenceChecked(false); }} /></label>
                <label className="approval-check"><input type="checkbox" checked={evidenceChecked} onChange={(event) => setEvidenceChecked(event.target.checked)} />I checked the batch details against evidence verified with its issuer.</label>
                <button type="button" disabled={pending || !file || !evidenceChecked} onClick={() => void run(() => prepareVote(true))}>Prepare approval</button>
                <label>Rejection reason<select value={reason} onChange={(event) => setReason(Number(event.target.value))}>
                  {reasons.slice(1).map((label, index) => <option key={label} value={index + 1}>{label}</option>)}
                </select></label>
                <button type="button" disabled={pending} onClick={() => void run(() => prepareVote(false))}>Prepare rejection</button>
              </> : null}
              {identity === 0 && review.status === "Approved" ? <button type="button" disabled={pending} onClick={() => void run(prepareActivation)}>Prepare batch activation</button> : null}
              {identity === 0 && ["Pending verification", "Approved"].includes(review.status) && signer?.address === review.manufacturer ?
                <button type="button" className="secondary" disabled={pending} onClick={() => setAction("withdraw_batch_review", { manufacturer: signer.address, review: reviewKey }, {})}>Prepare withdrawal</button> : null}
            </> : null}
          </section>
          {signer ? <ShipmentVerification signer={signer.address} isManufacturer={identity === 0}
            distributor={wallets[6].address} pending={pending} onPrepare={setAction} onClearPlan={() => setPlan(null)}
            confirmedShipment={submission?.status === "confirmed" ? plan?.accounts.shipment ?? null : null} /> : null}
        </div>
        <aside>{plan ? <ActionPlanCard key={plan.request_id} plan={plan} connectedWallet={signer?.address ?? null}
          supportsTransactionV0={!!signer} simulation={simulation} simulating={simulating} submitting={submitting}
          submission={submission} submissionError={null}
          onSimulate={() => { setSimulating(true); void simulateActionPlan(plan).then(setSimulation).finally(() => setSimulating(false)); }}
          onSubmit={() => void submit()} /> : null}</aside>
      </div>
    </main>
  );
}
