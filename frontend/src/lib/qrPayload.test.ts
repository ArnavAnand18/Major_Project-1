import { describe, expect, it } from "vitest";

import { batchIdFromQrPayload, publicVerificationUrl } from "./qrPayload";

describe("public QR payloads", () => {
  it("contains only an encoded public batch ID in a verification URL", () => {
    const url = publicVerificationUrl("PENTA/QR 001", "http://localhost:5173/");
    expect(url).toBe("http://localhost:5173/?batch=PENTA%2FQR+001");
    expect(batchIdFromQrPayload(url)).toBe("PENTA/QR 001");
  });

  it("accepts a plain batch ID and rejects an empty payload", () => {
    expect(batchIdFromQrPayload("PENTA-QR-001")).toBe("PENTA-QR-001");
    expect(() => batchIdFromQrPayload("  ")).toThrow("empty");
  });

  it("does not treat an unrelated URL as a batch ID", () => {
    expect(() => batchIdFromQrPayload("https://example.test/not-a-batch")).toThrow("batch ID");
  });
});
