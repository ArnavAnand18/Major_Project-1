import { useEffect, useState } from "react";

import { type KeyPairSigner } from "@solana/signers";
import { getLocalDevelopmentIdentities, LOCAL_DEMO_ROLES, type LocalDemoIdentityMap, type LocalDemoRole } from "../lib/localDevelopmentSigner";

function shortAddress(address: string): string {
  return `${address.slice(0, 5)}…${address.slice(-5)}`;
}

type Props = {
  activeRole: LocalDemoRole;
  onActiveRoleChange: (role: LocalDemoRole) => void;
  onSignerReady: (role: LocalDemoRole, signer: KeyPairSigner) => void;
};

function label(role: LocalDemoRole): string {
  return role === "centre" ? "Vaccination centre" : `${role.slice(0, 1).toUpperCase()}${role.slice(1)}`;
}

export function WalletPanel({ activeRole, onActiveRoleChange, onSignerReady }: Props): React.JSX.Element {
  const [identities, setIdentities] = useState<LocalDemoIdentityMap | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    void getLocalDevelopmentIdentities()
      .then(setIdentities)
      .catch((reason: unknown) => setError(reason instanceof Error ? reason.message : "Could not create the local development signer."));
  }, []);

  const signer = identities?.[activeRole] ?? null;
  useEffect(() => {
    if (signer) onSignerReady(activeRole, signer);
  }, [activeRole, onSignerReady, signer]);

  return (
    <section className="wallet-panel" aria-label="Local development signer">
      <p className="eyebrow">Local demo identities</p>
      <div className="button-row">
        {LOCAL_DEMO_ROLES.map((role) => (
          <button key={role} type="button" className={role === activeRole ? "secondary" : "nav-button"} onClick={() => { setCopied(false); onActiveRoleChange(role); }}>
            {label(role)}
          </button>
        ))}
      </div>
      <p>Active participant: <strong>{label(activeRole)}</strong></p>
      {signer ? <strong title={signer.address}>{shortAddress(signer.address)}</strong> : <p>Creating temporary local key…</p>}
      {signer ? (
        <button
          type="button"
          className="secondary"
          onClick={() => void navigator.clipboard.writeText(signer.address).then(() => setCopied(true))}
        >
          {copied ? "Address copied" : "Copy local address"}
        </button>
      ) : null}
      <p className="success-text">Each participant has a different key and signs only to this computer's local validator.</p>
      <p>All three temporary keys are stored only for this browser session. They are not Phantom accounts, cannot access real funds, and are removed when the browser session ends.</p>
      {error ? <p className="error-text">{error}</p> : null}
    </section>
  );
}
