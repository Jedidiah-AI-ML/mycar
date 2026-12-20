import { describe, expect, it } from "vitest";
import { parseLabel } from "../../lib/label";
import { missing } from "../../lib/capabilities";
import { ago, km } from "../../lib/format";

describe("device label QR", () => {
  it("reads the device id and claim code", () => {
    expect(parseLabel("autocare:claim:FM1-0007:k3y-Abc_9")).toEqual({ device_id: "FM1-0007", claim_code: "k3y-Abc_9" });
    expect(parseLabel("  autocare:claim:FM1-0007:abc\n")).toEqual({ device_id: "FM1-0007", claim_code: "abc" });
  });
  it("refuses anything that isn't an AutoCare label", () => {
    for (const t of ["https://example.com", "autocare:claim:fm1-0007:abc", "autocare:claim:FM1-0007:", "autocare:pair:FM1-0007:x"])
      expect(parseLabel(t)).toBeNull();
  });
});

describe("capability notices", () => {
  it("names only what the device reported missing", () => {
    expect(missing({ mode06: false, mode07: true, gnss: true })).toEqual([expect.stringContaining("Mode 06")]);
    expect(missing({ mode06: true })).toEqual([]);
    expect(missing(undefined)).toEqual([]);
  });
});

describe("formatting", () => {
  it("shows km and how long ago", () => {
    expect(km(12345.6)).toBe("12,346 km");
    expect(km(null)).toBe("—");
    const now = Date.parse("2026-12-20T12:00:00Z");
    expect(ago("2026-12-20T11:59:40Z", now)).toBe("just now");
    expect(ago("2026-12-20T11:45:00Z", now)).toBe("15 min ago");
    expect(ago("2026-12-19T12:00:00Z", now)).toBe("24 h ago");
    expect(ago("2026-12-15T12:00:00Z", now)).toBe("5 days ago");
    expect(ago(null, now)).toBe("never");
  });
});
