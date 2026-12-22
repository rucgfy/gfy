import { useEffect, useRef, useState } from 'react';

/**
 * A one-second clock for order deadlines.
 * `onExpire` fires once per target when the countdown reaches zero; the parent
 * can then re-fetch the order to pick up a server-side state transition.
 */
export function useCountdown(target: string | null | undefined, onExpire?: () => void) {
  const targetMs = target ? new Date(target).getTime() : null;
  const validTarget = typeof targetMs === 'number' && Number.isFinite(targetMs) ? targetMs : null;
  const [now, setNow] = useState<number>(() => Date.now());
  const onExpireRef = useRef(onExpire);
  const firedRef = useRef(false);

  useEffect(() => {
    onExpireRef.current = onExpire;
  }, [onExpire]);

  useEffect(() => {
    firedRef.current = false;
    setNow(Date.now());
    if (validTarget === null) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [validTarget]);

  const remainingMs = validTarget === null ? 0 : Math.max(0, validTarget - now);

  useEffect(() => {
    if (validTarget === null || firedRef.current) return;
    if (remainingMs <= 0) {
      firedRef.current = true;
      onExpireRef.current?.();
    }
  }, [remainingMs, validTarget]);

  return { remainingMs, expired: validTarget !== null && remainingMs <= 0, active: validTarget !== null };
}

/** `mm:ss` for the 15-minute payment window. */
export function formatPaymentCountdown(ms: number): string {
  const total = Math.max(0, Math.ceil(ms / 1000));
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  if (minutes >= 60) {
    const hours = Math.floor(minutes / 60);
    return `${hours}:${String(minutes % 60).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;
  }
  return `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;
}

/** Human-friendly remaining time for the 72-hour auto-confirm window. */
export function formatAutoConfirm(ms: number): string {
  const total = Math.max(0, Math.ceil(ms / 1000));
  const days = Math.floor(total / 86400);
  const hours = Math.floor((total % 86400) / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = total % 60;
  if (days > 0) return `${days} 天 ${hours} 小时`;
  if (hours > 0) return `${hours} 小时 ${minutes} 分`;
  return `${minutes} 分 ${String(seconds).padStart(2, '0')} 秒`;
}
