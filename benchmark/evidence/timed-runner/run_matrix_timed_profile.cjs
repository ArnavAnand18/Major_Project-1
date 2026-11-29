// SPDX-License-Identifier: Apache-2.0
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const project = path.resolve("../..");
const anchor = require(path.join(project, "solana/node_modules/@coral-xyz/anchor"));
const base58Export = require(path.join(project, "solana/node_modules/bs58"));
const base58 = base58Export.default ?? base58Export;
const { submitWithinLimit } = require("./bounded_rpc.cjs");
const { verifyFinalizedRegistrations } = require("./verify_finalized_registrations.cjs");
const { Connection, Keypair, PublicKey, TransactionInstruction, TransactionMessage, VersionedTransaction } = anchor.web3;
const hash = bytes => createHash("sha256").update(bytes).digest("hex");
const read = filename => JSON.parse(fs.readFileSync(filename, "utf8"));
const write = (filename, value) => fs.writeFileSync(filename, JSON.stringify(value, null, 2) + "\n", { flag: "wx", mode: 0o600 });
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));

function loadSigner(spec, expected) {
  assert.match(spec.name, /^(fee-payer-[0-9]{4}|(distributor|centre)-[0-9]{3})$/);
  assert.equal(fs.realpathSync(spec.directory), spec.directory);
  const fd = fs.openSync(path.join(spec.directory, spec.name + ".json"), fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW);
  try {
    const stat = fs.fstatSync(fd);
    assert.ok(stat.isFile() && (stat.mode & 0o077) === 0);
    const key = Keypair.fromSecretKey(Uint8Array.from(JSON.parse(fs.readFileSync(fd, "utf8"))));
    assert.equal(key.publicKey.toBase58(), expected);
    return key;
  } finally {
    fs.closeSync(fd);
  }
}

async function statuses(connection, signatures) {
  // JSON-RPC accepts at most 256 signatures per status request.
  const requested = [];
  for (let index = 0; index < signatures.length; index += 200) {
    requested.push(connection.getSignatureStatuses(signatures.slice(index, index + 200),
      { searchTransactionHistory: true }));
  }
  const pages = await Promise.all(requested);
  const values = pages.flatMap(page => page.value);
  assert.equal(values.length, signatures.length);
  return values;
}

async function localRpc(endpoint, request) {
  const response = await fetch(endpoint, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request), signal: AbortSignal.timeout(15_000),
  });
  if (!response.ok) throw new Error("Submission RPC HTTP " + response.status);
  return response.json();
}

async function main() {
  const [action, mode, runArg, workerArg, sizeArg, conflictArg, reviewDigest, firstMode] = process.argv.slice(2);
  assert.equal(action, "run-reviewed-matrix-profile");
  const workers = Number(workerArg);
  const size = Number(sizeArg);
  const conflict = Number(conflictArg);
  assert.ok([2, 4, 8, 16, 32].includes(workers));
  assert.ok([100, 400].includes(size) && conflict === 10);
  const port = { stock: 10899, custom: 10999 }[mode];
  assert.ok(port && ["stock", "custom"].includes(firstMode));
  const results = fs.realpathSync("results");
  const root = fs.realpathSync(runArg);
  const profileDirectory = path.dirname(root);
  const profileName = `profile-${size}-${conflict}`;
  const sweepRoot = path.dirname(profileDirectory);
  assert.equal(path.dirname(sweepRoot), results);
  assert.match(path.basename(sweepRoot), /^penta-matrix-workload-run-/);
  assert.equal(path.basename(profileDirectory), profileName);
  assert.equal(path.basename(root), `workers-${workers}`);
  const reviewRoot = fs.realpathSync(__dirname);
  assert.equal(path.dirname(reviewRoot), results);
  assert.match(path.basename(reviewRoot), /^penta-matrix-workload-review-/);
  const reportBytes = fs.readFileSync(path.join(reviewRoot, "workload-preflight.json"));
  assert.equal(hash(reportBytes), reviewDigest);
  const portfolio = JSON.parse(reportBytes);
  assert.equal(portfolio.profilesVerified, 2);
  assert.equal(portfolio.schedulerPairsReady, 10);
  assert.equal(portfolio.plannedSubmissions, 5000);
  assert.ok(!portfolio.transactionsSubmitted && !portfolio.signaturesCreated);
  const selected = portfolio.profiles.find(row => row.transactions === size && row.conflictPercent === conflict);
  assert.ok(selected);
  assert.equal(selected.report, profileName + "/workload-preflight.json");
  const reviewBytes = fs.readFileSync(path.join(reviewRoot, selected.report));
  assert.equal(hash(reviewBytes), selected.reportSha256);
  const wrapper = JSON.parse(reviewBytes);
  const review = wrapper.preflight;
  assert.equal(review.reports.length, size);
  assert.equal(review.totalFeesLamportsPerRun, selected.totalFeesLamportsPerRun);
  assert.equal(review.totalDebitLamportsPerRun, selected.totalDebitLamportsPerRun);

  const setupPortfolioBytes = fs.readFileSync(path.join(results, portfolio.handoffRun, "setup-verified.json"));
  assert.equal(hash(setupPortfolioBytes), portfolio.verifiedSetupSha256);
  const setupPortfolio = JSON.parse(setupPortfolioBytes);
  assert.equal(portfolio.verifiedSetupReport, "setup-verified.json");
  assert.equal(setupPortfolio.profilesFinalized, 2);
  const origin = setupPortfolio.profiles.find(row => row.transactions === size && row.conflictPercent === conflict);
  assert.ok(origin);
  assert.equal(origin.report, profileName + "/setup-finalized.json");
  assert.match(origin.sourceRun, /^penta-matrix-handoff-run-[A-Za-z0-9_-]+$/);
  const setupBytes = fs.readFileSync(path.join(results, origin.sourceRun, origin.report));
  assert.equal(hash(setupBytes), origin.reportSha256);
  assert.equal(hash(setupBytes), wrapper.sourceSetupSha256);
  const setup = JSON.parse(setupBytes);

  const matrixPool = path.join(results, "penta-matrix-wallet-review-j87j8vm6");
  const manifest = fs.readFileSync(path.join(matrixPool, "compiled-profiles.json"));
  assert.equal(hash(manifest), "8824e0b50143d4abb4e208087fb443a33c32e14b9d223352848e2c89b5e22586");
  const compiled = JSON.parse(manifest).profiles.find(row => row.transactions === size && row.conflictPercent === conflict);
  assert.ok(compiled);
  const blueprint = fs.readFileSync(path.join(matrixPool, compiled.workload));
  const planBytes = fs.readFileSync(path.join(matrixPool, compiled.setup));
  assert.equal(hash(blueprint), compiled.workloadSha256);
  assert.equal(hash(blueprint), review.workloadSha256);
  assert.equal(hash(planBytes), compiled.setupSha256);
  assert.equal(hash(planBytes), setup.setupSha256);
  const workload = JSON.parse(blueprint);
  const plan = JSON.parse(planBytes);
  assert.equal(workload.results.length, size);
  assert.equal(workload.conflictPairs, compiled.conflictPairs);
  assert.equal(workload.hotTransactions, compiled.hotTransactions);
  assert.equal(setup.finalizedSetupTransactions, compiled.batches);
  assert.equal(setup.transactions.length, compiled.batches);
  const bootstrap = read(path.join(results, "native-benchmark-200/benchmark-bootstrap-finalized.json"));

  const endpoint = `http://127.0.0.1:${port}`;
  const connection = new Connection(endpoint, "confirmed");
  const genesisHash = await connection.getGenesisHash();
  assert.equal(genesisHash, setup.genesisHash);
  assert.equal(genesisHash, review.genesisHash);
  const setupProofs = await verifyFinalizedRegistrations(connection, setup.transactions);
  const { commonBlockhash } = review;
  assert.ok((await connection.isBlockhashValid(commonBlockhash, "confirmed")).value);
  const program = new anchor.Program(read(path.join(project, "solana/target/idl/vaccine_supply_chain.json")), { connection });
  assert.equal(program.programId.toBase58(), review.program);

  const original = path.join(results, "native-benchmark-200");
  const funding = path.join(results, "penta-400-90-funding-review-nh9701rv");
  const oldWallets = read(path.join(original, "90-public-wallets.json"));
  const funded = read(path.join(funding, "public-wallets-400-90.json"));
  const wallets = read(path.join(matrixPool, "public-wallets-matrix.json"));
  const firstRoles = read(path.join(original, "bootstrap-public-roles.json"));
  assert.equal(wallets["distributor:001"], firstRoles.distributor);
  assert.equal(wallets["centre:001"], firstRoles.centre);
  const knownSigners = new Map();
  for (const [label, address] of Object.entries(wallets)) {
    if (/^(fee-payer:[0-9]{4}|(distributor|centre):[0-9]{3})$/.test(label)) {
      const primary = address === firstRoles.distributor || address === firstRoles.centre;
      if (oldWallets[label]) assert.equal(oldWallets[label], address);
      if (funded[label]) assert.equal(funded[label], address);
      const directory = primary ? path.join(original, "keys") : oldWallets[label] ?
        path.join(original, "90-keys") : funded[label] ? path.join(funding, "keys") : path.join(matrixPool, "keys");
      knownSigners.set(address, { name: label.replace(":", "-"), directory });
    }
  }
  const keys = new Map();
  const wirePath = path.join(profileDirectory, "shared-signed-workload.json");
  let wireSet = fs.existsSync(wirePath) ? read(wirePath) : null;
  if (!wireSet) assert.ok(mode === firstMode && workers === 2, "Prepare the common signed bytes in the first run.");
  if (wireSet) {
    assert.equal(wireSet.genesisHash, genesisHash);
    assert.equal(wireSet.blockhash, commonBlockhash);
    assert.equal(wireSet.workloadSha256, review.workloadSha256);
    assert.equal(wireSet.transactions.length, size);
  }

  const getMessage = row => new TransactionMessage({
    payerKey: new PublicKey(row.signers[0]), recentBlockhash: commonBlockhash,
    instructions: [new TransactionInstruction({
      programId: new PublicKey(row.instruction.program),
      keys: row.instruction.accounts.map(meta => ({
        pubkey: new PublicKey(meta.address), isWritable: meta.writable, isSigner: meta.signer,
      })),
      data: Buffer.from(row.instruction.data, "base64"),
    })],
  }).compileToV0Message();

  async function prepare(row, index) {
    const expected = review.reports[index];
    assert.equal(row.id, expected.id);
    assert.equal(row.signers[0], expected.feePayer);
    assert.deepEqual(row.signers, expected.signers);
    assert.ok(row.signers.every(key => knownSigners.has(key)));
    assert.equal(expected.simulationError, null);
    const message = getMessage(row);
    assert.equal(hash(message.serialize()), expected.messageSha256);
    let witness = wireSet?.transactions[index];
    let signed;
    if (witness) {
      assert.equal(witness.id, row.id);
      const bytes = Buffer.from(witness.wireBase64, "base64");
      assert.equal(hash(bytes), witness.wireSha256);
      signed = VersionedTransaction.deserialize(bytes);
      assert.deepEqual(signed.message.serialize(), message.serialize());
      assert.equal(base58.encode(signed.signatures[0]), witness.signature);
    } else {
      signed = new VersionedTransaction(message);
      assert.deepEqual(message.staticAccountKeys.slice(0, message.header.numRequiredSignatures)
        .map(key => key.toBase58()), row.signers);
      signed.sign(row.signers.map(key => {
        if (!keys.has(key)) keys.set(key, loadSigner(knownSigners.get(key), key));
        return keys.get(key);
      }));
      const bytes = Buffer.from(signed.serialize());
      assert.equal(bytes.length, row.transactionBytes);
      witness = { id: row.id, signature: base58.encode(signed.signatures[0]), wireSha256: hash(bytes),
        wireBase64: bytes.toString("base64") };
    }
    const status = (await connection.simulateTransaction(signed, { commitment: "confirmed", sigVerify: true })).value;
    if (status.err) throw new Error(row.id + " signature-verified simulation: " + JSON.stringify(status.err));
    return witness;
  }
  const transactions = [];
  for (let i = 0; i < workload.results.length; i += 8) {
    transactions.push(...await Promise.all(workload.results.slice(i, i + 8).map((row, j) => prepare(row, i + j))));
  }
  if (!wireSet) {
    wireSet = { genesisHash, blockhash: commonBlockhash, workloadSha256: review.workloadSha256, transactions };
    write(wirePath, wireSet);
  }
  const wireSetSha256 = hash(fs.readFileSync(wirePath));
  const signatures = transactions.map(item => item.signature);
  assert.equal(new Set(signatures).size, size);
  assert.ok((await statuses(connection, signatures)).every(state => state === null));
  assert.ok((await connection.isBlockhashValid(commonBlockhash, "confirmed")).value);

  async function programAccount(address, optional = false) {
    const raw = await connection.getAccountInfo(new PublicKey(address), "finalized");
    if (raw === null && optional) return null;
    assert.equal(raw?.owner.toBase58(), program.programId.toBase58());
    return raw;
  }
  const inventoryPdas = new Map();
  for (const row of workload.results.filter(row => row.operation === "transfer_quantity")) {
    const pda = row.instruction.accounts[7].address;
    assert.equal(inventoryPdas.get(row.batchId) ?? pda, pda);
    inventoryPdas.set(row.batchId, pda);
  }
  const batchNames = Object.keys(plan.expectedStartingState);
  const startState = {};
  for (const batchId of batchNames) {
    const planState = plan.expectedStartingState[batchId];
    const centre = planState.centreInventory ?? inventoryPdas.get(batchId);
    const [batchRaw, distributorRaw, centreRaw] = await Promise.all([
      programAccount(planState.batch), programAccount(planState.distributorInventory),
      centre ? programAccount(centre, true) : Promise.resolve(null),
    ]);
    const batch = program.coder.accounts.decode("batch", batchRaw.data);
    const distributor = program.coder.accounts.decode("inventory", distributorRaw.data);
    const centreInventory = centreRaw ? program.coder.accounts.decode("inventory", centreRaw.data) : null;
    assert.equal(batch.currentCustodian.toBase58(), planState.custodian);
    assert.equal(distributor.availableQuantity.toNumber(), planState.distributorAvailableDoses);
    assert.equal(centreInventory?.availableQuantity.toNumber() ?? 0, planState.centreAvailableDoses);
    startState[batchId] = {
      activityVersion: batch.activityVersion.toNumber(), checkpointCount: batch.temperatureCheckpointCount,
      transferCount: batch.quantityTransferCount, vialOpeningCount: batch.vialOpeningCount,
      dosesConsumed: batch.dosesConsumedTotal.toNumber(),
      batchSha256: hash(batchRaw.data), distributorSha256: hash(distributorRaw.data),
      centreSha256: centreRaw ? hash(centreRaw.data) : null,
      centreReceived: centreInventory?.totalReceivedQuantity.toNumber() ?? 0,
    };
  }
  const clock = (await connection.getAccountInfo(new PublicKey("SysvarC1ock11111111111111111111111111111111"))).data;
  assert.ok(Number(clock.readBigInt64LE(32)) < review.earliestVialExpiry);
  assert.ok((await connection.isBlockhashValid(commonBlockhash, "confirmed")).value);
  const startSlot = await connection.getSlot("processed");
  const requestGroups = [];
  for (let index = 0; index < transactions.length; index += 16) {
    requestGroups.push(transactions.slice(index, index + 16).map((row, position) => ({
      id: index + position + 1, jsonrpc: "2.0", method: "sendTransaction",
      params: [row.wireBase64, { encoding: "base64", skipPreflight: false, preflightCommitment: "confirmed", maxRetries: 10 }],
    })));
  }
  write(path.join(root, mode + "-submission-intent.json"), {
    startSlot, endpoint, wireSetSha256, signatures, transactions: signatures.length,
  });

  const started = performance.now();
  const maxConcurrentRpcBatches = 4;
  const responses = submitWithinLimit(requestGroups, maxConcurrentRpcBatches, request => localRpc(endpoint, request));
  let elapsedMs = null;
  let observed = [];
  while (performance.now() - started < 52000) {
    observed = await statuses(connection, signatures);
    if (observed.some(item => item?.err)) break;
    if (observed.every(item => ["confirmed", "finalized"].includes(item?.confirmationStatus))) {
      elapsedMs = performance.now() - started;
      break;
    }
    await pause(50);
  }
  const outcomes = await responses;
  const acknowledgments = outcomes.flatMap(outcome => outcome.status === "fulfilled" && Array.isArray(outcome.value) ? outcome.value : []);
  const accepted = acknowledgments.filter(entry => entry.result === signatures[entry.id - 1]).length;
  write(path.join(root, mode + "-submission-outcome.json"), {
    accepted, expected: signatures.length,
    rpcErrors: acknowledgments.filter(entry => entry.error),
    failedRequests: outcomes.filter(result => result.status === "rejected").map(result => String(result.reason)),
    observed: transactions.map(({ id, signature }, index) => ({ id, signature, status: observed[index] ?? null })),
    elapsedMs,
  });
  assert.ok(elapsedMs !== null, `${mode} did not confirm all ${size} transactions: accepted ${accepted}`);
  console.error(`${mode}: all ${size} confirmed in ${elapsedMs.toFixed(2)} ms`);

  let finalized;
  for (let attempt = 0; attempt < 120; attempt += 1) {
    const current = await statuses(connection, signatures);
    assert.ok(current.every(item => !item?.err));
    if (current.every(item => item?.confirmationStatus === "finalized")) {
      finalized = current;
      break;
    }
    await pause(300);
  }
  assert.ok(finalized, mode + " finality deadline reached");

  const observedTransactions = [];
  for (let index = 0; index < signatures.length; index += 8) {
    observedTransactions.push(...await Promise.all(signatures.slice(index, index + 8).map(async (signature, offset) => {
      const row = review.reports[index + offset];
      const result = await connection.getTransaction(signature, { commitment: "finalized", maxSupportedTransactionVersion: 0 });
      const meta = result?.meta;
      assert.equal(result?.slot, finalized[index + offset].slot);
      assert.equal(meta?.err, null);
      assert.equal(meta.fee, row.feeLamports);
      assert.equal(meta.preBalances[0] - meta.postBalances[0], row.debitLamports);
      return { id: row.id, signature, slot: result.slot, feeLamports: meta.fee, debitLamports: row.debitLamports };
    })));
  }
  const finalBatches = {};
  const artifacts = [];
  for (const [batchId, planned] of Object.entries(plan.expectedStartingState)) {
    const centreAddress = planned.centreInventory ?? inventoryPdas.get(batchId);
    const expected = workload.finalInventory[batchId];
    const initial = startState[batchId];
    const [batchRaw, distributorRaw, centreRaw] = await Promise.all([
      programAccount(planned.batch), programAccount(planned.distributorInventory),
      centreAddress ? programAccount(centreAddress) : Promise.resolve(null),
    ]);
    const batch = program.coder.accounts.decode("batch", batchRaw.data);
    const distributor = program.coder.accounts.decode("inventory", distributorRaw.data);
    const centre = centreRaw ? program.coder.accounts.decode("inventory", centreRaw.data) : null;
    const operations = workload.results.filter(row => row.batchId === batchId);
    const transfers = operations.filter(row => row.operation === "transfer_quantity").length;
    const consumptions = operations.filter(row => row.operation === "consume_doses").length;
    assert.equal(batch.activityVersion.toNumber(), initial.activityVersion + operations.length);
    assert.equal(batch.temperatureCheckpointCount, initial.checkpointCount + expected.checkpointCount);
    assert.equal(batch.quantityTransferCount, initial.transferCount + transfers);
    assert.equal(batch.vialOpeningCount, initial.vialOpeningCount + expected.measuredVialOpenings);
    assert.equal(batch.dosesConsumedTotal.toNumber(), initial.dosesConsumed + consumptions);
    assert.equal(distributor.availableQuantity.toNumber(), expected.distributorDoses);
    assert.equal(centre?.availableQuantity.toNumber() ?? 0, expected.centreDoses);
    assert.equal(centre?.totalReceivedQuantity.toNumber() ?? 0, initial.centreReceived + transfers * 10);
    finalBatches[batchId] = { distributorDoses: expected.distributorDoses, centreDoses: expected.centreDoses,
      activityVersion: batch.activityVersion.toNumber(), temperatureCheckpointCount: batch.temperatureCheckpointCount,
      quantityTransferCount: batch.quantityTransferCount, dosesConsumed: batch.dosesConsumedTotal.toNumber(),
      vialOpeningCount: batch.vialOpeningCount, batchDataSha256: hash(batchRaw.data),
      distributorDataSha256: hash(distributorRaw.data), centreDataSha256: centreRaw ? hash(centreRaw.data) : null };
  }

  for (const row of workload.results.filter(row => row.createdAccount)) {
    const raw = await programAccount(row.createdAccount);
    const planned = plan.expectedStartingState[row.batchId];
    if (row.operation === "record_temperature_checkpoint") {
      const entry = program.coder.accounts.decode("temperatureCheckpoint", raw.data);
      assert.equal(entry.batch.toBase58(), planned.batch);
      assert.equal(entry.recordedBy.toBase58(), row.signers[1]);
      assert.equal(entry.capturedAt.toNumber(), workload.capturedAt);
      assert.equal(entry.publicFacilityCode, "PILOT-" + row.id.slice(-4));
      assert.equal(entry.temperatureTenths, 55);
      assert.ok("distributorDispatch" in entry.stage && "inRange" in entry.status);
      artifacts.push({ id: row.id, address: row.createdAccount, kind: "checkpoint", dataSha256: hash(raw.data) });
    } else {
      const entry = program.coder.accounts.decode("vialOpening", raw.data);
      assert.equal(entry.batch.toBase58(), planned.batch);
      assert.equal(entry.centre.toBase58(), row.signers[1]);
      assert.equal(entry.opener.toBase58(), row.signers[1]);
      assert.ok("opened" in entry.status);
      const usableSeconds = entry.usableUntil.sub(entry.openedAt).toNumber();
      assert.equal(usableSeconds, bootstrap.syntheticValiditySeconds);
      // The validator supplies openedAt. Compare the full record after
      // normalizing only that clock timestamp and its derived expiry.
      const normalized = { ...entry, openedAt: new anchor.BN(0), usableUntil: new anchor.BN(usableSeconds) };
      const data = await program.coder.accounts.encode("vialOpening", normalized);
      artifacts.push({ id: row.id, address: row.createdAccount, kind: "vial", dataSha256: hash(data) });
    }
  }
  assert.equal(artifacts.length, workload.results.filter(row => row.createdAccount).length);
  const firstTransactionSlot = Math.min(...observedTransactions.map(item => item.slot));
  const lastTransactionSlot = Math.max(...observedTransactions.map(item => item.slot));
  const result = {
    mode, workers, endpoint, genesisHash, workloadSha256: review.workloadSha256, wireSetSha256,
    confirmed: observedTransactions.length, finalized: observedTransactions.length,
    elapsedMs, tps: 1000 * observedTransactions.length / elapsedMs, startSlot,
    firstTransactionSlot, lastTransactionSlot, totalDebitLamports: review.totalDebitLamportsPerRun,
    setupProofs, submitBatchSize: 16, maxConcurrentRpcBatches, confirmationPollMilliseconds: 50,
    startState, finalBatches, artifacts, transactions: observedTransactions,
  };
  write(path.join(root, mode + ".json"), result);
  console.log(JSON.stringify({ mode, confirmed: result.confirmed, elapsedMs, firstTransactionSlot, lastTransactionSlot }));
}

main().catch(error => { console.error(error.stack); process.exitCode = 1; });
