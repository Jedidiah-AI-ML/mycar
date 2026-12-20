"use client";

import { useEffect, useRef, useState, useSyncExternalStore, type FormEvent } from "react";
import { api, ApiError, type Schemas } from "@/lib/api";
import { useCar } from "@/lib/car";
import { invalidate, useApi } from "@/lib/useApi";
import { ago, bytes } from "@/lib/format";
import { Button, Card, ErrorNote, Field } from "@/components/ui";
import { Badge } from "@/components/Badge";
import { parseLabel } from "@/lib/label";

type Device = Schemas["DeviceStatus"];

const noop = () => () => {};

type Detector = { detect: (src: CanvasImageSource) => Promise<{ rawValue: string }[]> };
type DetectorCtor = new (o: { formats: string[] }) => Detector;

/** The browser's own barcode reader (Chrome on Android). Where missing, people type. */
function Scanner({ onCode, onClose }: { onCode: (t: string) => void; onClose: () => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let stream: MediaStream | null = null;
    let stop = false;
    const Ctor = (globalThis as { BarcodeDetector?: DetectorCtor }).BarcodeDetector!;
    const detector = new Ctor({ formats: ["qr_code"] });
    (async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
        if (!video.current) return;
        video.current.srcObject = stream;
        await video.current.play();
        while (!stop) {
          const found = await detector.detect(video.current).catch(() => []);
          if (found[0]) {
            onCode(found[0].rawValue);
            return;
          }
          await new Promise((r) => setTimeout(r, 250));
        }
      } catch {
        setError("The camera isn't available. Type the device ID and claim code instead.");
      }
    })();
    return () => {
      stop = true;
      stream?.getTracks().forEach((t) => t.stop());
    };
  }, [onCode]);
  return (
    <div className="space-y-2">
      <video ref={video} className="aspect-square w-full rounded-lg bg-black object-cover" muted playsInline />
      <ErrorNote>{error}</ErrorNote>
      <button type="button" onClick={onClose} className="text-sm underline">
        Cancel scanning
      </button>
    </div>
  );
}

function Claim({ id, onDone }: { id: string; onDone: () => void }) {
  const [deviceId, setDeviceId] = useState("");
  const [code, setCode] = useState("");
  const [scanning, setScanning] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const canScan = useSyncExternalStore(
    noop,
    () => "BarcodeDetector" in globalThis && !!navigator.mediaDevices,
    () => false,
  );

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api(`/vehicles/${id}/device`, {
        method: "POST",
        body: { device_id: deviceId.trim().toUpperCase(), claim_code: code.trim() },
      });
      invalidate("/fleet");
      onDone();
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 403 // same answer for unknown id and wrong code
          ? "That device ID and claim code don't match. Check the label."
          : (err as Error).message,
      );
      setBusy(false);
    }
  }

  return (
    <Card>
      <h2 className="text-lg font-semibold">Claim your device</h2>
      <p className="mb-4 text-sm text-slate-600">
        Plug the device into the car&apos;s OBD port (under the dashboard, driver&apos;s side), then enter what&apos;s on its
        label.
      </p>
      {scanning ? (
        <Scanner
          onClose={() => setScanning(false)}
          onCode={(t) => {
            const p = parseLabel(t);
            setScanning(false);
            if (p) {
              setDeviceId(p.device_id);
              setCode(p.claim_code);
            } else setError("That QR code isn't an AutoCare device label.");
          }}
        />
      ) : (
        <form onSubmit={onSubmit} className="space-y-4">
          {canScan && (
            <button type="button" onClick={() => setScanning(true)} className="w-full rounded-lg border border-teal-700 px-4 py-2.5 font-medium text-teal-800">
              Scan the QR label
            </button>
          )}
          <Field label="Device ID" name="device_id" value={deviceId} onChange={(e) => setDeviceId(e.target.value)} required placeholder="FM1-0001" autoCapitalize="characters" />
          <Field label="Claim code" name="claim_code" value={code} onChange={(e) => setCode(e.target.value)} required autoComplete="off" />
          <ErrorNote>{error}</ErrorNote>
          <Button type="submit" disabled={busy} className="w-full">
            {busy ? "Claiming…" : "Claim device"}
          </Button>
        </form>
      )}
    </Card>
  );
}

const SIGNAL: Record<string, string> = { excellent: "Excellent", good: "Good", fair: "Fair", poor: "Poor", unknown: "Unknown" };

function DeviceCard({ d }: { d: Device }) {
  return (
    <Card>
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold">Device {d.device_id}</h2>
        <Badge t={d.online ? "ok" : "unknown"}>{d.online ? "Online" : "Offline"}</Badge>
      </div>
      <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
        <dt className="text-slate-500">Last seen</dt>
        <dd>{ago(d.last_seen_at)}</dd>
        <dt className="text-slate-500">Signal</dt>
        <dd>{SIGNAL[d.signal] ?? d.signal}</dd>
        <dt className="text-slate-500">Data this month</dt>
        <dd>{bytes(d.data_used_this_month_bytes)}</dd>
        <dt className="text-slate-500">Firmware</dt>
        <dd>{d.firmware_version ?? "—"}</dd>
      </dl>
      {!d.online && (
        <p className="mt-3 text-sm text-slate-600">
          Offline is normal while the car is parked: the device sleeps and uploads on the next drive.
        </p>
      )}
    </Card>
  );
}

export default function DevicePage() {
  const { id, canManage } = useCar();
  const dev = useApi<Device>(`/vehicles/${id}/device`);
  if (dev.data) return <DeviceCard d={dev.data} />;
  if (dev.error?.status === 404)
    return canManage ? (
      <Claim id={id} onDone={() => dev.reload()} />
    ) : (
      <Card>No device is linked to this car yet. The owner or a manager can claim one.</Card>
    );
  return dev.error ? <ErrorNote>{dev.error.detail}</ErrorNote> : <p className="text-slate-500">Loading…</p>;
}
