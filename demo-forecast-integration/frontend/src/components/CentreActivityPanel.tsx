import { useEffect, useState } from "react";

import { readCentreTraceDirectly, type DirectCentreTrace } from "../lib/directPublicVerification";

type Props = {
  batchId: string;
  connectedWallet: string | null;
};

function displayTime(value: bigint): string {
  return new Date(Number(value) * 1000).toLocaleString();
}

export function CentreActivityPanel({ batchId, connectedWallet }: Props): React.JSX.Element {
  const [centreWallet, setCentreWallet] = useState(connectedWallet ?? "");
  const [activity, setActivity] = useState<DirectCentreTrace | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (connectedWallet !== null) setCentreWallet(connectedWallet);
  }, [connectedWallet]);

  async function load(): Promise<void> {
    setLoading(true);
    setError(null);
    try {
      setActivity(await readCentreTraceDirectly(batchId.trim(), centreWallet.trim()));
    } catch (reason) {
      setActivity(null);
      setError(reason instanceof Error ? reason.message : "Unable to read Solana accounts.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="form-card centre-activity-card">
      <div className="section-heading-row">
        <div>
          <h2>Centre inventory and vial status</h2>
          <p className="next-step">Direct Solana RPC read — no application API or indexed database is used.</p>
        </div>
        <button type="button" onClick={() => void load()} disabled={loading || !centreWallet.trim() || !batchId.trim()}>
          {loading ? "Reading…" : "Read on-chain status"}
        </button>
      </div>
      <label>Vaccination-centre wallet
        <input value={centreWallet} onChange={(event) => setCentreWallet(event.target.value)} placeholder="Centre public wallet address" required />
      </label>
      {error ? <p className="error-text" role="alert">{error}</p> : null}
      {activity ? (
        <div className="centre-activity-results">
          <p className="safety-note">Values below come from program-owned accounts validated in this browser. They show aggregate stock only; no patient or clinical data is read or stored.</p>
          <dl className="inventory-summary">
            <div><dt>Batch</dt><dd>{activity.batchId}</dd></div>
            <div><dt>Available on-chain quantity</dt><dd>{activity.inventory?.availableQuantity.toString() ?? "No inventory account"}</dd></div>
            <div><dt>Total received quantity</dt><dd>{activity.inventory?.totalReceivedQuantity.toString() ?? "—"}</dd></div>
            <div><dt>Centre wallet</dt><dd>{activity.centreWallet}</dd></div>
          </dl>
          <h3>Immutable vial openings</h3>
          {activity.openings.length ? (
            <ul className="activity-list">
              {activity.openings.map((opening, index) => (
                <li key={`${opening.openedAt}:${index}`}>
                  <strong>Opened {displayTime(opening.openedAt)}</strong>
                  <span>Usable until {displayTime(opening.usableUntil)}</span>
                  <span>{BigInt(Math.floor(Date.now() / 1000)) <= opening.usableUntil ? "Within configured prototype window" : "Configured prototype window ended"}</span>
                </li>
              ))}
            </ul>
          ) : <p className="next-step">No vial-opening account exists for this centre and batch.</p>}
        </div>
      ) : null}
    </section>
  );
}
