import * as anchor from "@coral-xyz/anchor";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const [requestedRole, walletAddress] = process.argv.slice(2);
const roleArguments: Record<string, Record<string, object>> = {
  manufacturer: { manufacturer: {} },
  distributor: { distributor: {} },
  centre: { vaccinationCentre: {} }
};

if (!walletAddress || !roleArguments[requestedRole]) {
  throw new Error("Usage: npm run grant:role -- <manufacturer|distributor|centre> <local-demo-public-address>");
}

async function main(): Promise<void> {
  const provider = anchor.AnchorProvider.env();
  anchor.setProvider(provider);
  const idl = JSON.parse(readFileSync(resolve(__dirname, "../target/idl/vaccine_supply_chain.json"), "utf8")) as anchor.Idl;
  const program = new anchor.Program(idl, provider);
  const actor = new anchor.web3.PublicKey(walletAddress);
  const authorityConfig = anchor.web3.PublicKey.findProgramAddressSync([Buffer.from("authority_config")], program.programId)[0];
  const roleAssignment = anchor.web3.PublicKey.findProgramAddressSync([Buffer.from("role_assignment"), actor.toBuffer()], program.programId)[0];

  const authority: any = await (program.account as any).authorityConfig.fetch(authorityConfig);
  if (!authority.administrator.equals(provider.wallet.publicKey)) {
    throw new Error(`Use the local validator administrator ${authority.administrator.toBase58()} to grant demo roles.`);
  }
  try {
    const existing: any = await (program.account as any).roleAssignment.fetch(roleAssignment);
    const existingRole = Object.keys(existing.role)[0];
    if (existingRole === Object.keys(roleArguments[requestedRole])[0]) {
      console.log(`No change needed: ${actor.toBase58()} already has the ${requestedRole} role on localnet.`);
      return;
    }
    throw new Error(`This wallet already has the ${existingRole} role. A demo address can have only one role.`);
  } catch (reason) {
    if (reason instanceof Error && !/Account does not exist|AccountNotInitialized|fetch/i.test(reason.message)) throw reason;
  }

  const signature = await (program.methods as any)
    .grantRole(actor, roleArguments[requestedRole])
    .accounts({ administrator: provider.wallet.publicKey, authorityConfig, roleAssignment, systemProgram: anchor.web3.SystemProgram.programId })
    .rpc();
  console.log(JSON.stringify({ cluster: provider.connection.rpcEndpoint, role: requestedRole, wallet: actor.toBase58(), roleAssignment: roleAssignment.toBase58(), signature }, null, 2));
}

void main();
