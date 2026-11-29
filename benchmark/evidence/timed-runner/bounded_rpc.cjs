// SPDX-License-Identifier: Apache-2.0
async function submitWithinLimit(requests, concurrency, submit) {
  const outcomes = new Array(requests.length);
  let next = 0;
  async function worker() {
    while (next < requests.length) {
      const index = next++;
      try {
        outcomes[index] = { status: "fulfilled", value: await submit(requests[index]) };
      } catch (reason) {
        outcomes[index] = { status: "rejected", reason };
      }
    }
  }

  await Promise.all(Array.from({ length: Math.min(concurrency, requests.length) }, worker));
  return outcomes;
}

module.exports = { submitWithinLimit };
