import { afterEach, describe, expect, it, vi } from "vitest";

import { getCentreActivity } from "./api";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("centre activity API", () => {
  it("requests the selected batch with the centre actor identity", async () => {
    const responseBody = {
      batch_id: "PENTA/CENTRE 001",
      centre_actor_id: "actor-1",
      centre_wallet_address: "centre-wallet",
      latest_indexed_available_quantity: 145,
      latest_indexed_slot: 12,
      balance_observations: [],
      vial_openings: [],
      dose_consumptions: [],
      projection_notice: "Indexed events only."
    };
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => responseBody
    });
    vi.stubGlobal("fetch", fetchMock);

    const result = await getCentreActivity("actor-1", "PENTA/CENTRE 001");

    expect(result.latest_indexed_available_quantity).toBe(145);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/batches/PENTA%2FCENTRE%20001/centre-activity",
      { headers: { "X-Actor-ID": "actor-1" } }
    );
  });
});
