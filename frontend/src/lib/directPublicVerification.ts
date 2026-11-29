import { decodeOpenVialPolicySeconds, decodePublicBatch, decodePublicCheckpoint, decodePublicInventory, decodePublicVialOpening, type PublicBatch, type PublicCheckpoint, type PublicInventory, type PublicVialOpening } from "./publicChainDecoder";
import { address, getAddressEncoder, getProgramDerivedAddress } from "@solana/kit";

const rpcUrl = import.meta.env.VITE_SOLANA_RPC_URL ?? "http://127.0.0.1:8899";
const programId = import.meta.env.VITE_SOLANA_PROGRAM_ID ?? "489pznKdyZt6Z4C2tHy8GNrPmzYipAUnPSzTtGgV5NAv";

type RpcAccount = { pubkey: string; account: { owner: string; data: [string, "base64"] } };

export type DirectPublicBatch = PublicBatch & { pda: string };
export type DirectPublicTrace = DirectPublicBatch & { inventories: PublicInventory[]; checkpoints: PublicCheckpoint[]; openings: PublicVialOpening[]; policySeconds: bigint | null };
export type DirectCentreTrace = DirectPublicBatch & { centreWallet: string; inventory: PublicInventory | null; openings: PublicVialOpening[] };

async function programAccounts(filters: unknown[] = []): Promise<RpcAccount[]> {
  const response = await fetch(rpcUrl, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "getProgramAccounts", params: [programId, { encoding: "base64", filters }] }) });
  if (!response.ok) throw new Error("Solana RPC is unavailable.");
  const body = await response.json() as { error?: { message?: string }; result?: RpcAccount[] };
  if (body.error) throw new Error(body.error.message ?? "Solana RPC rejected the request.");
  return body.result ?? [];
}

function bytes(item: RpcAccount): Uint8Array { return Uint8Array.from(atob(item.account.data[0]), (character) => character.charCodeAt(0)); }

async function programAccount(accountAddress: string): Promise<RpcAccount["account"] | null> {
  const response = await fetch(rpcUrl, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ jsonrpc: "2.0", id: 3, method: "getAccountInfo", params: [accountAddress, { encoding: "base64" }] }) });
  if (!response.ok) throw new Error("Solana RPC is unavailable.");
  const body = await response.json() as { error?: { message?: string }; result?: { value: RpcAccount["account"] | null } };
  if (body.error) throw new Error(body.error.message ?? "Solana RPC rejected the request.");
  return body.result?.value ?? null;
}

/** Read program accounts directly from Solana RPC; no application API/database is used. */
export async function verifyBatchDirectly(batchId: string): Promise<DirectPublicBatch> {
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(batchId)));
  const [pda] = await getProgramDerivedAddress({ programAddress: address(programId), seeds: [new TextEncoder().encode("vaccine_batch"), digest] });
  const response = await fetch(rpcUrl, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ jsonrpc: "2.0", id: 2, method: "getAccountInfo", params: [pda, { encoding: "base64" }] }) });
  if (!response.ok) throw new Error("Solana RPC is unavailable.");
  const body = await response.json() as { error?: { message?: string }; result?: { value: RpcAccount["account"] | null } };
  if (body.error) throw new Error(body.error.message ?? "Solana RPC rejected the request.");
  if (!body.result?.value) throw new Error("No on-chain Batch PDA exists for this batch ID.");
  const account = body.result.value;
  const batch = decodePublicBatch(Uint8Array.from(atob(account.data[0]), (character) => character.charCodeAt(0)), account.owner, programId);
  if (batch.batchId !== batchId) throw new Error("Batch PDA contents do not match the scanned batch ID.");
  return { ...batch, pda };
}

export async function verifyPublicTraceDirectly(batchId: string): Promise<DirectPublicTrace> {
  const batch = await verifyBatchDirectly(batchId);
  const filtered = await programAccounts([{ memcmp: { offset: 8, bytes: batch.pda } }]);
  const inventories: PublicInventory[] = []; const checkpoints: PublicCheckpoint[] = []; const openings: PublicVialOpening[] = [];
  for (const item of filtered) {
    try { const inventory = decodePublicInventory(bytes(item), item.account.owner, programId); if (inventory.batchAddress === batch.pda) inventories.push(inventory); continue; } catch { /* next account type */ }
    try { const checkpoint = decodePublicCheckpoint(bytes(item), item.account.owner, programId); if (checkpoint.batchAddress === batch.pda) checkpoints.push(checkpoint); continue; } catch { /* next account type */ }
    try { const opening = decodePublicVialOpening(bytes(item), item.account.owner, programId); if (opening.batchAddress === batch.pda) openings.push(opening); } catch { /* non-public or unknown account */ }
  }
  let policySeconds: bigint | null = null;
  for (const item of await programAccounts()) {
    try { policySeconds = decodeOpenVialPolicySeconds(bytes(item), item.account.owner, programId); break; } catch { /* next account */ }
  }
  return { ...batch, inventories, checkpoints, openings, policySeconds };
}

/** Read a centre's present inventory and immutable vial openings directly from Solana RPC. */
export async function readCentreTraceDirectly(batchId: string, centreWallet: string): Promise<DirectCentreTrace> {
  const batch = await verifyBatchDirectly(batchId);
  const centre = address(centreWallet);
  const addressEncoder = getAddressEncoder();
  const [inventoryPda] = await getProgramDerivedAddress({
    programAddress: address(programId),
    // Program seeds use raw 32-byte public keys, never their 32–44 character
    // base58 display strings. Passing display strings causes the 32-byte PDA
    // seed limit error seen in the centre status panel.
    seeds: [
      new TextEncoder().encode("inventory"),
      addressEncoder.encode(address(batch.pda)),
      addressEncoder.encode(centre)
    ]
  });
  const account = await programAccount(inventoryPda);
  let inventory: PublicInventory | null = null;
  if (account !== null) {
    inventory = decodePublicInventory(Uint8Array.from(atob(account.data[0]), (character) => character.charCodeAt(0)), account.owner, programId);
    if (inventory.batchAddress !== batch.pda || inventory.facilityAddress !== centreWallet) {
      throw new Error("Centre inventory PDA contents do not match the requested batch and wallet.");
    }
  }
  const matchingAccounts = await programAccounts([{ memcmp: { offset: 8, bytes: batch.pda } }]);
  const openings: PublicVialOpening[] = [];
  for (const item of matchingAccounts) {
    try {
      const opening = decodePublicVialOpening(bytes(item), item.account.owner, programId);
      if (opening.batchAddress === batch.pda && opening.centreAddress === centreWallet) openings.push(opening);
    } catch { /* Account is another program-owned type. */ }
  }
  return { ...batch, centreWallet, inventory, openings };
}
