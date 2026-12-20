/** The device label's QR code reads `autocare:claim:<device id>:<claim code>` (app/api/devices.py). */
export function parseLabel(text: string): { device_id: string; claim_code: string } | null {
  const m = /^autocare:claim:([A-Z0-9][A-Z0-9-]{2,31}):(\S+)$/.exec(text.trim());
  return m ? { device_id: m[1], claim_code: m[2] } : null;
}
