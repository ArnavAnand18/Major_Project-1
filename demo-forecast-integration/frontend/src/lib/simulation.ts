import {
  appendTransactionMessageInstruction,
  address,
  createTransactionMessage,
  estimateResourceLimitsFactory,
  pipe,
  setTransactionMessageFeePayer
} from "@solana/kit";
import { unwrapSimulationError } from "@solana/errors";

import type { ChainActionPlan } from "./api";
import { buildAnchorInstruction } from "./anchorInstructions";
import { solanaClient } from "./solanaClient";

export type SimulationResult =
  | { ok: true; computeUnitLimit: number; loadedAccountsDataSizeLimit?: number }
  | { ok: false; message: string };

function explainSimulationFailure(cause: unknown): string {
  if (!(cause instanceof Error)) return "Localnet simulation failed.";

  const unwrapped = unwrapSimulationError(cause);
  const error = unwrapped instanceof Error ? unwrapped : cause;
  const context = (error as Error & { context?: { logs?: readonly string[] } }).context;
  const logs = context?.logs;
  const usefulLog = logs
    ?.filter((line) => /AnchorError|Error Code|Error Message|failed:|insufficient funds/i.test(line))
    .at(-1);

  return usefulLog ? `${error.message} — ${usefulLog}` : error.message;
}

/**
 * Simulate the unsigned localnet message with sigVerify=false, as Kit's
 * resource-limit estimator does. It cannot broadcast or modify chain state.
 */
export async function simulateActionPlan(plan: ChainActionPlan): Promise<SimulationResult> {
  try {
    const message = pipe(
      createTransactionMessage({ version: 0 }),
      (transaction) => setTransactionMessageFeePayer(address(plan.expected_signer_wallet), transaction),
      (transaction) => appendTransactionMessageInstruction(buildAnchorInstruction(plan), transaction)
    );
    const estimate = await estimateResourceLimitsFactory({ rpc: solanaClient.rpc })(message);
    return {
      ok: true,
      computeUnitLimit: estimate.computeUnitLimit,
      loadedAccountsDataSizeLimit: estimate.loadedAccountsDataSizeLimit
    };
  } catch (cause) {
    return { ok: false, message: explainSimulationFailure(cause) };
  }
}
