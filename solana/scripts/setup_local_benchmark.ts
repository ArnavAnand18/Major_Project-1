/** Create/reuse disposable local identities for the benchmark. */
import * as anchor from "@coral-xyz/anchor";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";

// The same disposable identities prepare many fresh benchmark conditions.
// Give them ample local-only balance so rent does not become an experimental
// confounder partway through the final matrix.
const LAMPORTS_PER_ACCOUNT = 1_000_000_000_000;
const TRANSFERS_PER_TRANSACTION = 10;
const ROLE_GRANTS_PER_TRANSACTION = 4;
type Role = "manufacturer" | "distributor" | "centre";
type StoredKeys = { manufacturers: number[][]; distributors: number[][]; centres: number[][]; feePayers: number[][] };

function count(value: string | undefined, label: string, fallback: number): number {
  if (value === undefined) return fallback;
  const result = Number(value);
  if (!Number.isInteger(result) || result < 1) throw new Error(`${label} must be a positive integer.`);
  return result;
}

function extend(keys: number[][], required: number): void {
  while (keys.length < required) keys.push(Array.from(anchor.web3.Keypair.generate().secretKey));
}

function loadKeys(path: string, actors: number, feePayers: number): StoredKeys {
  const keys: StoredKeys = existsSync(path)
    ? JSON.parse(readFileSync(path, "utf8")) as StoredKeys
    : { manufacturers: [], distributors: [], centres: [], feePayers: [] };
  extend(keys.manufacturers, actors); extend(keys.distributors, actors);
  extend(keys.centres, actors); extend(keys.feePayers, feePayers);
  mkdirSync(resolve(path, ".."), { recursive: true });
  writeFileSync(path, JSON.stringify(keys), { encoding: "utf8", mode: 0o600 });
  return keys;
}

function keypairs(keys: number[][]): anchor.web3.Keypair[] {
  return keys.map((key) => anchor.web3.Keypair.fromSecretKey(Uint8Array.from(key)));
}

function roleData(role: Role): Record<string, object> {
  return role === "manufacturer" ? { manufacturer: {} }
    : role === "distributor" ? { distributor: {} } : { vaccinationCentre: {} };
}

async function fund(
  connection: anchor.web3.Connection, administrator: anchor.web3.Keypair, recipients: anchor.web3.Keypair[],
): Promise<number> {
  const underfunded: anchor.web3.Keypair[] = [];
  for (let start = 0; start < recipients.length; start += 100) {
    const group = recipients.slice(start, start + 100);
    const accounts = await connection.getMultipleAccountsInfo(group.map((key) => key.publicKey), "confirmed");
    accounts.forEach((account, index) => { if ((account?.lamports ?? 0) < LAMPORTS_PER_ACCOUNT) underfunded.push(group[index]); });
  }
  for (let start = 0; start < underfunded.length; start += TRANSFERS_PER_TRANSACTION) {
    const transaction = new anchor.web3.Transaction();
    for (const recipient of underfunded.slice(start, start + TRANSFERS_PER_TRANSACTION)) {
      transaction.add(anchor.web3.SystemProgram.transfer({ fromPubkey: administrator.publicKey, toPubkey: recipient.publicKey, lamports: LAMPORTS_PER_ACCOUNT }));
    }
    await simulateAndConfirm(connection, transaction, [administrator]);
  }
  return underfunded.length;
}

/** Simulate a signed localnet transaction before it is broadcast. */
async function simulateAndConfirm(
  connection: anchor.web3.Connection, transaction: anchor.web3.Transaction, signers: anchor.web3.Keypair[],
): Promise<string> {
  const latest = await connection.getLatestBlockhash("confirmed");
  transaction.feePayer = signers[0].publicKey;
  transaction.recentBlockhash = latest.blockhash;
  transaction.sign(...signers);
  const simulation = await connection.simulateTransaction(transaction, undefined, false);
  if (simulation.value.err !== null) throw new Error(`Localnet simulation failed: ${JSON.stringify(simulation.value.err)}`);
  const signature = await connection.sendRawTransaction(transaction.serialize(), { skipPreflight: false });
  const confirmation = await connection.confirmTransaction({ signature, ...latest }, "confirmed");
  if (confirmation.value.err !== null) throw new Error(`Localnet confirmation failed: ${JSON.stringify(confirmation.value.err)}`);
  return signature;
}

async function prepareProgram(program: anchor.Program, administrator: anchor.web3.PublicKey): Promise<void> {
  const authorityConfig = anchor.web3.PublicKey.findProgramAddressSync([Buffer.from("authority_config")], program.programId)[0];
  const administratorRole = anchor.web3.PublicKey.findProgramAddressSync([Buffer.from("role_assignment"), administrator.toBuffer()], program.programId)[0];
  const openVialPolicy = anchor.web3.PublicKey.findProgramAddressSync([Buffer.from("open_vial_policy")], program.programId)[0];
  const account = program.account as any;
  if (await account.authorityConfig.fetchNullable(authorityConfig) === null) {
    await (program.methods as any).initializeAuthority().accounts({ administrator, authorityConfig }).rpc({ commitment: "confirmed" });
  }
  if (await account.roleAssignment.fetchNullable(administratorRole) === null) {
    await (program.methods as any).grantRole(administrator, { administrator: {} }).accounts({ administrator, authorityConfig, roleAssignment: administratorRole }).rpc({ commitment: "confirmed" });
  }
  if (await account.openVialPolicy.fetchNullable(openVialPolicy) === null) {
    await (program.methods as any).initializeOpenVialPolicy(new anchor.BN(3_600)).accounts({ administrator, authorityConfig, openVialPolicy }).rpc({ commitment: "confirmed" });
  }
}

async function enrol(program: anchor.Program, administrator: anchor.web3.PublicKey, actors: anchor.web3.Keypair[], role: Role): Promise<number> {
  const authorityConfig = anchor.web3.PublicKey.findProgramAddressSync([Buffer.from("authority_config")], program.programId)[0];
  const account = program.account as any;
  const assignments = actors.map((actor) => anchor.web3.PublicKey.findProgramAddressSync([Buffer.from("role_assignment"), actor.publicKey.toBuffer()], program.programId)[0]);
  const existing = await program.provider.connection.getMultipleAccountsInfo(assignments, "confirmed");
  // web3.js returns `null` or `undefined` for a missing account depending on transport/version.
  const pending = actors.filter((_, index) => existing[index] == null);
  for (let start = 0; start < pending.length; start += ROLE_GRANTS_PER_TRANSACTION) {
    const transaction = new anchor.web3.Transaction();
    for (const actor of pending.slice(start, start + ROLE_GRANTS_PER_TRANSACTION)) {
      const roleAssignment = anchor.web3.PublicKey.findProgramAddressSync([Buffer.from("role_assignment"), actor.publicKey.toBuffer()], program.programId)[0];
      const instruction = await (program.methods as any).grantRole(actor.publicKey, roleData(role)).accounts({ administrator, authorityConfig, roleAssignment }).instruction();
      transaction.add(instruction);
    }
    await simulateAndConfirm(program.provider.connection, transaction, [(program.provider.wallet as any).payer]);
  }
  return pending.length;
}

async function main(): Promise<void> {
  const actorCount = count(process.argv[2], "actorCount", 100);
  const feePayerCount = count(process.argv[3], "feePayerCount", 800);
  const provider = anchor.AnchorProvider.env(); anchor.setProvider(provider);
  if (provider.connection.rpcEndpoint !== "http://127.0.0.1:8899") throw new Error(`Localnet only; received ${provider.connection.rpcEndpoint}.`);
  const administrator = (provider.wallet as any).payer as anchor.web3.Keypair;
  if (!administrator) throw new Error("Provider wallet must be a local keypair.");
  const idl = JSON.parse(readFileSync(resolve(__dirname, "../target/idl/vaccine_supply_chain.json"), "utf8")) as anchor.Idl;
  const program = new anchor.Program(idl, provider);
  const path = resolve(__dirname, "../benchmark-keys/localnet-benchmark-keys.json");
  const stored = loadKeys(path, actorCount, feePayerCount);
  const manufacturers = keypairs(stored.manufacturers).slice(0, actorCount);
  const distributors = keypairs(stored.distributors).slice(0, actorCount);
  const centres = keypairs(stored.centres).slice(0, actorCount);
  const feePayers = keypairs(stored.feePayers).slice(0, feePayerCount);
  await prepareProgram(program, administrator.publicKey);
  const fundedAccounts = await fund(provider.connection, administrator, [...manufacturers, ...distributors, ...centres, ...feePayers]);
  const rolesCreated = {
    manufacturer: await enrol(program, administrator.publicKey, manufacturers, "manufacturer"),
    distributor: await enrol(program, administrator.publicKey, distributors, "distributor"),
    vaccinationCentre: await enrol(program, administrator.publicKey, centres, "centre"),
  };
  console.log(JSON.stringify({ cluster: provider.connection.rpcEndpoint, programId: program.programId.toBase58(), actorCount, feePayerCount, fundedAccounts, rolesCreated, localKeyFile: path }, null, 2));
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
