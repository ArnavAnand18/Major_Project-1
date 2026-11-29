# Verification demo

The all-in-one frontend is under `demo-forecast-integration/frontend`. It includes AI forecasting, anomaly review, the saved benchmark dashboard, and Batch verification with distributor receipts. The copied ledger and runtime files are archival. Do not start those ledgers or reuse their recorded PIDs.

## Isolated validator

From the project root, build with `cd solana && NO_DNA=1 anchor build`, then return to the project root. Start a fresh validator with a new ledger directory and the copied compiled program:

```sh
NO_DNA=1 solana-test-validator --ledger /tmp/pentavalent-verification-demo-ledger \
  --bind-address 127.0.0.1 --rpc-port 9909 --faucet-port 9919 \
  --gossip-port 9920 --dynamic-port-range 9930-9990 \
  --bpf-program 489pznKdyZt6Z4C2tHy8GNrPmzYipAUnPSzTtGgV5NAv solana/target/deploy/vaccine_supply_chain.so
```

From the project root, start the integrated frontend:

```sh
VITE_QUANTITY_TRANSFER_SEPARATE_PAYER=true npm --prefix demo-forecast-integration/frontend run dev -- --host 127.0.0.1
```

Open `http://127.0.0.1:5175`, select **Batch verification**, and copy the seven public addresses under **Copy public addresses for council setup**. The first address is the manufacturer. The next five are the simulated verifier organizations. The last is the distributor. Keep the same browser tab for the demo.

With the copied project as your working directory, run the setup command and paste those seven public addresses after `--`. This command funds disposable local demo identities and sends setup transactions to port 9909:

```sh
export ANCHOR_PROVIDER_URL=http://127.0.0.1:9909
export ANCHOR_WALLET="$HOME/.config/solana/id.json"
npm --prefix solana run verify:setup -- MANUFACTURER VERIFIER_1 VERIFIER_2 VERIFIER_3 VERIFIER_4 VERIFIER_5 DISTRIBUTOR
```

## Approve and activate a batch

1. Select **Manufacturer**. Enter the claim and attach an evidence file. Use the sample evidence only for demonstration. The app hashes it locally.
2. Prepare, simulate, and sign the submission. Keep the review account address for auditors. The on-chain state reads **Pending verification** and creates no inventory.
3. Select **Verifier 1**. Independently check the claim details against the evidence and issuer, choose the same evidence file, tick the evidence review checkbox, and prepare, simulate, and sign an approval. Repeat with Verifiers 2 and 3. Verifiers can also sign a rejection with a reason. Three rejections close the claim.
4. Switch to **Manufacturer** after the third approval. Prepare, simulate, and sign **Activate batch**. Search for its batch ID under **Public verification** and verify the inventory. Keep the review account address to inspect votes and evidence hash.
5. For an error, withdraw the unactivated claim and submit the corrected record with a new evidence file or manifest. The old votes remain on-chain.

The five verifier wallets model separate signers. A production deployment would need actual independent key custody, membership governance, and a secure channel for evidence exchange. The file hash alone establishes which document was reviewed. The reviewer attests to having checked the issuer and details.

## Dispatch and receive the first manufacturer shipment

1. Activate a batch. In **Distributor receipt and disputes**, enter its batch ID, the enrolled distributor wallet, the full available dose quantity, and a dispatch report. Prepare, simulate, and sign as Manufacturer. The open shipment sets stock aside.
2. Switch to **Distributor** and read the shipment by batch ID. Check the dispatch report against the original file and the batch. Count the doses and attach the receipt record. Prepare, simulate, and sign the receipt.
3. A matching receipt releases stock and changes custody. A count or report mismatch records a dispute and prevents downstream stock movement and new registrations by that manufacturer while a dispute stays open.
4. For a dispute, use Verifier 1 through Verifier 5. The council independently checks the two reports, issuer, and count. Three release votes credit the verified count, bounded by dispatched stock. Three rejection votes close the case with no credit. Missing or rejected doses stay out of spendable inventory, and the original receipt and votes remain on-chain.
5. Example: dispatch 500, count 480, and verify the evidence for 480. Three release votes credit 480 to the distributor and leave the other 20 unreleased. Once all of that manufacturer's disputes are resolved, that manufacturer can submit and activate batches again.

Use the updated program when opening this demo. A validator with the earlier deployment must be replaced by a fresh isolated ledger or upgraded before it can accept these instructions.

The verifier view reads the chain directly. The Staff workspace and AI views use API port 8003. Before enabling those routes for the sibling instance, create a separate PostgreSQL database for it, apply the copied migrations to that database, and start the copied API with explicit `POSTGRES_DB`, `TEST_POSTGRES_DB`, and `SOLANA_RPC_URL=http://127.0.0.1:9909`. Re-enrol and grant roles to the new browser wallets as needed. Open **Benchmark dashboard** to see all 60 verified Stock Agave Greedy and custom scheduler comparisons. The dashboard loads its saved results directly from the frontend. The consolidated report and links to pair reports are in `benchmark/agave-fork/results/scheduler-benchmark-complete.json`.
