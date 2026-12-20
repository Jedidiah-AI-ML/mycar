/** What the user loses when the device can't do something (PRD 7: never a false "all good"). */
export const MISSING: Record<string, string> = {
  mode06: "This device can't read the car's self-test results (Mode 06), so early warnings from those tests aren't available.",
  mode07: "This device can't read pending codes (Mode 07), so faults show only once the car confirms them.",
  mode03: "This device can't read stored fault codes (Mode 03).",
  mode0a: "This device can't read permanent codes (Mode 0A).",
  freeze_frame: "This device can't read freeze frames, so code explanations have less detail.",
  battery_voltage: "This device can't measure battery voltage, so battery and charging checks are off.",
  cranking_voltage: "This device can't measure cranking voltage, so the battery's starting strength isn't tracked.",
  gnss: "Location is off (no permission or no GPS), so distances come from the speed sensor only.",
  accelerometer: "This device has no motion sensor, so harsh braking and acceleration aren't counted.",
  remote_commands: "This device can't run commands, so the Quick Health Scan isn't available.",
  live_pids: "This device can't read live engine data, so most health checks are off.",
};

export function missing(caps: Record<string, unknown> | undefined): string[] {
  if (!caps) return [];
  return Object.entries(MISSING)
    .filter(([k]) => caps[k] === false)
    .map(([, msg]) => msg);
}
