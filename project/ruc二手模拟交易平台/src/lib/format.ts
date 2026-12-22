import dayjs from 'dayjs';

export function formatPoints(n: number | null | undefined): string {
  return new Intl.NumberFormat('zh-CN').format(Number(n || 0));
}

export function formatNumber(n: number | null | undefined): string {
  return new Intl.NumberFormat('zh-CN').format(Number(n || 0));
}

export function formatCompact(n: number | null | undefined): string {
  const value = Number(n || 0);
  if (value >= 10000) return `${(value / 10000).toFixed(value >= 100000 ? 0 : 1)}万`;
  return formatNumber(value);
}

export function formatDate(iso: string | null | undefined, pattern = 'YYYY年M月D日'): string {
  if (!iso) return '—';
  const d = dayjs(iso);
  return d.isValid() ? d.format(pattern) : '—';
}

export function formatDateTime(iso: string | null | undefined): string {
  return formatDate(iso, 'M月D日 HH:mm');
}

export function timeAgo(iso: string | null | undefined): string {
  if (!iso) return '';
  const date = dayjs(iso);
  if (!date.isValid()) return '';
  const now = dayjs();
  const diffSeconds = now.diff(date, 'second');
  if (diffSeconds < 60) return '刚刚';
  if (diffSeconds < 3600) return `${Math.floor(diffSeconds / 60)} 分钟前`;
  if (diffSeconds < 86400) return `${Math.floor(diffSeconds / 3600)} 小时前`;
  if (diffSeconds < 172800) return '昨天';
  if (diffSeconds < 604800) return `${Math.floor(diffSeconds / 86400)} 天前`;
  if (date.year() === now.year()) return date.format('M月D日');
  return date.format('YYYY年M月D日');
}

export function getInitial(name: string | null | undefined): string {
  const s = (name || '拾').trim();
  if (!s) return '拾';
  return /^[a-zA-Z]/.test(s) ? s[0].toUpperCase() : s[0];
}

export function conditionText(condition: string): string {
  return condition || '—';
}

export function ratingWord(rating: number): string {
  if (rating >= 4.9) return '超赞';
  if (rating >= 4.5) return '很棒';
  if (rating >= 4) return '不错';
  if (rating >= 3) return '一般';
  return '需改进';
}

export function termText(degree: string, grade: string): string {
  return [degree, grade].filter(Boolean).join(' · ');
}

export function truncate(text: string, length: number): string {
  if (!text) return '';
  return text.length > length ? `${text.slice(0, length)}…` : text;
}

export function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}
