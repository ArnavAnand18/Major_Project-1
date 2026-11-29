/**
 * Minimal, audited instruction builders for this project's generated Anchor IDL.
 *
 * The API plan is untrusted input.  We validate its action, public accounts,
 * and arguments before converting it to instruction bytes.  This module never
 * accesses a private key and never sends a transaction.
 */

import { AccountRole, address, type Instruction } from "@solana/kit";

import type { ChainActionPlan } from "./api";

const REGISTER_BATCH_DISCRIMINATOR = Uint8Array.from([255, 186, 59, 153, 95, 233, 143, 171]);
const SUBMIT_REVIEW = Uint8Array.from([232, 233, 170, 192, 181, 240, 218, 253]);
const VOTE_REVIEW = Uint8Array.from([217, 124, 71, 235, 213, 72, 46, 3]);
const WITHDRAW_REVIEW = Uint8Array.from([140, 9, 107, 243, 171, 28, 43, 218]);
const DISPATCH_SHIPMENT = Uint8Array.from([13, 177, 125, 156, 194, 23, 166, 58]);
const RECORD_SHIPMENT_RECEIPT = Uint8Array.from([120, 95, 142, 44, 26, 81, 49, 200]);
const VOTE_SHIPMENT_DISPUTE = Uint8Array.from([81, 144, 112, 57, 30, 70, 240, 94]);
const TRANSFER_CUSTODY_DISCRIMINATOR = Uint8Array.from([183, 149, 207, 218, 216, 15, 178, 48]);
const TRANSFER_QUANTITY_DISCRIMINATOR = Uint8Array.from([57, 40, 18, 191, 174, 10, 105, 29]);
const SET_RECALL_DISCRIMINATOR = Uint8Array.from([181, 91, 230, 10, 225, 101, 212, 164]);
const RECORD_TEMPERATURE_CHECKPOINT_DISCRIMINATOR = Uint8Array.from([54, 103, 124, 128, 226, 141, 13, 196]);
const RECORD_VIAL_OPENING_DISCRIMINATOR = Uint8Array.from([225, 36, 14, 171, 155, 246, 147, 231]);
const CONSUME_DOSES_DISCRIMINATOR = Uint8Array.from([240, 128, 213, 186, 67, 118, 241, 79]);

function join(...parts: Uint8Array[]): Uint8Array {
  const output = new Uint8Array(parts.reduce((total, part) => total + part.length, 0));
  let offset = 0;
  for (const part of parts) {
    output.set(part, offset);
    offset += part.length;
  }
  return output;
}

function u32(value: number): Uint8Array {
  if (!Number.isInteger(value) || value < 0 || value > 0xffff_ffff) throw new Error("Expected a u32 value.");
  const output = new Uint8Array(4);
  new DataView(output.buffer).setUint32(0, value, true);
  return output;
}

function i32(value: number): Uint8Array {
  if (!Number.isInteger(value) || value < -2_147_483_648 || value > 2_147_483_647) throw new Error("Expected an i32 value.");
  const output = new Uint8Array(4);
  new DataView(output.buffer).setInt32(0, value, true);
  return output;
}

function i16(value: number): Uint8Array {
  if (!Number.isInteger(value) || value < -32_768 || value > 32_767) throw new Error("Expected an i16 value.");
  const output = new Uint8Array(2);
  new DataView(output.buffer).setInt16(0, value, true);
  return output;
}

function i64(value: number): Uint8Array {
  if (!Number.isSafeInteger(value)) throw new Error("Expected a safe integer for i64.");
  const output = new Uint8Array(8);
  new DataView(output.buffer).setBigInt64(0, BigInt(value), true);
  return output;
}

function u64(value: number): Uint8Array {
  if (!Number.isSafeInteger(value) || value < 0) throw new Error("Expected a non-negative safe integer for u64.");
  const output = new Uint8Array(8);
  new DataView(output.buffer).setBigUint64(0, BigInt(value), true);
  return output;
}

function borshString(value: unknown, label: string): Uint8Array {
  if (typeof value !== "string" || value.length === 0) throw new Error(`${label} must be a non-empty string.`);
  const encoded = new TextEncoder().encode(value);
  return join(u32(encoded.length), encoded);
}

function hex32(value: unknown, label: string): Uint8Array {
  if (typeof value !== "string" || !/^[0-9a-f]{64}$/i.test(value)) throw new Error(`${label} must be a 32-byte hex digest.`);
  return Uint8Array.from(value.match(/.{2}/g)!.map((byte) => Number.parseInt(byte, 16)));
}

function numericArg(args: Record<string, unknown>, name: string): number {
  const value = args[name];
  if (typeof value !== "number") throw new Error(`${name} is missing or invalid.`);
  return value;
}

function account(plan: ChainActionPlan, name: string): string {
  const value = plan.accounts[name];
  if (typeof value !== "string" || value.length === 0) throw new Error(`Action plan is missing the ${name} account.`);
  return value;
}

function registerBatchData(args: Record<string, unknown>, discriminator = REGISTER_BATCH_DISCRIMINATOR): Uint8Array {
  const documentHash = args.document_hash_hex;
  const optionalDocumentHash = documentHash === null ? Uint8Array.of(0) : join(Uint8Array.of(1), hex32(documentHash, "document_hash_hex"));
  return join(
    discriminator,
    borshString(args.batch_id, "batch_id"),
    hex32(args.batch_id_digest_hex, "batch_id_digest_hex"),
    borshString(args.product_code, "product_code"),
    i32(numericArg(args, "manufacture_day")),
    i32(numericArg(args, "expiry_day")),
    u64(numericArg(args, "initial_quantity")),
    optionalDocumentHash
  );
}

function temperatureCheckpointData(args: Record<string, unknown>): Uint8Array {
  const temperature = args.temperature_tenths;
  const optionalTemperature = temperature === null
    ? Uint8Array.of(0)
    : join(Uint8Array.of(1), i16(numericArg(args, "temperature_tenths")));
  const evidenceHash = args.evidence_hash_hex;
  const optionalEvidenceHash = evidenceHash === null
    ? Uint8Array.of(0)
    : join(Uint8Array.of(1), hex32(evidenceHash, "evidence_hash_hex"));
  const stage = numericArg(args, "stage");
  const checkpointStatus = numericArg(args, "status");
  if (!Number.isInteger(stage) || stage < 0 || stage > 3) throw new Error("stage must be a known checkpoint stage.");
  if (!Number.isInteger(checkpointStatus) || checkpointStatus < 0 || checkpointStatus > 2) throw new Error("status must be a known checkpoint status.");
  return join(
    RECORD_TEMPERATURE_CHECKPOINT_DISCRIMINATOR,
    hex32(args.checkpoint_digest_hex, "checkpoint_digest_hex"),
    Uint8Array.of(stage),
    borshString(args.public_facility_code, "public_facility_code"),
    i64(numericArg(args, "captured_at_unix_seconds")),
    optionalTemperature,
    Uint8Array.of(checkpointStatus),
    optionalEvidenceHash
  );
}

/** Build exactly one project Anchor instruction from a checked API plan. */
export function buildAnchorInstruction(plan: ChainActionPlan): Instruction {
  const programAddress = address(plan.program_id);
  const reviewAccount = () => ({ address: address(account(plan, "review")), role: AccountRole.WRITABLE } as const);
  if (plan.action === "submit_batch_review" && plan.instruction === plan.action) {
    return {
      programAddress, data: registerBatchData(plan.args, SUBMIT_REVIEW),
      accounts: [
        { address: address(account(plan, "manufacturer")), role: AccountRole.WRITABLE_SIGNER },
        { address: address(account(plan, "role_assignment")), role: AccountRole.READONLY },
        { address: address(account(plan, "council")), role: AccountRole.READONLY },
        reviewAccount(),
        { address: address(account(plan, "manufacturer_hold")), role: AccountRole.READONLY },
        { address: address(account(plan, "system_program")), role: AccountRole.READONLY }
      ]
    };
  }
  if (plan.action === "vote_batch_review" && plan.instruction === plan.action) {
    const reason = numericArg(plan.args, "reason");
    const approval = plan.args.approve;
    if (typeof approval !== "boolean" || !Number.isInteger(reason) || (approval ? reason !== 0 : reason < 1 || reason > 4)) {
      throw new Error("Choose a valid vote and reason.");
    }
    return {
      programAddress, data: join(VOTE_REVIEW, Uint8Array.of(approval ? 1 : 0, reason)),
      accounts: [
        { address: address(account(plan, "verifier")), role: AccountRole.READONLY_SIGNER },
        { address: address(account(plan, "council")), role: AccountRole.READONLY },
        reviewAccount()
      ]
    };
  }
  if (plan.action === "withdraw_batch_review" && plan.instruction === plan.action) {
    return {
      programAddress, data: WITHDRAW_REVIEW,
      accounts: [{ address: address(account(plan, "manufacturer")), role: AccountRole.READONLY_SIGNER }, reviewAccount()]
    };
  }
  if (plan.action === "register_batch" && plan.instruction === "register_batch") {
    return {
      programAddress,
      data: registerBatchData(plan.args),
      accounts: [
        { address: address(account(plan, "manufacturer")), role: AccountRole.WRITABLE_SIGNER },
        { address: address(account(plan, "role_assignment")), role: AccountRole.READONLY },
        reviewAccount(),
        { address: address(account(plan, "manufacturer_hold")), role: AccountRole.READONLY },
        { address: address(account(plan, "batch")), role: AccountRole.WRITABLE },
        { address: address(account(plan, "manufacturer_inventory")), role: AccountRole.WRITABLE },
        { address: address(account(plan, "system_program")), role: AccountRole.READONLY }
      ]
    };
  }
  const shipmentMeta = (name: string, role: AccountRole) => ({ address: address(account(plan, name)), role });
  if (plan.action === "dispatch_shipment" && plan.instruction === plan.action) {
    return {
      programAddress,
      data: join(DISPATCH_SHIPMENT, u64(numericArg(plan.args, "expected_quantity")),
        hex32(plan.args.evidence_hash_hex, "evidence_hash_hex")),
      accounts: [
        shipmentMeta("manufacturer", AccountRole.WRITABLE_SIGNER), shipmentMeta("manufacturer_role", AccountRole.READONLY),
        shipmentMeta("batch", AccountRole.WRITABLE), shipmentMeta("source_inventory", AccountRole.WRITABLE),
        shipmentMeta("distributor", AccountRole.READONLY), shipmentMeta("distributor_role", AccountRole.READONLY),
        shipmentMeta("shipment", AccountRole.WRITABLE), shipmentMeta("system_program", AccountRole.READONLY)
      ]
    };
  }
  if (plan.action === "record_shipment_receipt" && plan.instruction === plan.action) {
    const matched = plan.args.reports_match;
    if (typeof matched !== "boolean") throw new Error("Select a report check result.");
    return {
      programAddress,
      data: join(RECORD_SHIPMENT_RECEIPT, u64(numericArg(plan.args, "received_quantity")),
        hex32(plan.args.evidence_hash_hex, "evidence_hash_hex"), Uint8Array.of(matched ? 1 : 0)),
      accounts: [
        shipmentMeta("distributor", AccountRole.WRITABLE_SIGNER), shipmentMeta("distributor_role", AccountRole.READONLY),
        shipmentMeta("batch", AccountRole.WRITABLE), shipmentMeta("shipment", AccountRole.WRITABLE),
        shipmentMeta("manufacturer_hold", AccountRole.WRITABLE), shipmentMeta("destination_inventory", AccountRole.WRITABLE),
        shipmentMeta("system_program", AccountRole.READONLY)
      ]
    };
  }
  if (plan.action === "vote_shipment_dispute" && plan.instruction === plan.action) {
    const release = plan.args.approve_release;
    if (typeof release !== "boolean") throw new Error("Choose a shipment decision.");
    return {
      programAddress,
      data: join(VOTE_SHIPMENT_DISPUTE, Uint8Array.of(release ? 1 : 0)),
      accounts: [
        shipmentMeta("verifier", AccountRole.READONLY_SIGNER), shipmentMeta("council", AccountRole.READONLY),
        shipmentMeta("batch", AccountRole.WRITABLE), shipmentMeta("shipment", AccountRole.WRITABLE),
        shipmentMeta("manufacturer_hold", AccountRole.WRITABLE), shipmentMeta("destination_inventory", AccountRole.WRITABLE)
      ]
    };
  }
  if (plan.action === "transfer_custody" && plan.instruction === "transfer_custody") {
    return {
      programAddress,
      data: TRANSFER_CUSTODY_DISCRIMINATOR,
      accounts: [
        { address: address(account(plan, "batch")), role: AccountRole.WRITABLE },
        { address: address(account(plan, "current_custodian")), role: AccountRole.READONLY_SIGNER },
        { address: address(account(plan, "current_role")), role: AccountRole.READONLY },
        { address: address(account(plan, "next_role")), role: AccountRole.READONLY },
        { address: address(account(plan, "next_custodian")), role: AccountRole.READONLY }
      ]
    };
  }
  if (plan.action === "transfer_quantity" && plan.instruction === "transfer_quantity") {
    // The saved demo ledger runs the original account layout, which funds
    // destination inventory creation from the source wallet itself.
    const separatePayer = import.meta.env.VITE_QUANTITY_TRANSFER_SEPARATE_PAYER === "true";
    return {
      programAddress,
      data: join(TRANSFER_QUANTITY_DISCRIMINATOR, u64(numericArg(plan.args, "quantity"))),
      accounts: [
        { address: address(account(plan, "source_facility")), role: separatePayer ? AccountRole.READONLY_SIGNER : AccountRole.WRITABLE_SIGNER },
        { address: address(account(plan, "source_role")), role: AccountRole.READONLY },
        { address: address(account(plan, "batch")), role: AccountRole.WRITABLE },
        { address: address(account(plan, "source_inventory")), role: AccountRole.WRITABLE },
        { address: address(account(plan, "destination_role")), role: AccountRole.READONLY },
        { address: address(account(plan, "destination_facility")), role: AccountRole.READONLY },
        ...separatePayer ? [{ address: address(account(plan, "payer")), role: AccountRole.WRITABLE_SIGNER }] : [],
        { address: address(account(plan, "destination_inventory")), role: AccountRole.WRITABLE },
        { address: address(account(plan, "system_program")), role: AccountRole.READONLY }
      ]
    };
  }
  if (plan.action === "set_recall" && plan.instruction === "set_recall") {
    return {
      programAddress,
      data: SET_RECALL_DISCRIMINATOR,
      accounts: [
        { address: address(account(plan, "batch")), role: AccountRole.WRITABLE },
        { address: address(account(plan, "actor")), role: AccountRole.READONLY_SIGNER },
        { address: address(account(plan, "authority_config")), role: AccountRole.READONLY },
        { address: address(account(plan, "actor_role")), role: AccountRole.READONLY }
      ]
    };
  }
  if (plan.action === "record_temperature_checkpoint" && plan.instruction === "record_temperature_checkpoint") {
    return {
      programAddress,
      data: temperatureCheckpointData(plan.args),
      accounts: [
        { address: address(account(plan, "batch")), role: AccountRole.WRITABLE },
        { address: address(account(plan, "current_custodian")), role: AccountRole.READONLY_SIGNER },
        { address: address(account(plan, "current_role")), role: AccountRole.READONLY },
        { address: address(account(plan, "payer")), role: AccountRole.WRITABLE_SIGNER },
        { address: address(account(plan, "checkpoint")), role: AccountRole.WRITABLE },
        { address: address(account(plan, "system_program")), role: AccountRole.READONLY }
      ]
    };
  }
  if (plan.action === "record_vial_opening" && plan.instruction === "record_vial_opening") {
    return {
      programAddress,
      data: join(RECORD_VIAL_OPENING_DISCRIMINATOR, hex32(plan.args.opening_nonce_hex, "opening_nonce_hex")),
      accounts: [
        { address: address(account(plan, "centre")), role: AccountRole.READONLY_SIGNER },
        { address: address(account(plan, "centre_role")), role: AccountRole.READONLY },
        { address: address(account(plan, "batch")), role: AccountRole.WRITABLE },
        { address: address(account(plan, "centre_inventory")), role: AccountRole.READONLY },
        { address: address(account(plan, "open_vial_policy")), role: AccountRole.READONLY },
        { address: address(account(plan, "payer")), role: AccountRole.WRITABLE_SIGNER },
        { address: address(account(plan, "vial_opening")), role: AccountRole.WRITABLE },
        { address: address(account(plan, "system_program")), role: AccountRole.READONLY }
      ]
    };
  }
  if (plan.action === "consume_doses" && plan.instruction === "consume_doses") {
    return {
      programAddress,
      data: join(CONSUME_DOSES_DISCRIMINATOR, u64(numericArg(plan.args, "quantity"))),
      accounts: [
        { address: address(account(plan, "centre")), role: AccountRole.READONLY_SIGNER },
        { address: address(account(plan, "centre_role")), role: AccountRole.READONLY },
        { address: address(account(plan, "batch")), role: AccountRole.WRITABLE },
        { address: address(account(plan, "centre_inventory")), role: AccountRole.WRITABLE },
        { address: address(account(plan, "vial_opening")), role: AccountRole.READONLY }
      ]
    };
  }
  throw new Error("Action and instruction names do not match a supported project instruction.");
}
