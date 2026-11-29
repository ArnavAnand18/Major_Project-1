/**
 * Wallet-backed localnet submission for an already reviewed and simulated plan.
 * The browser wallet remains the only holder of signing material.
 */
import {
  appendTransactionMessageInstruction,
  createTransactionMessage,
  getBase64EncodedWireTransaction,
  pipe,
  setTransactionMessageLifetimeUsingBlockhash
} from "@solana/kit";
import {
  addSignersToInstruction,
  setTransactionMessageFeePayerSigner,
  signTransactionMessageWithSigners,
  type KeyPairSigner
} from "@solana/signers";

import type { ChainActionPlan } from "./api";
import { buildAnchorInstruction } from "./anchorInstructions";
import { solanaClient } from "./solanaClient";

export type SubmissionResult = {
  signature: string;
  status: "confirmed" | "confirmation_pending" | "failed";
};

/**
 * The browser-local development signer signs only after the reviewed plan has
 * simulated successfully. The signed wire transaction is sent to localnet.
 */
export async function submitReviewedActionPlan(plan: ChainActionPlan, signer: KeyPairSigner): Promise<SubmissionResult> {
  if (signer.address !== plan.expected_signer_wallet) {
    throw new Error("The local development signer does not match the authorised signer in this action plan.");
  }

  const { value: latestBlockhash } = await solanaClient.rpc.getLatestBlockhash({ commitment: "confirmed" }).send();
  const message = pipe(
    createTransactionMessage({ version: 0 }),
    (transaction) => setTransactionMessageFeePayerSigner(signer, transaction),
    (transaction) => setTransactionMessageLifetimeUsingBlockhash(latestBlockhash, transaction),
    (transaction) => appendTransactionMessageInstruction(
      addSignersToInstruction([signer], buildAnchorInstruction(plan)),
      transaction
    )
  );
  const signedTransaction = await signTransactionMessageWithSigners(message);
  const transactionBase64 = getBase64EncodedWireTransaction(signedTransaction);

  const signature = await solanaClient.rpc
    .sendTransaction(transactionBase64, {
      encoding: "base64",
      preflightCommitment: "confirmed"
    })
    .send();

  // A successful send only acknowledges receipt. Keep the signature even if
  // the follow-up RPC is unavailable so staff can verify before retrying.
  for (let attempt = 0; attempt < 20; attempt++) {
    try {
      const { value: [status] } = await solanaClient.rpc.getSignatureStatuses([signature]).send();
      if (status?.err) return { signature, status: "failed" };
      if (status?.confirmationStatus === "confirmed" || status?.confirmationStatus === "finalized") {
        return { signature, status: "confirmed" };
      }
    } catch {
      // Allow transient RPC errors within the confirmation window.
    }
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  return { signature, status: "confirmation_pending" };
}
