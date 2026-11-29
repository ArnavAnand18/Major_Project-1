import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import QRCode from "qrcode";

import { verifyPublicTraceDirectly, type DirectPublicTrace } from "../lib/directPublicVerification";
import { batchIdFromQrPayload, publicVerificationUrl } from "../lib/qrPayload";

function expiryStatus(expiryDay: number): string { return Math.floor(Date.now() / 86_400_000) <= expiryDay ? "Within expiry date" : "Expired"; }
function isoDay(day: number): string { return new Date(day * 86_400_000).toISOString().slice(0, 10); }

export function PublicVerifier(): React.JSX.Element {
  const [batchId, setBatchId] = useState("");
  const [result, setResult] = useState<DirectPublicTrace | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [qrImage, setQrImage] = useState<string | null>(null);
  const [scanError, setScanError] = useState<string | null>(null);

  async function verifyBatch(value: string): Promise<void> {
    setLoading(true);
    setError(null);
    setResult(null);
    setQrImage(null);
    try {
      setResult(await verifyPublicTraceDirectly(value.trim()));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to verify this batch.");
    } finally {
      setLoading(false);
    }
  }

  async function verify(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    await verifyBatch(batchId);
  }

  useEffect(() => {
    const scannedBatch = new URLSearchParams(window.location.search).get("batch");
    if (scannedBatch) {
      setBatchId(scannedBatch);
      void verifyBatch(scannedBatch);
    }
  }, []);

  useEffect(() => {
    if (result === null) return;
    const payload = publicVerificationUrl(result.batchId, window.location.href);
    void QRCode.toDataURL(payload, { errorCorrectionLevel: "M", margin: 1, width: 240 })
      .then(setQrImage)
      .catch(() => setQrImage(null));
  }, [result]);

  async function scanQrImage(file: File): Promise<void> {
    setScanError(null);
    const Detector = (window as Window & {
      BarcodeDetector?: new (options: { formats: string[] }) => { detect: (source: ImageBitmap) => Promise<Array<{ rawValue: string }>> };
    }).BarcodeDetector;
    if (!Detector) {
      setScanError("This browser cannot scan image files. Enter the batch ID manually or open the QR link with your phone camera.");
      return;
    }
    try {
      const bitmap = await createImageBitmap(file);
      const matches = await new Detector({ formats: ["qr_code"] }).detect(bitmap);
      bitmap.close();
      if (!matches[0]?.rawValue) throw new Error("No QR code was found in that image.");
      const scannedBatch = batchIdFromQrPayload(matches[0].rawValue);
      setBatchId(scannedBatch);
      await verifyBatch(scannedBatch);
    } catch (reason) {
      setScanError(reason instanceof Error ? reason.message : "Unable to read that QR image.");
    }
  }

  const attentionRequired = result?.recalled || (result !== null && expiryStatus(result.expiryDay) === "Expired");

  return (
    <main className="public-main">
      <header className="public-hero">
        <p className="eyebrow">Public batch verification</p>
        <h1>Check a Pentavalent vaccine batch</h1>
        <p>Enter the batch ID from a label or QR code. This view reads and validates the original Batch account directly from local Solana RPC.</p>
      </header>

      <section className="verification-card">
        <form onSubmit={(event) => void verify(event)}>
          <label htmlFor="public-batch-id">Batch ID</label>
          <div className="verification-input-row">
            <input id="public-batch-id" value={batchId} onChange={(event) => setBatchId(event.target.value)} placeholder="For example: PENTA-INDEX-1792607222811" required />
            <button type="submit" disabled={loading || !batchId.trim()}>{loading ? "Checking…" : "Verify batch"}</button>
          </div>
          <label className="qr-upload">Scan a QR image (optional)
            <input type="file" accept="image/*" capture="environment" onChange={(event) => {
              const file = event.currentTarget.files?.[0];
              if (file) void scanQrImage(file);
              event.currentTarget.value = "";
            }} />
          </label>
          {scanError ? <p className="error-text" role="alert">{scanError}</p> : null}
        </form>
      </section>

      {error ? <section className="error-card public-result" role="alert">{error}</section> : null}
      {result ? (
        <section className={`verification-result ${attentionRequired ? "requires-attention" : "clear"}`} aria-live="polite">
          <p className="eyebrow">Verification result</p>
          <h2>{attentionRequired ? "Attention required" : "Batch record found"}</h2>
          <dl className="public-summary">
            <div><dt>Batch ID</dt><dd>{result.batchId}</dd></div>
            <div><dt>Product</dt><dd>{result.productCode}</dd></div>
            <div><dt>Expiry date</dt><dd>{isoDay(result.expiryDay)}</dd></div>
            <div><dt>Expiry status</dt><dd>{expiryStatus(result.expiryDay)}</dd></div>
            <div><dt>Recall status</dt><dd>{result.recalled ? "Recall recorded" : "No recall recorded"}</dd></div>
            <div><dt>Initial quantity</dt><dd>{result.initialQuantity.toString()}</dd></div>
            <div><dt>Public available stock</dt><dd>{result.inventories.reduce((sum, item) => sum + item.availableQuantity, 0n).toString()}</dd></div>
            <div><dt>Manual checkpoints</dt><dd>{result.checkpoints.length}</dd></div>
            <div><dt>Opened-vial records</dt><dd>{result.openings.length}</dd></div>
            <div><dt>Current on-chain custodian</dt><dd title={result.currentCustodianAddress}>{result.currentCustodianAddress}</dd></div>
          </dl>
          {result.checkpoints.length ? <section><h3>Manual simulated temperature history</h3><ul>{result.checkpoints.map((checkpoint, index) => <li key={`${checkpoint.capturedAt}-${index}`}>{checkpoint.facilityCode} · stage {checkpoint.stage} · {checkpoint.temperatureTenths === null ? "not recorded" : `${checkpoint.temperatureTenths / 10} °C`} · status {checkpoint.status}</li>)}</ul></section> : null}
          {result.checkpoints.some((checkpoint) => checkpoint.status === 1) ? <p className="safety-note">Attention: one or more manual simulated checkpoints were recorded outside the 2–8 °C range. This does not itself determine potency or clinical suitability.</p> : null}
          {result.openings.length ? <section><h3>Opened-vial status</h3><p>{result.openings.some((opening) => BigInt(Math.floor(Date.now() / 1000)) <= opening.usableUntil) ? "At least one recorded opening is within its configured prototype window." : "Recorded opening window has ended."}</p></section> : null}
          {qrImage ? <section className="generated-qr"><h3>Public verification QR</h3><img src={qrImage} alt={`QR code for public verification of batch ${result.batchId}`} /><p>Contains only the public verification URL and batch ID. You may print or scan it.</p></section> : null}
          <p className="safety-note">This is a public traceability summary. It does not certify vaccine potency, continuous temperature compliance, or clinical suitability.</p>
        </section>
      ) : null}
    </main>
  );
}
