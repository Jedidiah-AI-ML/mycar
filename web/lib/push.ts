"use client";

import { api } from "./api";

/** Web Push on this browser (PRD 5: the only way an urgent alert reaches a driver fast). */
export type PushState = "unsupported" | "denied" | "off" | "on";

const supported = () =>
  typeof window !== "undefined" && "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

async function registration() {
  // Production registers /sw.js on load (ServiceWorker.tsx); dev doesn't, so do it here.
  return (await navigator.serviceWorker.getRegistration("/")) ?? navigator.serviceWorker.register("/sw.js");
}

export async function pushState(): Promise<PushState> {
  if (!supported()) return "unsupported";
  if (Notification.permission === "denied") return "denied";
  const reg = await navigator.serviceWorker.getRegistration("/");
  return (await reg?.pushManager.getSubscription()) ? "on" : "off";
}

/** base64url VAPID key → the bytes PushManager wants. */
export function keyBytes(b64: string): Uint8Array<ArrayBuffer> {
  const s = atob((b64 + "=".repeat((4 - (b64.length % 4)) % 4)).replace(/-/g, "+").replace(/_/g, "/"));
  const out = new Uint8Array(new ArrayBuffer(s.length));
  for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i);
  return out;
}

/**
 * The browser registers with its push service (Chrome: Google's FCM; iPhone: Apple's) before our API is
 * involved. That can fail for a moment, so try twice, then say plainly what went wrong.
 */
async function subscribeOnce(reg: ServiceWorkerRegistration, key: Uint8Array<ArrayBuffer>) {
  for (let attempt = 1; ; attempt++) {
    try {
      return await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
    } catch (e) {
      if (attempt < 2) {
        await new Promise((r) => setTimeout(r, 1500));
        continue;
      }
      const err = e as DOMException;
      const ios = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.maxTouchPoints > 1 && /Mac/.test(navigator.userAgent));
      const service = err.name === "AbortError" || /push service|internal service/i.test(err.message);
      throw new Error(
        !service
          ? `The browser refused to subscribe. (${err.name}: ${err.message})`
          : ios
            ? "This iPhone couldn't register with Apple's push service. Try: turn off Low Power Mode, switch " +
              "between Wi-Fi and mobile data, make sure you're signed in to your Apple Account, then remove " +
              `AutoCare from the Home Screen and add it again. (${err.name}: ${err.message})`
            : "This browser couldn't reach its push service (for Chrome, that's Google's). It needs Google Play " +
              "services and a connection that doesn't block it: try without a VPN or ad-blocking DNS, or in Chrome " +
              `itself rather than another browser. (${err.name}: ${err.message})`,
      );
    }
  }
}

export async function enablePush(): Promise<PushState> {
  if (!supported()) return "unsupported";
  if ((await Notification.requestPermission()) !== "granted") return "denied";
  const { enabled, public_key } = await api<{ enabled: boolean; public_key: string | null }>("/me/vapid-public-key");
  if (!enabled || !public_key) throw new Error("Push notifications aren't set up on the server yet.");
  const reg = await registration();
  await navigator.serviceWorker.ready;
  const sub = (await reg.pushManager.getSubscription()) ?? (await subscribeOnce(reg, keyBytes(public_key)));
  const j = sub.toJSON();
  await api("/me/push-subscriptions", { method: "POST", body: { endpoint: j.endpoint, keys: j.keys } });
  return "on";
}

export async function disablePush(): Promise<PushState> {
  const reg = await navigator.serviceWorker.getRegistration("/");
  const sub = await reg?.pushManager.getSubscription();
  if (sub) {
    await api("/me/push-subscriptions", { method: "DELETE", body: { endpoint: sub.endpoint } }).catch(() => {});
    await sub.unsubscribe();
  }
  return "off";
}
