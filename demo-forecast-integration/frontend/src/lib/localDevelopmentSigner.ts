/**
 * Development-only, browser-generated identities for the localnet demo.
 *
 * The three temporary keys remain in sessionStorage for refreshes and role
 * switching, then disappear when the browser session ends. They never access
 * Phantom, a seed phrase, a disk keypair, or a non-local validator.
 */
import { createSignerFromKeyPair, generateKeyPairSigner, type KeyPairSigner } from "@solana/signers";

export const LOCAL_DEMO_ROLES = ["manufacturer", "distributor", "centre"] as const;
export type LocalDemoRole = (typeof LOCAL_DEMO_ROLES)[number];

const STORAGE_KEY = "pentavalent.localnet-demo-identities.v1";
const LEGACY_STORAGE_KEY = "pentavalent.localnet-demo-keypair.v1";
const localRpcUrl = import.meta.env.VITE_SOLANA_RPC_URL ?? "http://127.0.0.1:9909";

type StoredKeyPair = { privateKey: JsonWebKey; publicKey: JsonWebKey };
type StoredIdentityMap = Partial<Record<LocalDemoRole, StoredKeyPair>>;
export type LocalDemoIdentityMap = Record<LocalDemoRole, KeyPairSigner>;

let identitiesPromise: Promise<LocalDemoIdentityMap> | null = null;

function assertLocalnetOnly(): void {
  const url = new URL(localRpcUrl);
  if (!(["127.0.0.1", "localhost"].includes(url.hostname) && url.port === "9909")) {
    throw new Error("Local demo identities are restricted to http://127.0.0.1:9909.");
  }
}

async function restoreKeyPair(value: StoredKeyPair): Promise<KeyPairSigner> {
  const algorithm = { name: "Ed25519" };
  const privateKey = await crypto.subtle.importKey("jwk", value.privateKey, algorithm, true, ["sign"]);
  const publicKey = await crypto.subtle.importKey("jwk", value.publicKey, algorithm, true, ["verify"]);
  return await createSignerFromKeyPair({ privateKey, publicKey });
}

async function storeKeyPair(signer: KeyPairSigner): Promise<StoredKeyPair> {
  return {
    privateKey: await crypto.subtle.exportKey("jwk", signer.keyPair.privateKey),
    publicKey: await crypto.subtle.exportKey("jwk", signer.keyPair.publicKey)
  };
}

async function restoreOrCreateIdentities(): Promise<LocalDemoIdentityMap> {
  assertLocalnetOnly();
  let stored: StoredIdentityMap = {};
  try {
    const saved = window.sessionStorage.getItem(STORAGE_KEY);
    if (saved) stored = JSON.parse(saved) as StoredIdentityMap;
    else {
      // Keep the currently enrolled manufacturer when upgrading an open demo.
      const legacy = window.sessionStorage.getItem(LEGACY_STORAGE_KEY);
      if (legacy) stored.manufacturer = JSON.parse(legacy) as StoredKeyPair;
    }
  } catch { stored = {}; }

  const identities = {} as LocalDemoIdentityMap;
  for (const role of LOCAL_DEMO_ROLES) {
    try { identities[role] = stored[role] ? await restoreKeyPair(stored[role]) : await generateKeyPairSigner(true); }
    catch { identities[role] = await generateKeyPairSigner(true); }
  }

  const persisted = Object.fromEntries(
    await Promise.all(LOCAL_DEMO_ROLES.map(async (role) => [role, await storeKeyPair(identities[role])]))
  ) as Record<LocalDemoRole, StoredKeyPair>;
  window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(persisted));
  window.sessionStorage.removeItem(LEGACY_STORAGE_KEY);
  return identities;
}

/** Returns all role-specific temporary identities for this browser session. */
export function getLocalDevelopmentIdentities(): Promise<LocalDemoIdentityMap> {
  identitiesPromise ??= restoreOrCreateIdentities();
  return identitiesPromise;
}

let reviewerSigners: Promise<KeyPairSigner[]> | null = null;

export function getLocalReviewSigners(): Promise<KeyPairSigner[]> {
  assertLocalnetOnly();
  const storageKey = "pentavalent.verification-demo-reviewers.v1";
  reviewerSigners ??= (async () => {
    const saved = window.sessionStorage.getItem(storageKey);
    if (saved) {
      const stored = JSON.parse(saved) as StoredKeyPair[];
      if (stored.length !== 5) throw new Error("Invalid saved reviewer wallet set.");
      return Promise.all(stored.map(restoreKeyPair));
    }
    const signers = await Promise.all(Array.from({ length: 5 }, () => generateKeyPairSigner(true)));
    window.sessionStorage.setItem(storageKey, JSON.stringify(await Promise.all(signers.map(storeKeyPair))));
    return signers;
  })();
  return reviewerSigners;
}
