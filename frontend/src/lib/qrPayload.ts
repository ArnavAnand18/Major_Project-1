/** QR payload helpers. QR codes carry only a public batch identifier. */

export function publicVerificationUrl(batchId: string, baseUrl: string): string {
  const url = new URL(baseUrl);
  url.searchParams.set("batch", batchId);
  return url.toString();
}

export function batchIdFromQrPayload(payload: string): string {
  const trimmed = payload.trim();
  if (!trimmed) throw new Error("The QR code is empty.");
  let url: URL | null = null;
  try {
    url = new URL(trimmed);
  } catch { /* A QR code may contain a plain batch ID instead of a URL. */ }
  if (url !== null) {
    const batchId = url.searchParams.get("batch");
    if (batchId) return batchId;
    throw new Error("The QR verification URL does not contain a batch ID.");
  }
  if (trimmed.length > 100) throw new Error("The QR payload is not a valid batch ID.");
  return trimmed;
}
