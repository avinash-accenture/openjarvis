// Turning notifications on and off for this device (Web Push).
import { apiFetch } from './api';

export interface NotificationDevice {
  id: string;
  name: string;
  service: string;
  added: string;
  last_sent: string;
  last_error: string;
}

export interface NotificationOverview {
  public_key: string;
  problem: string;
  devices: NotificationDevice[];
  this_device: boolean;
  settings: { enabled: boolean; approvals: boolean; briefing: boolean; details: boolean };
}

export const isIos = (): boolean =>
  /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);

export const isHomeScreenApp = (): boolean =>
  window.matchMedia?.('(display-mode: standalone)').matches ||
  window.matchMedia?.('(display-mode: fullscreen)').matches ||
  (navigator as unknown as { standalone?: boolean }).standalone === true;

/** Why this device can't get notifications, or '' when it can. */
export function unsupportedReason(): string {
  if (!window.isSecureContext) return 'Open SHIELD through its https://…ts.net address to use notifications.';
  if (isIos() && !isHomeScreenApp()) {
    return 'On iPhone, notifications work only in the Home Screen app: in Safari tap Share › Add to Home Screen, open SHIELD from that icon, and come back here.';
  }
  if (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window)) {
    return 'This browser can’t receive notifications.';
  }
  return '';
}

export function keyBytes(base64url: string): Uint8Array {
  const padded = (base64url + '='.repeat((4 - (base64url.length % 4)) % 4)).replace(/-/g, '+').replace(/_/g, '/');
  const raw = atob(padded);
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = `${res.status}`;
    try {
      detail = (await res.json()).detail || detail;
    } catch {}
    throw new Error(detail);
  }
  return res.json();
}

async function currentSubscription(): Promise<PushSubscription | null> {
  if (!('serviceWorker' in navigator)) return null;
  const reg = await navigator.serviceWorker.getRegistration();
  return reg ? reg.pushManager.getSubscription() : null;
}

export async function overview(): Promise<NotificationOverview> {
  const sub = await currentSubscription().catch(() => null);
  const query = sub ? `?endpoint=${encodeURIComponent(sub.endpoint)}` : '';
  return json(await apiFetch(`/api/notifications${query}`));
}

export function deviceName(): string {
  const ua = navigator.userAgent;
  if (/iPhone/.test(ua)) return 'iPhone';
  if (/iPad/.test(ua) || isIos()) return 'iPad';
  if (/Android/.test(ua)) return 'Android';
  if (/Mac/.test(ua)) return 'Mac';
  return 'This device';
}

/** Ask for permission (must follow a tap), subscribe, tell SHIELD. */
export async function turnOn(publicKey: string): Promise<void> {
  const permission = await Notification.requestPermission();
  if (permission !== 'granted') {
    throw new Error('Notifications are blocked for SHIELD. Allow them in iPhone Settings › Notifications › SHIELD, then try again.');
  }
  const reg = await navigator.serviceWorker.ready;
  let sub = await reg.pushManager.getSubscription();
  if (!sub) {
    sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(publicKey) as BufferSource });
  }
  await json(
    await apiFetch('/api/notifications/devices', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ subscription: sub.toJSON(), name: deviceName() }),
    }),
  );
}

export async function turnOff(): Promise<void> {
  const sub = await currentSubscription();
  if (!sub) return;
  await json(
    await apiFetch('/api/notifications/devices/remove', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ endpoint: sub.endpoint }),
    }),
  );
  await sub.unsubscribe();
}

export async function sendTest(): Promise<{ results: Array<{ name: string; ok: boolean; error: string }> }> {
  return json(await apiFetch('/api/notifications/test', { method: 'POST' }));
}
