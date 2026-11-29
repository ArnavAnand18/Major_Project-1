import { address, getAddressEncoder, getProgramDerivedAddress } from "@solana/kit";

export const PROGRAM = address(import.meta.env.VITE_SOLANA_PROGRAM_ID ?? "489pznKdyZt6Z4C2tHy8GNrPmzYipAUnPSzTtGgV5NAv");
const RPC = import.meta.env.VITE_SOLANA_RPC_URL ?? "http://127.0.0.1:9909";
export const SYSTEM = "11111111111111111111111111111111";
export const encoder = new TextEncoder();
export const hex = (bytes: Uint8Array) => Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
export const digest = async (value: ArrayBuffer) => new Uint8Array(await crypto.subtle.digest("SHA-256", value));

export async function pda(seed: string, ...seeds: (Uint8Array | ReturnType<ReturnType<typeof getAddressEncoder>["encode"]>)[]): Promise<string> {
  const [result] = await getProgramDerivedAddress({ programAddress: PROGRAM, seeds: [encoder.encode(seed), ...seeds] });
  return result;
}

export async function accountData(key: string, accountName: string): Promise<Uint8Array> {
  const response = await fetch(RPC, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "getAccountInfo", params: [address(key), { encoding: "base64", commitment: "confirmed" }] })
  });
  if (!response.ok) throw new Error("Could not reach the isolated verification validator.");
  const envelope = await response.json();
  const account = envelope.result?.value;
  if (!account || account.owner !== PROGRAM || account.data?.[1] !== "base64" || typeof account.data[0] !== "string") {
    throw new Error("This verification account is unavailable on the configured validator.");
  }
  const bytes = Uint8Array.from(atob(account.data[0]), (character) => character.charCodeAt(0));
  const expected = await digest(encoder.encode("account:" + accountName).buffer);
  if (hex(bytes.slice(0, 8)) !== hex(expected.slice(0, 8))) throw new Error("Unexpected verification account type.");
  return bytes;
}

