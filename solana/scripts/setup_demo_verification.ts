import * as anchor from "@coral-xyz/anchor";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

async function main(): Promise<void> {
  const [manufacturerArg, ...roles] = process.argv.slice(2);
  if (!manufacturerArg || roles.length !== 6) {
    throw new Error("Provide the manufacturer, five verifiers, and the distributor address in that order.");
  }
  const { PublicKey, LAMPORTS_PER_SOL } = anchor.web3;
  const manufacturer = new PublicKey(manufacturerArg);
  const reviewers = roles.slice(0, 5).map((key) => new PublicKey(key));
  const distributor = new PublicKey(roles[5]);
  const actors = [manufacturer, ...reviewers, distributor];
  if (new Set(actors.map((key) => key.toBase58())).size !== actors.length) {
    throw new Error("Use distinct public addresses for all seven participants.");
  }
  const provider = anchor.AnchorProvider.env();
  if (provider.connection.rpcEndpoint !== "http://127.0.0.1:9909") {
    throw new Error("Setup is restricted to the separate validator on port 9909.");
  }
  const idl = JSON.parse(readFileSync(resolve(__dirname, "../target/idl/vaccine_supply_chain.json"), "utf8")) as anchor.Idl;
  const program = new anchor.Program(idl, provider);
  const accounts = program.account as any;
  const administrator = provider.wallet.publicKey;
  const pda = (label: string, ...seeds: Buffer[]): anchor.web3.PublicKey =>
    PublicKey.findProgramAddressSync([Buffer.from(label), ...seeds], program.programId)[0];
  const authorityConfig = pda("authority_config");
  const council = pda("verifier_council");
  const roleAssignment = pda("role_assignment", manufacturer.toBuffer());
  const distributorRole = pda("role_assignment", distributor.toBuffer());

  const installed = await provider.connection.getAccountInfo(program.programId, "confirmed");
  if (!installed?.executable) throw new Error("Start the isolated validator with the rebuilt program first.");
  if (await provider.connection.getBalance(administrator, "confirmed") < LAMPORTS_PER_SOL / 2) {
    const signature = await provider.connection.requestAirdrop(administrator, LAMPORTS_PER_SOL);
    await provider.connection.confirmTransaction(signature, "confirmed");
  }
  const authority = await accounts.authorityConfig.fetchNullable(authorityConfig);
  if (authority && !authority.administrator.equals(administrator)) {
    throw new Error("Use the isolated validator's administrator wallet.");
  }
  const existingCouncil = await accounts.verifierCouncil.fetchNullable(council);
  if (existingCouncil && existingCouncil.members.some((key: anchor.web3.PublicKey, i: number) => !key.equals(reviewers[i]))) {
    throw new Error("This validator already has a different council. Use the original reviewer session or a separate fresh ledger.");
  }
  const assignment = await accounts.roleAssignment.fetchNullable(roleAssignment);
  if (assignment && !("manufacturer" in assignment.role)) throw new Error("This wallet is already enrolled in another role.");

  const distributorAssignment = await accounts.roleAssignment.fetchNullable(distributorRole);
  if (distributorAssignment && !("distributor" in distributorAssignment.role)) {
    throw new Error("The distributor wallet is already enrolled in another role.");
  }
  if (!authority) await program.methods.initializeAuthority().accounts({ administrator, authorityConfig }).rpc();
  if (!existingCouncil) {
    await program.methods.initializeVerifierCouncil(reviewers).accounts({ administrator, authorityConfig, council }).rpc();
  }
  if (!assignment) {
    await program.methods.grantRole(manufacturer, { manufacturer: {} })
      .accounts({ administrator, authorityConfig, roleAssignment }).rpc();
  }
  if (!distributorAssignment) {
    await program.methods.grantRole(distributor, { distributor: {} })
      .accounts({ administrator, authorityConfig, roleAssignment: distributorRole }).rpc();
  }
  for (const wallet of actors) {
    if (await provider.connection.getBalance(wallet, "confirmed") < 30_000_000) {
      const signature = await provider.connection.requestAirdrop(wallet, 100_000_000);
      await provider.connection.confirmTransaction(signature, "confirmed");
    }
  }
  console.log("Local verifier council ready", council.toBase58());
}

void main().catch((error) => { console.error(error); process.exitCode = 1; });
