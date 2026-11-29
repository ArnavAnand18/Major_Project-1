// SPDX-License-Identifier: Apache-2.0
const assert = require("node:assert/strict");

async function verifyFinalizedRegistrations(connection, registrations) {
  assert.equal(new Set(registrations.map(row => row.signature)).size, registrations.length);
  const statuses = new Array(registrations.length);
  let pending = registrations.map((_, index) => index);
  for (let attempt = 0; pending.length && attempt < 32; attempt++) {
    const remaining = [];
    for (let index = 0; index < pending.length; index += 200) {
      const offsets = pending.slice(index, index + 200);
      const signatures = offsets.map(offset => registrations[offset].signature);
      const { value } = await connection.getSignatureStatuses(signatures, { searchTransactionHistory: true });
      assert.equal(value.length, signatures.length);
      for (const [position, status] of value.entries()) {
        const offset = offsets[position];
        statuses[offset] = status;
        if (status) {
          assert.equal(status.err, null, `Registration ${registrations[offset].batchId} failed`);
          assert.equal(status.slot, registrations[offset].slot);
        }
        if (status?.confirmationStatus !== "finalized") remaining.push(offset);
      }
    }
    pending = remaining;
    if (pending.length && attempt < 31) await new Promise(resolve => setTimeout(resolve, 400));
  }
  const blockProofs = new Map();
  const counts = { signatureStatus: 0, finalizedTransaction: 0, finalizedBlock: 0 };
  for (const [index, row] of registrations.entries()) {
    const status = statuses[index];
    if (status) {
      assert.equal(status.err, null, `Registration ${row.batchId} failed`);
      assert.equal(status.slot, row.slot);
      if (status.confirmationStatus === "finalized") {
        counts.signatureStatus++;
        continue;
      }
    }
    console.error(`Registration ${row.batchId} at slot ${row.slot} returned ${status?.confirmationStatus ?? "no status"}`);
    const transaction = await connection.getTransaction(row.signature, {
      commitment: "finalized", maxSupportedTransactionVersion: 0,
    });
    if (transaction) {
      assert.equal(transaction.slot, row.slot);
      assert.equal(transaction.transaction.signatures[0], row.signature);
      assert.equal(transaction.meta?.err, null);
      counts.finalizedTransaction++;
      continue;
    }
    if (!blockProofs.has(row.slot)) {
      const block = await connection.getBlock(row.slot, {
        commitment: "finalized", maxSupportedTransactionVersion: 0, rewards: false,
      });
      assert.ok(block, `No finalized block for registration ${row.batchId} at slot ${row.slot}`);
      blockProofs.set(row.slot, new Map(block.transactions.map(item => [item.transaction.signatures[0], item.meta])));
    }
    assert.equal(blockProofs.get(row.slot).get(row.signature)?.err, null,
      `No successful finalized block receipt for registration ${row.batchId}`);
    counts.finalizedBlock++;
  }
  return counts;
}

module.exports = { verifyFinalizedRegistrations };
