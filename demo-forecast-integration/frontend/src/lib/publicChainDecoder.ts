import { getAddressDecoder } from "@solana/kit";

/** Strict, database-free decoders for public Solana account data. */

const discriminators = {
  batch: [156, 194, 70, 44, 22, 88, 137, 44],
  inventory: [97, 218, 167, 233, 216, 170, 49, 27],
  temperatureCheckpoint: [47, 21, 106, 77, 109, 39, 175, 8],
  vialOpening: [97, 19, 45, 0, 203, 7, 177, 16],
  openVialPolicy: [214, 181, 53, 122, 232, 124, 10, 59]
} as const;

class Reader {
  private offset = 0;
  constructor(private readonly bytes: Uint8Array) {}
  private take(count: number): Uint8Array {
    const value = this.bytes.slice(this.offset, this.offset + count);
    if (value.length !== count) throw new Error("Malformed Solana account data.");
    this.offset += count;
    return value;
  }
  discriminator(expected: readonly number[]): void {
    const actual = this.take(8);
    if (!expected.every((value, index) => actual[index] === value)) throw new Error("Unexpected account discriminator.");
  }
  u8(): number { return this.take(1)[0]!; }
  i32(): number { const value = new DataView(this.take(4).buffer); return value.getInt32(0, true); }
  i16(): number { const value = new DataView(this.take(2).buffer); return value.getInt16(0, true); }
  i64(): bigint { const value = new DataView(this.take(8).buffer); return value.getBigInt64(0, true); }
  address(): string { return getAddressDecoder().decode(this.take(32)); }
  u64(): bigint { const value = new DataView(this.take(8).buffer); return value.getBigUint64(0, true); }
  string(): string { const count = new DataView(this.take(4).buffer).getUint32(0, true); return new TextDecoder().decode(this.take(count)); }
  skip(count: number): void { this.take(count); }
}

function requireProgramOwner(owner: string, programId: string): void {
  if (owner !== programId) throw new Error("Account is not owned by the vaccine traceability program.");
}

export type PublicBatch = { batchId: string; productCode: string; manufactureDay: number; expiryDay: number; initialQuantity: bigint; manufacturerAddress: string; currentCustodianAddress: string; recalled: boolean };
export type PublicInventory = { batchAddress: string; facilityAddress: string; availableQuantity: bigint; totalReceivedQuantity: bigint };
export type PublicCheckpoint = { batchAddress: string; stage: number; facilityCode: string; capturedAt: bigint; temperatureTenths: number | null; status: number };
export type PublicVialOpening = { batchAddress: string; centreAddress: string; openerAddress: string; openedAt: bigint; usableUntil: bigint; status: number };

export function decodePublicBatch(data: Uint8Array, owner: string, programId: string): PublicBatch {
  requireProgramOwner(owner, programId); const r = new Reader(data); r.discriminator(discriminators.batch);
  const batchId = r.string(); const productCode = r.string(); const manufactureDay = r.i32(); const expiryDay = r.i32(); const initialQuantity = r.u64();
  const manufacturerAddress = r.address(); const currentCustodianAddress = r.address(); const recalled = r.u8() === 1; const documentHash = r.u8(); if (documentHash === 1) r.skip(32); else if (documentHash !== 0) throw new Error("Malformed document hash.");
  r.skip(2); if (!batchId || !productCode || initialQuantity === 0n) throw new Error("Batch account violates public invariants.");
  return { batchId, productCode, manufactureDay, expiryDay, initialQuantity, manufacturerAddress, currentCustodianAddress, recalled };
}

export function decodePublicInventory(data: Uint8Array, owner: string, programId: string): PublicInventory {
  requireProgramOwner(owner, programId); const r = new Reader(data); r.discriminator(discriminators.inventory); const batchAddress = r.address(); const facilityAddress = r.address();
  return { batchAddress, facilityAddress, availableQuantity: r.u64(), totalReceivedQuantity: r.u64() };
}

export function decodePublicCheckpoint(data: Uint8Array, owner: string, programId: string): PublicCheckpoint {
  requireProgramOwner(owner, programId); const r = new Reader(data); r.discriminator(discriminators.temperatureCheckpoint); const batchAddress = r.address(); r.skip(32);
  const stage = r.u8(); const facilityCode = r.string(); const capturedAt = r.i64(); const present = r.u8(); const temperatureTenths = present === 0 ? null : present === 1 ? r.i16() : (() => { throw new Error("Malformed temperature."); })(); const status = r.u8();
  if (!/^[A-Z0-9_-]{2,32}$/.test(facilityCode) || stage > 3 || status > 2) throw new Error("Checkpoint account violates public invariants.");
  return { batchAddress, stage, facilityCode, capturedAt, temperatureTenths, status };
}

export function decodePublicVialOpening(data: Uint8Array, owner: string, programId: string): PublicVialOpening {
  requireProgramOwner(owner, programId); const r = new Reader(data); r.discriminator(discriminators.vialOpening); const batchAddress = r.address(); const centreAddress = r.address(); const openerAddress = r.address(); r.skip(32);
  const openedAt = r.i64(); const usableUntil = r.i64(); const status = r.u8(); if (usableUntil <= openedAt || status !== 0) throw new Error("Vial-opening account violates public invariants.");
  return { batchAddress, centreAddress, openerAddress, openedAt, usableUntil, status };
}

export function decodeOpenVialPolicySeconds(data: Uint8Array, owner: string, programId: string): bigint {
  requireProgramOwner(owner, programId); const r = new Reader(data); r.discriminator(discriminators.openVialPolicy); const seconds = r.i64(); if (seconds <= 0n) throw new Error("Invalid open-vial policy."); return seconds;
}
