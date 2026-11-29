import * as anchor from "@coral-xyz/anchor";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

function jsonValue(value: unknown): unknown {
  if (typeof value === "bigint") return value.toString();
  if (value instanceof anchor.BN) return value.toString();
  if (value instanceof anchor.web3.PublicKey) return value.toBase58();
  if (Array.isArray(value)) return value.map(jsonValue);
  if (value !== null && typeof value === "object") {
    return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, jsonValue(item)]));
  }
  return value;
}

async function main(): Promise<void> {
  const provider = anchor.AnchorProvider.env();
  const idlPath = resolve(__dirname, "../target/idl/vaccine_supply_chain.json");
  const idl = JSON.parse(readFileSync(idlPath, "utf8")) as anchor.Idl;
  const program = new anchor.Program(idl, provider);
  const authorityPda = anchor.web3.PublicKey.findProgramAddressSync(
    [Buffer.from("authority_config")],
    program.programId
  )[0];

  const account = program.account as any;
  const [authority, roles, batches, inventories, checkpoints, vialOpenings] = await Promise.all([
    account.authorityConfig.fetchNullable(authorityPda),
    account.roleAssignment.all(),
    account.batch.all(),
    account.inventory.all(),
    account.temperatureCheckpoint.all(),
    account.vialOpening.all()
  ]);

  console.log(JSON.stringify(jsonValue({
    cluster: provider.connection.rpcEndpoint,
    programId: program.programId,
    authority: authority === null ? null : { pda: authorityPda, ...authority },
    roles,
    batches,
    inventories,
    temperatureCheckpoints: checkpoints,
    vialOpenings
  }), null, 2));
}

void main();
