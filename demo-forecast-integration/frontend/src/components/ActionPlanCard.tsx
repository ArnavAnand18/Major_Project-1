import { useEffect, useState } from "react";

import type { ChainActionPlan } from "../lib/api";
import type { SimulationResult } from "../lib/simulation";
import type { SubmissionResult } from "../lib/submission";

type Props = {
  plan: ChainActionPlan;
  connectedWallet: string | null;
  onSimulate: () => void;
  simulating: boolean;
  simulation: SimulationResult | null;
  supportsTransactionV0: boolean;
  onSubmit: () => void;
  submitting: boolean;
  submission: SubmissionResult | null;
  submissionError: string | null;
};

export function ActionPlanCard({ plan, connectedWallet, onSimulate, simulating, simulation, supportsTransactionV0, onSubmit, submitting, submission, submissionError }: Props): React.JSX.Element {
  const walletMatches = connectedWallet === plan.expected_signer_wallet;
  const [approved, setApproved] = useState(false);
  const readyToSubmit = walletMatches && supportsTransactionV0 && simulation?.ok === true && approved && !submitting && !submission;

  useEffect(() => {
    setApproved(false);
  }, [plan.request_id]);

  return (
    <section className="plan-card" aria-live="polite">
      <p className="eyebrow">Unsigned chain action</p>
      <h2>{plan.instruction}</h2>
      {!submission && !submitting ? <p className="pending">Pending wallet signature — no blockchain state has changed.</p> : null}
      <dl className="plan-summary">
        <div><dt>Request</dt><dd>{plan.request_id}</dd></div>
        <div><dt>Cluster</dt><dd>{plan.cluster}</dd></div>
        <div><dt>Required signer</dt><dd>{plan.expected_signer_wallet}</dd></div>
      </dl>
      {connectedWallet ? (
        <p className={walletMatches ? "success-text" : "warning-text"}>
          {walletMatches ? "Connected wallet matches the required signer." : "Connected wallet does not match the required signer."}
        </p>
      ) : <p className="warning-text">Connect the enrolled public wallet before a future signing step.</p>}
      {connectedWallet && !supportsTransactionV0 ? <p className="warning-text">This wallet cannot sign the version-0 localnet transaction used by this prototype.</p> : null}
      <details>
        <summary>Review public accounts and instruction arguments</summary>
        <pre>{JSON.stringify({ accounts: plan.accounts, args: plan.args }, null, 2)}</pre>
      </details>
      <p className="next-step">{plan.next_step}</p>
      <button type="button" className="secondary" onClick={onSimulate} disabled={simulating}>
        {simulating ? "Simulating localnet transaction…" : "Simulate locally (no signature)"}
      </button>
      {simulation ? (
        simulation.ok ? (
          <p className="success-text">Simulation succeeded: estimated {simulation.computeUnitLimit} compute units{simulation.loadedAccountsDataSizeLimit === undefined ? "." : ` and ${simulation.loadedAccountsDataSizeLimit} bytes of account data.`}</p>
        ) : <p className="error-text">Simulation did not succeed: {simulation.message}</p>
      ) : null}
      <p className="safety-note">Simulation is unsigned and cannot broadcast a transaction. Review the details above before approving a wallet request.</p>
      <label className="approval-check">
        <input type="checkbox" checked={approved} onChange={(event) => setApproved(event.target.checked)} disabled={!simulation?.ok || !walletMatches || !supportsTransactionV0 || submitting} />
        I reviewed this localnet action and approve the wallet signature request.
      </label>
      <button type="button" onClick={onSubmit} disabled={!readyToSubmit}>
        {submitting ? "Awaiting wallet and localnet confirmation…" : "Sign and submit to localnet"}
      </button>
      {submission?.status === "confirmed" ? <p className="success-text">Localnet confirmed the transaction. <code style={{ overflowWrap: "anywhere" }}>{submission.signature}</code></p> : null}
      {submission?.status === "confirmation_pending" ? <p className="warning-text">Confirmation pending. Check this signature on localnet before retrying. <code style={{ overflowWrap: "anywhere" }}>{submission.signature}</code></p> : null}
      {submission?.status === "failed" ? <p className="error-text">Localnet reported that the transaction failed. <code style={{ overflowWrap: "anywhere" }}>{submission.signature}</code></p> : null}
      {submissionError ? <p className="error-text">Transaction was not completed: {submissionError}</p> : null}
    </section>
  );
}
