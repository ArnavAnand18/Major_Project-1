import { describe, expect, it } from "vitest";
import { decodePublicBatch, decodePublicInventory, decodePublicVialOpening } from "./publicChainDecoder";

const PROGRAM = "489pznKdyZt6Z4C2tHy8GNrPmzYipAUnPSzTtGgV5NAv";
const discriminator = Uint8Array.from([156, 194, 70, 44, 22, 88, 137, 44]);

function u32(value: number): Uint8Array { const bytes = new Uint8Array(4); new DataView(bytes.buffer).setUint32(0, value, true); return bytes; }
function i32(value: number): Uint8Array { const bytes = new Uint8Array(4); new DataView(bytes.buffer).setInt32(0, value, true); return bytes; }
function u64(value: bigint): Uint8Array { const bytes = new Uint8Array(8); new DataView(bytes.buffer).setBigUint64(0, value, true); return bytes; }
function i64(value: bigint): Uint8Array { const bytes = new Uint8Array(8); new DataView(bytes.buffer).setBigInt64(0, value, true); return bytes; }
function join(...parts: Uint8Array[]): Uint8Array { const result = new Uint8Array(parts.reduce((size, item) => size + item.length, 0)); let offset = 0; for (const part of parts) { result.set(part, offset); offset += part.length; } return result; }
function text(value: string): Uint8Array { const encoded = new TextEncoder().encode(value); return join(u32(encoded.length), encoded); }

const validBatch = join(discriminator, text("PENTA-ONCHAIN-001"), text("PENTAVALENT"), i32(20_000), i32(40_000), u64(500n), new Uint8Array(64), Uint8Array.of(0, 0), new Uint8Array(2));
const inventoryDiscriminator = Uint8Array.from([97, 218, 167, 233, 216, 170, 49, 27]);
const openingDiscriminator = Uint8Array.from([97, 19, 45, 0, 203, 7, 177, 16]);

describe("public chain account decoder", () => {
  it("accepts a program-owned Batch account and returns public fields", () => {
    expect(decodePublicBatch(validBatch, PROGRAM, PROGRAM)).toMatchObject({ batchId: "PENTA-ONCHAIN-001", productCode: "PENTAVALENT", recalled: false, initialQuantity: 500n });
  });

  it("rejects an account that another program owns", () => {
    expect(() => decodePublicBatch(validBatch, "11111111111111111111111111111111", PROGRAM)).toThrow("not owned");
  });

  it("rejects a wrong Anchor account discriminator", () => {
    const malformed = validBatch.slice(); malformed[0] = 0;
    expect(() => decodePublicBatch(malformed, PROGRAM, PROGRAM)).toThrow("discriminator");
  });

  it("decodes and retains the inventory facility address", () => {
    const inventory = join(inventoryDiscriminator, new Uint8Array(64), u64(145n), u64(150n), Uint8Array.of(1, 1));
    expect(decodePublicInventory(inventory, PROGRAM, PROGRAM)).toMatchObject({ availableQuantity: 145n, totalReceivedQuantity: 150n });
    expect(decodePublicInventory(inventory, PROGRAM, PROGRAM).facilityAddress).toBe("11111111111111111111111111111111");
  });

  it("decodes vial-opening centre and opener addresses before its time window", () => {
    const opening = join(openingDiscriminator, new Uint8Array(128), i64(1_700_000_000n), i64(1_700_003_600n), Uint8Array.of(0, 1, 1));
    const decoded = decodePublicVialOpening(opening, PROGRAM, PROGRAM);
    expect(decoded.centreAddress).toBe("11111111111111111111111111111111");
    expect(decoded.openerAddress).toBe("11111111111111111111111111111111");
    expect(decoded.usableUntil).toBe(1_700_003_600n);
  });
});
