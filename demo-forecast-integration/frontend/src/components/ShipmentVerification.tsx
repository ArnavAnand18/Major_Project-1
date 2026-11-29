import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { address, getAddressDecoder, getAddressEncoder } from "@solana/kit";
import type { ChainActionPlan } from "../lib/api";
import { accountData, digest, encoder, hex, pda, SYSTEM } from "../lib/verificationChain";

const statuses = ["In transit", "Disputed", "Receipt matched", "Released by council", "Rejected by council"];

type Shipment = {
  key: string;
  batch: string;
  manufacturer: string;
  distributor: string;
  dispatched: number;
  received: number;
  released: number;
  dispatchHash: string;
  receiptHash: string;
  status: number;
  reportsMatch: boolean;
  votes: string[];
  council: string[];
};

async function readShipment(key: string): Promise<Shipment> {
  const [bytes, council] = await Promise.all([
    accountData(key, "Shipment"),
    pda("verifier_council").then((councilKey) => accountData(councilKey, "VerifierCouncil"))
  ]);
  if (bytes.length !== 221 || council.length !== 169 || bytes[216] >= statuses.length || bytes[217] > 1) {
    throw new Error("Invalid shipment or council data.");
  }
  const view = new DataView(bytes.buffer);
  const decodeAddress = getAddressDecoder();
  const publicKey = (offset: number) => decodeAddress.decode(bytes.subarray(offset, offset + 32));
  const quantity = (offset: number) => {
    const value = Number(view.getBigUint64(offset, true));
    if (!Number.isSafeInteger(value)) throw new Error("Shipment quantity exceeds the demo's supported range.");
    return value;
  };
  return {
    key,
    batch: publicKey(8), manufacturer: publicKey(40), distributor: publicKey(72),
    dispatched: quantity(104), received: quantity(112), released: quantity(120),
    dispatchHash: hex(bytes.subarray(128, 160)), receiptHash: hex(bytes.subarray(160, 192)),
    status: bytes[216], reportsMatch: bytes[217] === 1,
    votes: Array.from({ length: 5 }, (_, index) => {
      if ((bytes[218] & (1 << index)) !== 0) return "Release";
      if ((bytes[219] & (1 << index)) !== 0) return "Reject";
      return "Awaiting vote";
    }),
    council: Array.from({ length: 5 }, (_, index) => decodeAddress.decode(council.subarray(8 + index * 32, 40 + index * 32)))
  };
}

async function fileHash(form: FormData, name: string): Promise<string> {
  const file = form.get(name);
  if (!(file instanceof File) || file.size === 0) throw new Error("Choose a non-empty evidence file.");
  return hex(await digest(await file.arrayBuffer()));
}

function doseCount(form: FormData): number {
  const value = String(form.get("quantity") ?? "");
  const quantity = Number(value);
  if (!/^\d+$/.test(value) || !Number.isSafeInteger(quantity)) throw new Error("Enter a whole dose count.");
  return quantity;
}

async function batchAccounts(id: string) {
  const batchId = id.trim();
  const bytes = encoder.encode(batchId);
  if (bytes.length < 1 || bytes.length > 64) throw new Error("Enter a valid batch ID.");
  const batch = await pda("vaccine_batch", await digest(bytes.buffer));
  return { batch, shipment: await pda("shipment", getAddressEncoder().encode(address(batch))) };
}

type Props = {
  signer: string;
  isManufacturer: boolean;
  distributor: string;
  pending: boolean;
  confirmedShipment: string | null;
  onPrepare: (action: ChainActionPlan["action"], accounts: Record<string, string>, args: Record<string, unknown>) => void;
  onClearPlan: () => void;
};

export function ShipmentVerification({ signer, isManufacturer, distributor, pending, confirmedShipment, onPrepare, onClearPlan }: Props) {
  const [batchId, setBatchId] = useState("");
  const [shipment, setShipment] = useState<Shipment | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [working, setWorking] = useState(false);
  const busy = pending || working;

  async function run(work: () => Promise<void>) {
    setError(null);
    setWorking(true);
    try { await work(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : String(cause)); }
    finally { setWorking(false); }
  }

  useEffect(() => {
    if (!confirmedShipment) return;
    let current = true;
    readShipment(confirmedShipment).then(
      (record) => { if (current) setShipment(record); },
      (cause) => { if (current) setError(String(cause)); }
    );
    return () => { current = false; };
  }, [confirmedShipment]);

  function prepareDispatch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    void run(async () => {
      const { batch, shipment: shipmentKey } = await batchAccounts(batchId);
      const destination = address(String(form.get("distributor")).trim());
      const enc = getAddressEncoder();
      const manufacturerKey = enc.encode(address(signer));
      const expectedQuantity = doseCount(form);
      if (expectedQuantity === 0) throw new Error("Dispatch at least one dose.");
      onPrepare("dispatch_shipment", {
        manufacturer: signer, manufacturer_role: await pda("role_assignment", manufacturerKey),
        batch, source_inventory: await pda("inventory", enc.encode(address(batch)), manufacturerKey),
        distributor: destination, distributor_role: await pda("role_assignment", enc.encode(destination)),
        shipment: shipmentKey, system_program: SYSTEM
      }, { expected_quantity: expectedQuantity, evidence_hash_hex: await fileHash(form, "dispatch") });
    });
  }

  async function receiptAccounts(record: Shipment) {
    const enc = getAddressEncoder();
    return {
      batch: record.batch, shipment: record.key,
      manufacturer_hold: await pda("manufacturer_hold", enc.encode(address(record.manufacturer))),
      destination_inventory: await pda("inventory", enc.encode(address(record.batch)), enc.encode(address(record.distributor)))
    };
  }

  function prepareReceipt(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const record = shipment;
    if (!record || record.distributor !== signer) return;
    void run(async () => {
      const reportsMatch = form.get("report_status") === "match";
      if (reportsMatch && await fileHash(form, "dispatch") !== record.dispatchHash) {
        throw new Error("The dispatch file differs from the committed evidence. Record a report concern if you cannot verify it.");
      }
      onPrepare("record_shipment_receipt", {
        distributor: signer, distributor_role: await pda("role_assignment", getAddressEncoder().encode(address(signer))),
        ...await receiptAccounts(record), system_program: SYSTEM
      }, {
        received_quantity: doseCount(form), evidence_hash_hex: await fileHash(form, "receipt"),
        reports_match: reportsMatch
      });
    });
  }

  function prepareDecision(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const record = shipment;
    if (!record || !record.council.includes(signer)) return;
    const decision = (event.nativeEvent as SubmitEvent).submitter?.getAttribute("value");
    if (decision !== "release" && decision !== "reject") return;
    const approve = decision === "release";
    void run(async () => {
      if (approve && (form.get("checked") !== "on"
        || await fileHash(form, "dispatch") !== record.dispatchHash
        || await fileHash(form, "receipt") !== record.receiptHash)) {
        throw new Error("To vote for release, verify both original files and confirm the quantity and reports.");
      }
      onPrepare("vote_shipment_dispute", {
        verifier: signer, council: await pda("verifier_council"), ...await receiptAccounts(record)
      }, { approve_release: approve });
    });
  }

  const vote = shipment?.council.indexOf(signer) ?? -1;
  return <section className="form-card compact">
    <h2>Distributor receipt and disputes</h2>
    <label>Batch ID<input value={batchId} disabled={busy} onChange={(event) => {
      setBatchId(event.target.value); setShipment(null); setError(null); onClearPlan();
    }} /></label>
    <button type="button" disabled={busy || !batchId.trim()} onClick={() => void run(async () => {
      onClearPlan();
      setShipment(null);
      setShipment(await readShipment((await batchAccounts(batchId)).shipment));
    })}>Read shipment from localnet</button>
    {error ? <p role="alert" className="error-text">{error}</p> : null}

    {isManufacturer && !shipment ? <form onSubmit={prepareDispatch}>
      <label>Distributor wallet<input name="distributor" defaultValue={distributor} required /></label>
      <label>Doses to dispatch<input name="quantity" type="number" min="1" step="1" required /></label>
      <label>Dispatch evidence<input name="dispatch" type="file" required /></label>
      <p>Dispatch sets aside all available manufacturer stock until the distributor signs a receipt.</p>
      <button disabled={busy || !batchId.trim()} type="submit">Prepare dispatch</button>
    </form> : null}

    {shipment ? <>
      <p><strong>{statuses[shipment.status]}</strong> · {shipment.dispatched} dispatched</p>
      {shipment.status > 0 ? <p>{shipment.received} counted · {shipment.released} released · {shipment.reportsMatch ? "Reports matched" : "Report concern recorded"}</p> : null}
      <details>
        <summary>Public shipment record and evidence hashes</summary>
        <p style={{ overflowWrap: "anywhere" }}>Shipment <code>{shipment.key}</code></p>
        <p style={{ overflowWrap: "anywhere" }}>Manufacturer <code>{shipment.manufacturer}</code></p>
        <p style={{ overflowWrap: "anywhere" }}>Distributor <code>{shipment.distributor}</code></p>
        <p style={{ overflowWrap: "anywhere" }}>Dispatch evidence <code>{shipment.dispatchHash}</code></p>
        {shipment.status > 0 ? <p style={{ overflowWrap: "anywhere" }}>Receipt evidence <code>{shipment.receiptHash}</code></p> : null}
      </details>
      {shipment.status === 0 && signer === shipment.distributor ? <form key={signer} onSubmit={prepareReceipt}>
        <label>Actual doses counted<input name="quantity" type="number" min="0" step="1" required /></label>
        <label>Dispatch evidence (required to confirm a match)<input name="dispatch" type="file" /></label>
        <label>Signed receipt evidence<input name="receipt" type="file" required /></label>
        <label>Report check<select name="report_status" defaultValue="" required>
          <option value="" disabled>Choose the result of your report check</option>
          <option value="match">Issuer and batch details checked</option>
          <option value="concern">Problem with the reports or batch details</option>
        </select></label>
        <button disabled={busy} type="submit">Prepare signed receipt</button>
      </form> : null}
      {shipment.status === 1 ? <p>Stock is on hold. This manufacturer cannot submit or activate new batches until its shipment disputes are resolved.</p> : null}
      {[1, 3, 4].includes(shipment.status) ? <ul>{shipment.votes.map((result, index) =>
        <li key={shipment.council[index]} title={shipment.council[index]}>Verifier {index + 1} · {result}</li>)}</ul> : null}
      {shipment.status === 1 && vote >= 0 && shipment.votes[vote] === "Awaiting vote" ? <form key={signer} onSubmit={prepareDecision}>
        <label>Dispatch evidence<input name="dispatch" type="file" /></label>
        <label>Receipt evidence<input name="receipt" type="file" /></label>
        <label className="approval-check"><input type="checkbox" name="checked" />I checked the reports and can justify releasing the confirmed quantity.</label>
        <div className="button-row">
          <button disabled={busy || shipment.received === 0} type="submit" value="release">Prepare vote to release {Math.min(shipment.dispatched, shipment.received)} doses</button>
          <button disabled={busy} type="submit" value="reject" className="danger">Prepare vote to reject delivery</button>
        </div>
      </form> : null}
    </> : null}
  </section>;
}
