import { useEffect, useRef, useState } from "react";
import { requestForecastTransfer, type ChainActionPlan, type ForecastPreview } from "../lib/api";

type Props = {
  actorId: string;
  batchId: string;
  destinationId: string;
  sourceRole: "distributor" | "centre";
  disabled: boolean;
  onPlan: (plan: ChainActionPlan) => void;
};

export function ForecastTransferPanel({ actorId, batchId, destinationId, sourceRole, disabled, onPlan }: Props): React.JSX.Element {
  const [preview, setPreview] = useState<ForecastPreview | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const active = useRef<AbortController | null>(null);
  const ready = !disabled && !busy && Boolean(actorId.trim() && batchId.trim() && destinationId.trim());
  const distributor = sourceRole === "distributor";

  useEffect(() => () => active.current?.abort(), []);

  async function request(reviewed?: ForecastPreview): Promise<void> {
    const controller = new AbortController();
    active.current?.abort();
    active.current = controller;
    setBusy(true);
    setError("");
    if (!reviewed) setPreview(null);
    try {
      const result = await requestForecastTransfer(actorId.trim(), batchId.trim(), destinationId.trim(), controller.signal, reviewed);
      if (controller.signal.aborted) return;
      setPreview(result.preview);
      if (result.plan) onPlan(result.plan);
    } catch (reason) {
      if (controller.signal.aborted) return;
      setPreview(null);
      setError(reason instanceof Error ? reason.message : "Could not prepare the forecast transfer.");
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  return (
    <>
      <hr />
      <h3>{distributor ? "Forecast-assisted replenishment" : "Forecast-assisted redistribution"}</h3>
      <p>{distributor ? "Enter the receiving vaccination centre’s actor ID above." : "Enter the destination centre’s actor ID above."} The suggested transfer uses the selected batch’s confirmed localnet balances.</p>
      <button type="button" disabled={!ready} onClick={() => void request()}>Preview forecast</button>
      {busy ? <p role="status">Reading localnet stock and calculating the forecast…</p> : null}
      {error ? <p className="error-text" role="alert">{error}</p> : null}
      {preview ? (
        <div aria-live="polite">
          <p>Forecast month {preview.forecast_start.slice(0, 7)}. Batch expiry {preview.expiry}.</p>
          <p>{preview.training_source === "solana_finalized"
            ? "Forecast trained on finalized Solana dose-consumption records for these centres."
            : "Using synthetic demo history while a current on-chain forecast is unavailable for these centres."}</p>
          <ul>
            <li>{distributor ? "Distributor" : "Source centre"} has {preview.source_stock} doses.
              {preview.source_forecast !== null ? ` Forecast usage ${preview.source_forecast} doses.` : null}</li>
            <li>Destination centre has {preview.destination_stock} doses. Forecast usage {preview.destination_forecast} doses.</li>
          </ul>
          <p><strong>{preview.quantity > 0 ? `Suggested transfer of ${preview.quantity} doses` : "No transfer suggested for this batch."}</strong></p>
          {preview.quantity > 0 ? <button type="button" disabled={!ready} onClick={() => void request(preview)}>Review and prepare transfer</button> : null}
        </div>
      ) : null}
    </>
  );
}
