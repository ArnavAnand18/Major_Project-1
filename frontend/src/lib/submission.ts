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
  status: "confirmed";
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

  return {
    signature,
    status: "confirmed"
  };
}
