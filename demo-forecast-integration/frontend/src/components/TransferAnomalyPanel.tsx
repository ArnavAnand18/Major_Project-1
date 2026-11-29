import { useEffect, useRef, useState } from "react";
import { getOnChainAiStatus, getTransferAnomalies, type OnChainAiStatus, type TransferAnomalyReview } from "../lib/api";

const shortAddress = (wallet: string) => `${wallet.slice(0, 6)}…${wallet.slice(-5)}`;

export function TransferAnomalyPanel({ actorId, batchId }: { actorId: string; batchId: string }): React.JSX.Element {
  const [review, setReview] = useState<TransferAnomalyReview | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [training, setTraining] = useState<OnChainAiStatus | null>(null);
  const active = useRef<AbortController | null>(null);

  useEffect(() => () => active.current?.abort(), []);
  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function update() {
      try {
        const status = await getOnChainAiStatus(controller.signal);
        if (!controller.signal.aborted) setTraining(status);
      } catch {
        if (!controller.signal.aborted) setTraining(null);
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(() => void update(), 5000);
      }
    }
    void update();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, []);

  async function loadReview(): Promise<void> {
    const controller = new AbortController();
    active.current = controller;
    setLoading(true);
    setError("");
    setReview(null);
    try {
      const nextReview = await getTransferAnomalies(actorId.trim(), batchId.trim(), controller.signal);
      if (!controller.signal.aborted) setReview(nextReview);
    } catch (reason) {
      if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : "Could not review transfers.");
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }

  return (
    <section className="form-card compact">
      <h2>AI transfer anomaly review</h2>
      <p>Rank confirmed dose transfers for staff review using dose quantity and days until expiry at transfer. Scores help staff choose which transfers to review.</p>
      {training?.sync === "ready" ? (
        <p className="next-step">
          Finalized slot {training.finalized_slot} · {training.consumption_events} dose records · {training.transfer_events} transfer records.
          {" "}{training.forecast_series_ready} centre and product forecasts ready.
          {" "}{training.anomaly_model_version
            ? `Transfer model ${training.anomaly_model_version.split(":").at(-1)} trained on ${training.anomaly_training_rows} records.`
            : "Collecting transfer history for training."}
        </p>
      ) : <p className="next-step">{training?.sync === "retrying" ? "Training history refresh will retry." : "Waiting for finalized training history."}</p>}
      <button type="button" disabled={loading || !actorId.trim() || !batchId.trim()} onClick={() => void loadReview()}>
        {loading ? "Reading confirmed transfers…" : "Review confirmed transfers"}
      </button>
      {error ? <p className="error-text" role="alert">{error}</p> : null}
      {review ? (
        <div aria-live="polite">
          <p>Batch <strong>{review.batch_id}</strong>. Checked {review.inspected_signatures} recent localnet signatures, up to {review.history_limit}.</p>
          <p>{review.training_source === "solana_finalized"
            ? `Model trained on ${review.training_rows} finalized Solana transfers.`
            : "Using the synthetic demo model until a current model trained on finalized transfers is available."}</p>
          {review.unavailable_transactions > 0 ? <p className="warning-text">Transfer history may be incomplete. Localnet could not provide full records for {review.unavailable_transactions} of these transactions.</p> : null}
          {review.transfers.length === 0 ? <p>No confirmed quantity transfers are available in this history window. Confirm a new quantity transfer for this batch and review again.</p> : null}
          {review.transfers.map((entry) => (
            <details key={`${entry.signature}:${entry.event_index}`}>
              <summary><strong>{entry.review_priority === "high" ? "High" : entry.review_priority === "medium" ? "Medium" : "Low"} priority</strong> · {entry.quantity} doses · {entry.expiry_days_at_transfer < 0 ? `${-entry.expiry_days_at_transfer} days past expiry` : `${entry.expiry_days_at_transfer} days until expiry`}</summary>
              <p>{shortAddress(entry.source)} → {shortAddress(entry.destination)} · {new Date(entry.block_time).toLocaleString()}</p>
              <p>Isolation Forest score {entry.score.toFixed(3)}. Higher scores indicate a more unusual combination of quantity and expiry.</p>
              <p style={{ overflowWrap: "anywhere" }}>Transaction signature <code>{entry.signature}</code></p>
            </details>
          ))}
        </div>
      ) : null}
    </section>
  );
}
