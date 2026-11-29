import { AccountRole } from "@solana/kit";
import { describe, expect, it, vi } from "vitest";

import type { ChainActionPlan } from "./api";
import { buildAnchorInstruction } from "./anchorInstructions";

const PROGRAM = "489pznKdyZt6Z4C2tHy8GNrPmzYipAUnPSzTtGgV5NAv";
const MANUFACTURER = "ChbBLwEo9wQyMFVCEDAK7KtzWykuTzntC3D9poWS697i";
const DISTRIBUTOR = "2WVGddHRwyiFyPYWBj3vS9iZS6YnVYuS4zJEghdcmrEZ";
const BATCH = "3jBKZfmHXNQX2xHFu4Yd6S5gaBXBZZguWfGrz3Gix6Me";

function plan(action: ChainActionPlan["action"]): ChainActionPlan {
  const base = {
    request_id: "00000000-0000-0000-0000-000000000001",
    action,
    status: "pending_signature" as const,
    cluster: "localnet" as const,
    program_id: PROGRAM,
    expected_signer_wallet: MANUFACTURER,
    requires_wallet_signature: true as const,
    next_step: "Review the plan."
  };
  if (action === "register_batch") {
    return {
      ...base,
      instruction: "register_batch",
      accounts: { manufacturer: MANUFACTURER, role_assignment: DISTRIBUTOR, review: DISTRIBUTOR, manufacturer_hold: MANUFACTURER, batch: BATCH, manufacturer_inventory: DISTRIBUTOR, system_program: "11111111111111111111111111111111" },
      args: { batch_id: "PENTA-TEST-001", batch_id_digest_hex: "ab".repeat(32), product_code: "PENTAVALENT", manufacture_day: 20_000, expiry_day: 20_730, initial_quantity: 500, document_hash_hex: null }
    };
  }
  if (action === "transfer_custody") {
    return {
      ...base,
      instruction: "transfer_custody",
      accounts: { batch: BATCH, current_custodian: MANUFACTURER, current_role: DISTRIBUTOR, next_role: DISTRIBUTOR, next_custodian: DISTRIBUTOR },
      args: {}
    };
  }
  if (action === "transfer_quantity") {
    return {
      ...base,
      instruction: "transfer_quantity",
      accounts: { source_facility: MANUFACTURER, source_role: DISTRIBUTOR, batch: BATCH, source_inventory: DISTRIBUTOR, destination_role: DISTRIBUTOR, destination_facility: DISTRIBUTOR, payer: MANUFACTURER, destination_inventory: BATCH, system_program: "11111111111111111111111111111111" },
      args: { quantity: 150 }
    };
  }
  if (action === "record_temperature_checkpoint") {
    return {
      ...base,
      instruction: "record_temperature_checkpoint",
      accounts: { batch: BATCH, current_custodian: MANUFACTURER, current_role: DISTRIBUTOR, payer: MANUFACTURER, checkpoint: DISTRIBUTOR, system_program: "11111111111111111111111111111111" },
      args: { checkpoint_digest_hex: "cd".repeat(32), stage: 1, public_facility_code: "NCR-DIST-A", captured_at_unix_seconds: 1_790_000_000, temperature_tenths: 54, status: 0, evidence_hash_hex: null }
    };
  }
  if (action === "record_vial_opening") {
    return {
      ...base,
      instruction: "record_vial_opening",
      accounts: { centre: MANUFACTURER, centre_role: DISTRIBUTOR, batch: BATCH, centre_inventory: DISTRIBUTOR, open_vial_policy: BATCH, payer: MANUFACTURER, vial_opening: DISTRIBUTOR, system_program: "11111111111111111111111111111111" },
      args: { opening_nonce_hex: "ef".repeat(32) }
    };
  }
  if (action === "consume_doses") {
    return {
      ...base,
      instruction: "consume_doses",
      accounts: { centre: MANUFACTURER, centre_role: DISTRIBUTOR, batch: BATCH, centre_inventory: DISTRIBUTOR, vial_opening: BATCH },
      args: { quantity: 10 }
    };
  }
  return {
    ...base,
    instruction: "set_recall",
    accounts: { batch: BATCH, actor: MANUFACTURER, authority_config: DISTRIBUTOR, actor_role: DISTRIBUTOR },
    args: {}
  };
}

describe("project Anchor instruction builder", () => {
  it("encodes the generated-IDL discriminator and Borsh registration data", () => {
    const instruction = buildAnchorInstruction(plan("register_batch"));

    expect([...instruction.data!.slice(0, 8)]).toEqual([255, 186, 59, 153, 95, 233, 143, 171]);
    expect([...instruction.accounts!.map((entry) => entry.role)]).toEqual([
      AccountRole.WRITABLE_SIGNER, AccountRole.READONLY, AccountRole.WRITABLE, AccountRole.READONLY, AccountRole.WRITABLE, AccountRole.WRITABLE, AccountRole.READONLY
    ]);
    expect(new TextDecoder().decode(instruction.data!.slice(12, 26))).toBe("PENTA-TEST-001");
  });

  it("encodes the signed distributor receipt count, evidence digest, and report result", () => {
    const base = plan("transfer_custody");
    const receipt = buildAnchorInstruction({
      ...base, action: "record_shipment_receipt", instruction: "record_shipment_receipt",
      accounts: {
        distributor: DISTRIBUTOR, distributor_role: MANUFACTURER, batch: BATCH, shipment: DISTRIBUTOR,
        manufacturer_hold: MANUFACTURER, destination_inventory: BATCH, system_program: "11111111111111111111111111111111"
      },
      args: { received_quantity: 480, evidence_hash_hex: "ab".repeat(32), reports_match: false }
    });
    expect([...receipt.data!]).toEqual([120, 95, 142, 44, 26, 81, 49, 200].concat([224, 1, 0, 0, 0, 0, 0, 0], Array(32).fill(0xab), [0]));
    expect(receipt.accounts!.map((entry) => entry.address)).toEqual([
      DISTRIBUTOR, MANUFACTURER, BATCH, DISTRIBUTOR, MANUFACTURER, BATCH, "11111111111111111111111111111111"
    ]);
    expect(receipt.accounts![0].role).toBe(AccountRole.WRITABLE_SIGNER);
  });

  it("preserves transfer and recall account order from the generated IDL", () => {
    const transfer = buildAnchorInstruction(plan("transfer_custody"));
    const recall = buildAnchorInstruction(plan("set_recall"));

    expect([...transfer.data!]).toEqual([183, 149, 207, 218, 216, 15, 178, 48]);
    expect(transfer.accounts!.map((entry) => entry.address)).toEqual([BATCH, MANUFACTURER, DISTRIBUTOR, DISTRIBUTOR, DISTRIBUTOR]);
    expect([...recall.data!]).toEqual([181, 91, 230, 10, 225, 101, 212, 164]);
    expect(recall.accounts!.map((entry) => entry.address)).toEqual([BATCH, MANUFACTURER, DISTRIBUTOR, DISTRIBUTOR]);
  });

  it("encodes the quantity transfer for the saved demo program", () => {
    const transfer = buildAnchorInstruction(plan("transfer_quantity"));

    expect([...transfer.data!.slice(0, 8)]).toEqual([57, 40, 18, 191, 174, 10, 105, 29]);
    expect([...transfer.data!.slice(8)]).toEqual([150, 0, 0, 0, 0, 0, 0, 0]);
    expect(transfer.accounts!.map((entry) => entry.role)).toEqual([
      AccountRole.WRITABLE_SIGNER, AccountRole.READONLY, AccountRole.WRITABLE, AccountRole.WRITABLE,
      AccountRole.READONLY, AccountRole.READONLY, AccountRole.WRITABLE, AccountRole.READONLY
    ]);
    expect(transfer.accounts!.slice(-2).map((entry) => entry.address)).toEqual([BATCH, "11111111111111111111111111111111"]);
  });

  it("supports the newer quantity transfer layout with a separate payer", () => {
    vi.stubEnv("VITE_QUANTITY_TRANSFER_SEPARATE_PAYER", "true");
    try {
      const transfer = buildAnchorInstruction(plan("transfer_quantity"));
      expect(transfer.accounts![0].role).toBe(AccountRole.READONLY_SIGNER);
      expect(transfer.accounts!.slice(-3).map((entry) => entry.address)).toEqual([MANUFACTURER, BATCH, "11111111111111111111111111111111"]);
      expect(transfer.accounts![6].role).toBe(AccountRole.WRITABLE_SIGNER);
    } finally {
      vi.unstubAllEnvs();
    }
  });

  it("encodes the immutable temperature-checkpoint PDA instruction", () => {
    const checkpoint = buildAnchorInstruction(plan("record_temperature_checkpoint"));

    expect([...checkpoint.data!.slice(0, 8)]).toEqual([54, 103, 124, 128, 226, 141, 13, 196]);
    expect(checkpoint.accounts!.map((entry) => entry.role)).toEqual([
      AccountRole.WRITABLE, AccountRole.READONLY_SIGNER, AccountRole.READONLY, AccountRole.WRITABLE_SIGNER, AccountRole.WRITABLE, AccountRole.READONLY
    ]);
    expect(checkpoint.accounts!.map((entry) => entry.address)).toEqual([BATCH, MANUFACTURER, DISTRIBUTOR, MANUFACTURER, DISTRIBUTOR, "11111111111111111111111111111111"]);
  });

  it("encodes vial opening and dose consumption with Anchor account order", () => {
    const opening = buildAnchorInstruction(plan("record_vial_opening"));
    const consumption = buildAnchorInstruction(plan("consume_doses"));

    expect([...opening.data!.slice(0, 8)]).toEqual([225, 36, 14, 171, 155, 246, 147, 231]);
    expect(opening.accounts!.map((entry) => entry.role)).toEqual([
      AccountRole.READONLY_SIGNER, AccountRole.READONLY, AccountRole.WRITABLE, AccountRole.READONLY,
      AccountRole.READONLY, AccountRole.WRITABLE_SIGNER, AccountRole.WRITABLE, AccountRole.READONLY
    ]);
    expect([...consumption.data!.slice(0, 8)]).toEqual([240, 128, 213, 186, 67, 118, 241, 79]);
    expect([...consumption.data!.slice(8)]).toEqual([10, 0, 0, 0, 0, 0, 0, 0]);
    expect(consumption.accounts!.map((entry) => entry.role)).toEqual([
      AccountRole.READONLY_SIGNER, AccountRole.READONLY, AccountRole.WRITABLE, AccountRole.WRITABLE, AccountRole.READONLY
    ]);
  });

  it("rejects a mismatched action and instruction name", () => {
    const invalid = { ...plan("set_recall"), instruction: "transfer_custody" };
    expect(() => buildAnchorInstruction(invalid)).toThrow("Action and instruction names");
  });
});
