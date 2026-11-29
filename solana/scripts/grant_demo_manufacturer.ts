import * as anchor from "@coral-xyz/anchor";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const walletAddress = process.argv[2];

if (!walletAddress) {
  throw new Error(
    "Usage: npm run grant:manufacturer -- <local-demo-public-address>"
  );
}

async function main(): Promise<void> {
  const provider = anchor.AnchorProvider.env();
  anchor.setProvider(provider);

  const idlPath = resolve(__dirname, "../target/idl/vaccine_supply_chain.json");
  const idl = JSON.parse(readFileSync(idlPath, "utf8")) as anchor.Idl;
  const program = new anchor.Program(idl, provider);
  const actor = new anchor.web3.PublicKey(walletAddress);

  const authorityConfig = anchor.web3.PublicKey.findProgramAddressSync(
    [Buffer.from("authority_config")],
    program.programId
  )[0];
  const roleAssignment = anchor.web3.PublicKey.findProgramAddressSync(
    [Buffer.from("role_assignment"), actor.toBuffer()],
    program.programId
  )[0];

  const authority: any = await (program.account as any).authorityConfig.fetch(authorityConfig);
  if (!authority.administrator.equals(provider.wallet.publicKey)) {
    throw new Error(
      `The configured local authority is ${authority.administrator.toBase58()}, not ${provider.wallet.publicKey.toBase58()}. ` +
        "Use the wallet that initialized this local validator."
    );
  }

  let existingRole: any | undefined;
  try {
    existingRole = await (program.account as any).roleAssignment.fetch(roleAssignment);
  } catch {
    // The role PDA does not exist yet, so it can be created below.
  }

  if (existingRole) {
    if (Object.hasOwn(existingRole.role, "manufacturer")) {
      console.log(`No change needed: ${actor.toBase58()} already has the Manufacturer role on localnet.`);
      return;
    }
    throw new Error(
      `This wallet already has a different on-chain role: ${JSON.stringify(existingRole.role)}. ` +
        "Use a fresh local development signer for the manufacturer demo."
    );
  }

  const signature = await (program.methods as any)
    .grantRole(actor, { manufacturer: {} })
    .accounts({
      administrator: provider.wallet.publicKey,
      authorityConfig,
      roleAssignment,
      systemProgram: anchor.web3.SystemProgram.programId
    })
    .rpc();

  console.log(JSON.stringify({
    cluster: provider.connection.rpcEndpoint,
    role: "Manufacturer",
    wallet: actor.toBase58(),
    roleAssignment: roleAssignment.toBase58(),
    signature
  }, null, 2));
}

void main();
