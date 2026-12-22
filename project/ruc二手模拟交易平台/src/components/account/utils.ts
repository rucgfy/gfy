import type { SyntheticEvent } from 'react';
import { formatPoints } from '@/lib/format';

/** localStorage key used only for remembering the login id (never the password). */
export const REMEMBER_LOGIN_KEY = 'shiji:remember-login-id';

/**
 * Accept only same-site relative paths as post-login destinations.
 * Rejects protocol-relative (`//evil.com`), absolute URLs, backslash tricks and auth loops.
 */
export function safeRedirect(raw: string | null | undefined): string | null {
  if (!raw) return null;
  const value = raw.trim();
  if (!value.startsWith('/') || value.startsWith('//')) return null;
  if (value.includes('\\') || /[\u0000-\u001f]/.test(value)) return null;
  if (value === '/login' || value.startsWith('/login?') || value === '/register' || value.startsWith('/register?')) {
    return null;
  }
  return value;
}

/** Time-of-day greeting used across the account area. */
export function greetingForNow(now: Date = new Date()): string {
  const hour = now.getHours();
  if (hour >= 5 && hour < 12) return '早上好';
  if (hour >= 12 && hour < 18) return '下午好';
  return '晚上好';
}

const WEEKDAYS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'] as const;

export function weekdayLabel(date: Date): string {
  return WEEKDAYS[date.getDay()] ?? '';
}

/** Friendly budget label for wanted posts. */
export function wantedBudgetText(min: number | null, max: number | null): string {
  if (min === null && max === null) return '预算面议';
  if (min !== null && max !== null) {
    return min === max ? `${formatPoints(min)} 积分` : `${formatPoints(min)}–${formatPoints(max)} 积分`;
  }
  if (min !== null) return `${formatPoints(min)} 积分起`;
  return `不超过 ${formatPoints(max ?? 0)} 积分`;
}

/** <img onError> helper: fall back once to the bundled placeholder. */
export function fallbackToPlaceholder(event: SyntheticEvent<HTMLImageElement>): void {
  const img = event.currentTarget;
  if (!img.src.endsWith('/images/placeholder.svg')) {
    img.src = '/images/placeholder.svg';
  }
}
