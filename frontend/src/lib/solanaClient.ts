import { createClient } from "@solana/kit";
import { solanaRpc } from "@solana/kit-plugin-rpc";
import { walletSigner } from "@solana/kit-plugin-wallet";

const rpcUrl = import.meta.env.VITE_SOLANA_RPC_URL ?? "http://127.0.0.1:8899";

/**
 * Browser-only localnet client. Signing is handled separately by the
 * development-only local signer; this client is not connected to Phantom.
 */
export const solanaClient = createClient()
  // The RPC plugin needs a payer capability. This dormant wallet capability
  // supplies that type/runtime contract, but the UI never asks Phantom to
  // connect or sign; localDevelopmentSigner.ts owns localnet signing.
  .use(walletSigner({
    chain: "solana:devnet",
    storage: typeof window === "undefined" ? null : window.sessionStorage
  }))
  .use(
    solanaRpc({
      rpcUrl,
      transactionConfig: { version: 0 }
    })
  );
