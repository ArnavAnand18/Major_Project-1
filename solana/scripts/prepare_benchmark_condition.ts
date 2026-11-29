/**
 * Prepare one named, disposable localnet condition for the vaccine benchmark.
 *
 * This script performs only prerequisite transactions (batch registration,
 * centre stock transfers, and pre-opened vials for later consumption). Those
 * transactions are deliberately excluded from benchmark timing. A condition
 * is never reused: its run label becomes part of every batch ID.
 */
import * as anchor from "@coral-xyz/anchor";
import { createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";

type Operation = "record_temperature_checkpoint" | "transfer_quantity" | "record_vial_opening" | "consume_doses";
type Row = { transaction_id: string; operation: Operation; batch_label: string; authority_label: string; fee_payer_label: string; writable_accounts: string; is_conflicting: string; seed: string };
type StoredKeys = { manufacturers: number[][]; distributors: number[][]; centres: number[][]; feePayers: number[][] };
type BatchPlan = { label: string; batchId: string; digest: Buffer; batch: anchor.web3.PublicKey; manufacturer: anchor.web3.Keypair; centre?: anchor.web3.Keypair; rows: Row[] };

const INITIAL_QUANTITY = 10_000;
const CENTRE_SETUP_QUANTITY = 500;
const TRANSFER_QUANTITY = 10;
const CONSUME_QUANTITY = 1;
const SETUP_CONCURRENCY = 8;

function hash(value: string | Buffer): Buffer { return createHash("sha256").update(value).digest(); }
function keypairs(keys: number[][]): anchor.web3.Keypair[] { return keys.map((key) => anchor.web3.Keypair.fromSecretKey(Uint8Array.from(key))); }
function pda(program: anchor.web3.PublicKey, ...seeds: Buffer[]): anchor.web3.PublicKey { return anchor.web3.PublicKey.findProgramAddressSync(seeds, program)[0]; }
function role(program: anchor.web3.PublicKey, actor: anchor.web3.PublicKey): anchor.web3.PublicKey { return pda(program, Buffer.from("role_assignment"), actor.toBuffer()); }
function inventory(program: anchor.web3.PublicKey, batch: anchor.web3.PublicKey, actor: anchor.web3.PublicKey): anchor.web3.PublicKey { return pda(program, Buffer.from("inventory"), batch.toBuffer(), actor.toBuffer()); }
function actorIndex(label: string): number {
  const match = /:(\d{3})$/.exec(label);
  if (!match) throw new Error(`Invalid actor label: ${label}`);
  return Number(match[1]) - 1;
}
function readManifest(path: string): Row[] {
  const [header, ...lines] = readFileSync(path, "utf8").trim().split(/\r?\n/);
  const columns = header.split("\t");
  const value = (fields: string[], name: string) => {
    const index = columns.indexOf(name); if (index < 0) throw new Error(`Manifest has no ${name} column.`); return fields[index];
  };
  return lines.filter(Boolean).map((line) => {
    const fields = line.split("\t");
    return { transaction_id: value(fields, "transaction_id"), operation: value(fields, "operation") as Operation, batch_label: value(fields, "batch_label"), authority_label: value(fields, "authority_label"), fee_payer_label: value(fields, "fee_payer_label"), writable_accounts: value(fields, "writable_accounts"), is_conflicting: value(fields, "is_conflicting"), seed: value(fields, "seed") };
  });
}
async function simulateAndConfirm(connection: anchor.web3.Connection, transaction: anchor.web3.Transaction, signers: anchor.web3.Keypair[]): Promise<void> {
  const latest = await connection.getLatestBlockhash("confirmed");
  transaction.feePayer = signers[0].publicKey; transaction.recentBlockhash = latest.blockhash; transaction.sign(...signers);
  const simulation = await connection.simulateTransaction(transaction, undefined, false);
  if (simulation.value.err !== null) throw new Error(`Setup simulation failed: ${JSON.stringify(simulation.value.err)}`);
  const signature = await connection.sendRawTransaction(transaction.serialize(), { skipPreflight: false });
  const confirmed = await connection.confirmTransaction({ signature, ...latest }, "confirmed");
  if (confirmed.value.err !== null) throw new Error(`Setup confirmation failed: ${JSON.stringify(confirmed.value.err)}`);
}
async function forEachConcurrent<T>(items: T[], workerCount: number, work: (item: T) => Promise<void>): Promise<void> {
  let next = 0;
  await Promise.all(Array.from({ length: Math.min(workerCount, items.length) }, async () => {
    while (next < items.length) {
      const item = items[next]; next += 1;
      await work(item);
    }
  }));
}
function checkpointDigest(batch: anchor.web3.PublicKey, actor: anchor.web3.PublicKey, facilityCode: string): Buffer {
  const time = Buffer.alloc(8); time.writeBigInt64LE(1_792_800_000n);
  const facility = Buffer.from(facilityCode); const length = Buffer.alloc(4); length.writeUInt32LE(facility.length);
  const temperature = Buffer.alloc(2); temperature.writeInt16LE(50);
  return hash(Buffer.concat([batch.toBuffer(), actor.toBuffer(), Buffer.from([0]), length, facility, time, Buffer.from([1]), temperature, Buffer.from([0, 0]) ]));
}

async function main(): Promise<void> {
  const [runLabel, manifestArg] = process.argv.slice(2);
  if (!runLabel || !manifestArg) throw new Error("Usage: prepare_benchmark_condition <run-label> <manifest.tsv>");
  if (!/^[A-Za-z0-9-]{1,24}$/.test(runLabel)) throw new Error("run-label must contain only letters, digits, and hyphens (maximum 24). ");
  const manifestPath = resolve(process.cwd(), manifestArg); if (!existsSync(manifestPath)) throw new Error(`Manifest not found: ${manifestPath}`);
  const rows = readManifest(manifestPath); if (rows.length === 0 || rows.length > 800) throw new Error("Manifest must contain 1 to 800 rows.");
  const provider = anchor.AnchorProvider.env(); anchor.setProvider(provider);
  if (provider.connection.rpcEndpoint !== "http://127.0.0.1:8899") throw new Error(`Localnet only; received ${provider.connection.rpcEndpoint}.`);
  const idl = JSON.parse(readFileSync(resolve(__dirname, "../target/idl/vaccine_supply_chain.json"), "utf8")) as anchor.Idl;
  const program = new anchor.Program(idl, provider); const programId = program.programId;
  const stored = JSON.parse(readFileSync(resolve(__dirname, "../benchmark-keys/localnet-benchmark-keys.json"), "utf8")) as StoredKeys;
  const manufacturers = keypairs(stored.manufacturers); const centres = keypairs(stored.centres); const payers = keypairs(stored.feePayers);
  if (manufacturers.length < 100 || centres.length < 100 || payers.length < rows.length) throw new Error("Run benchmark:setup before preparing a condition.");

  const plans = new Map<string, BatchPlan>();
  for (const row of rows) {
    let plan = plans.get(row.batch_label);
    if (!plan) {
      const sourceIndex = row.batch_label === "batch:hot" ? 0 : actorIndex(row.authority_label);
      const batchId = `BENCH-${runLabel}-${plans.size + 1}`;
      // The on-chain program derives the PDA and validates this exact digest
      // from the human-readable batch ID, so both values must remain paired.
      const digest = hash(batchId);
      plan = { label: row.batch_label, batchId, digest, batch: pda(programId, Buffer.from("vaccine_batch"), digest), manufacturer: manufacturers[sourceIndex], rows: [] };
      plans.set(row.batch_label, plan);
    }
    plan.rows.push(row);
    if (row.operation === "record_vial_opening" || row.operation === "consume_doses") plan.centre = centres[row.batch_label === "batch:hot" ? 0 : actorIndex(row.authority_label)];
  }
  const batchAddresses = [...plans.values()].map((plan) => plan.batch);
  const existing: Array<anchor.web3.AccountInfo<Buffer> | null> = [];
  for (let start = 0; start < batchAddresses.length; start += 100) {
    existing.push(...await provider.connection.getMultipleAccountsInfo(batchAddresses.slice(start, start + 100), "confirmed"));
  }
  if (existing.some((account) => account != null)) throw new Error(`Run label ${runLabel} already has on-chain batches; choose a new label.`);

  let registered = 0; let centreStocked = 0; let preopened = 0;
  await forEachConcurrent([...plans.values()], SETUP_CONCURRENCY, async (plan) => {
    const manufacturerInventory = inventory(programId, plan.batch, plan.manufacturer.publicKey);
    const registration = await (program.methods as any).registerBatch({ batchId: plan.batchId, batchIdDigest: [...plan.digest], productCode: "PENTAVALENT", manufactureDay: 20_000, expiryDay: 40_000, initialQuantity: new anchor.BN(INITIAL_QUANTITY), documentHash: null }).accounts({ manufacturer: plan.manufacturer.publicKey, roleAssignment: role(programId, plan.manufacturer.publicKey), batch: plan.batch, manufacturerInventory }).transaction();
    await simulateAndConfirm(provider.connection, registration, [plan.manufacturer]); registered += 1;
    if (plan.centre) {
      const centreInventory = inventory(programId, plan.batch, plan.centre.publicKey);
      const transfer = await (program.methods as any).transferQuantity(new anchor.BN(CENTRE_SETUP_QUANTITY)).accounts({ sourceFacility: plan.manufacturer.publicKey, sourceRole: role(programId, plan.manufacturer.publicKey), batch: plan.batch, sourceInventory: manufacturerInventory, destinationRole: role(programId, plan.centre.publicKey), destinationFacility: plan.centre.publicKey, payer: plan.manufacturer.publicKey, destinationInventory: centreInventory }).transaction();
      await simulateAndConfirm(provider.connection, transfer, [plan.manufacturer]); centreStocked += 1;
      // Consumption only reads the vial-opening account. One genuine opened
      // vial per Batch/Centre pair is therefore a sufficient prerequisite,
      // avoids serial setup inflation for a hot batch, and leaves the measured
      // Batch and inventory write conflicts unchanged.
      if (plan.rows.some((candidate) => candidate.operation === "consume_doses")) {
        const nonce = hash(`${runLabel}:${plan.label}:preopen`);
        const vialOpening = pda(programId, Buffer.from("vial_opening"), plan.batch.toBuffer(), plan.centre.publicKey.toBuffer(), nonce);
        const opening = await (program.methods as any).recordVialOpening([...nonce]).accounts({ centre: plan.centre.publicKey, centreRole: role(programId, plan.centre.publicKey), batch: plan.batch, centreInventory, openVialPolicy: pda(programId, Buffer.from("open_vial_policy")), payer: plan.centre.publicKey, vialOpening }).transaction();
        await simulateAndConfirm(provider.connection, opening, [plan.centre]); preopened += 1;
      }
    }
  });
  const condition = { runLabel, manifest: manifestPath, programId: programId.toBase58(), transactionsToMeasure: rows.length, batchesRegistered: registered, centreInventoriesPrepared: centreStocked, preopenedVials: preopened, measuredOperations: { checkpoint: rows.filter((row) => row.operation === "record_temperature_checkpoint").length, transfer: rows.filter((row) => row.operation === "transfer_quantity").length, vialOpening: rows.filter((row) => row.operation === "record_vial_opening").length, consume: rows.filter((row) => row.operation === "consume_doses").length } };
  console.log(JSON.stringify(condition, null, 2));
}
main().catch((error) => { console.error(error); process.exitCode = 1; });
