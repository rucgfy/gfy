import type { ReactNode } from 'react';
import {
  Armchair,
  ArrowLeft,
  Bike,
  BookOpen,
  Camera,
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  Coffee,
  Dumbbell,
  Gamepad2,
  Gift,
  Headphones,
  Lamp,
  Laptop,
  Music,
  Package,
  Palette,
  Plane,
  RefreshCw,
  Search,
  Shirt,
  Utensils,
  Watch,
  X,
} from 'lucide-react';
import { AVATAR_COLORS } from '@shared/constants';
import { cn } from '@/lib/cn';
import { formatNumber } from '@/lib/format';
import { Alert, Avatar, Button, Modal, Skeleton } from '@/components/ui';

/* -------------------------------------------------------------------------- */
/* Surfaces & small shared atoms                                              */
/* -------------------------------------------------------------------------- */

export const ADMIN_PANEL =
  'rounded-[24px] border border-line/80 bg-card shadow-[0_24px_64px_-46px_rgba(62,39,23,0.55)]';

/** Every table-sized action button keeps a comfortable 40px hit target. */
export const ACTION_BTN = 'min-h-10';

export function SafeImage({
  src,
  alt,
  className,
  fallback = '/images/placeholder.svg',
}: {
  src?: string | null;
  alt: string;
  className?: string;
  fallback?: string;
}) {
  return (
    <img
      src={src || fallback}
      alt={alt}
      loading="lazy"
      className={cn('shrink-0 bg-cream object-cover', className)}
      onError={(event) => {
        const img = event.currentTarget;
        if (!img.src.endsWith(fallback)) img.src = fallback;
      }}
    />
  );
}

export interface AvatarLike {
  id?: number;
  nickname?: string;
  name?: string;
  avatarColor?: string;
}

/** Avatar that also works for AdminUser rows (which do not expose avatarColor). */
export function AdminAvatar({
  user,
  size = 'md',
  className,
}: {
  user: AvatarLike;
  size?: 'xs' | 'sm' | 'md' | 'lg';
  className?: string;
}) {
  const idx = Math.abs(Number(user.id ?? 0)) % AVATAR_COLORS.length;
  const color = user.avatarColor || AVATAR_COLORS[idx];
  return (
    <Avatar
      user={{ nickname: user.nickname, name: user.name, avatarColor: color }}
      size={size}
      className={className}
    />
  );
}

const CATEGORY_GLYPHS: Record<string, typeof Package> = {
  BookOpen,
  Laptop,
  Bike,
  Lamp,
  Shirt,
  Dumbbell,
  Music,
  Package,
  Gift,
  Coffee,
  Camera,
  Headphones,
  Watch,
  Palette,
  Utensils,
  Plane,
  Gamepad2,
  Armchair,
};

export const CATEGORY_ICON_OPTIONS: { name: string; label: string }[] = [
  { name: 'BookOpen', label: '书籍' },
  { name: 'Laptop', label: '数码' },
  { name: 'Bike', label: '出行' },
  { name: 'Lamp', label: '宿舍' },
  { name: 'Shirt', label: '服饰' },
  { name: 'Dumbbell', label: '运动' },
  { name: 'Music', label: '兴趣' },
  { name: 'Package', label: '其他' },
  { name: 'Gift', label: '礼物' },
  { name: 'Coffee', label: '饮品' },
  { name: 'Camera', label: '摄影' },
  { name: 'Headphones', label: '耳机' },
  { name: 'Watch', label: '配饰' },
  { name: 'Palette', label: '艺术' },
  { name: 'Utensils', label: '餐厨' },
  { name: 'Plane', label: '旅行' },
  { name: 'Gamepad2', label: '游戏' },
  { name: 'Armchair', label: '家居' },
];

export function CategoryGlyph({
  icon,
  size = 18,
  strokeWidth = 1.8,
  className,
}: {
  icon: string;
  size?: number;
  strokeWidth?: number;
  className?: string;
}) {
  const Icon = CATEGORY_GLYPHS[icon] ?? Package;
  return <Icon size={size} strokeWidth={strokeWidth} className={className} aria-hidden />;
}

export function Toggle({
  checked,
  onChange,
  label,
  disabled,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  label: string;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        'relative inline-flex h-6 w-11 shrink-0 items-center rounded-full border transition-colors disabled:cursor-not-allowed disabled:opacity-50',
        checked ? 'border-crimson-600 bg-crimson-600' : 'border-line-strong bg-cream',
      )}
    >
      <span
        className={cn(
          'inline-block h-[18px] w-[18px] rounded-full bg-card shadow-[0_2px_6px_-2px_rgba(34,28,23,.4)] transition-transform',
          checked ? 'translate-x-[21px]' : 'translate-x-[3px]',
        )}
        aria-hidden
      />
    </button>
  );
}

export function DetailRow({
  label,
  children,
  className,
}: {
  label: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        'flex items-start justify-between gap-4 border-b border-line/55 py-2.5 text-[12.5px] last:border-b-0',
        className,
      )}
    >
      <span className="shrink-0 text-muted">{label}</span>
      <span className="min-w-0 break-words text-right text-ink-soft">{children}</span>
    </div>
  );
}

export function CharCounter({ value, max }: { value: string; max: number }) {
  const length = value.length;
  return (
    <div
      className={cn(
        'mt-1.5 text-right text-[10.5px] tabular-nums',
        length > max ? 'text-crimson-700' : 'text-muted',
      )}
      aria-live="polite"
    >
      {length} / {max}
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Page header                                                                */
/* -------------------------------------------------------------------------- */

export function AdminPageHeader({
  eyebrow,
  title,
  description,
  actions,
  meta,
}: {
  eyebrow: string;
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  meta?: ReactNode;
}) {
  return (
    <header className="mb-6 flex flex-col gap-5 sm:mb-8 lg:flex-row lg:items-end lg:justify-between">
      <div className="min-w-0">
        <div className="mb-3 flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-line-strong/70 bg-card/80 px-2.5 py-1 text-[9.5px] font-bold uppercase tracking-[0.18em] text-ink-soft">
            <span className="h-1.5 w-1.5 rounded-full bg-crimson-600" aria-hidden />
            Admin Console
          </span>
          <span className="text-[10.5px] font-semibold uppercase tracking-[0.18em] text-muted">
            {eyebrow}
          </span>
        </div>
        <h1 className="font-serif text-[28px] font-bold leading-[1.18] tracking-[-0.01em] text-ink sm:text-[34px]">
          {title}
        </h1>
        {description ? (
          <p className="mt-2.5 max-w-2xl text-[13px] leading-relaxed text-muted sm:text-[13.5px]">
            {description}
          </p>
        ) : null}
      </div>
      {actions || meta ? (
        <div className="flex shrink-0 flex-col gap-2.5 sm:flex-row sm:items-center lg:flex-col lg:items-end xl:flex-row">
          {meta}
          {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
        </div>
      ) : null}
    </header>
  );
}

/* -------------------------------------------------------------------------- */
/* Panel                                                                      */
/* -------------------------------------------------------------------------- */

export function Panel({
  title,
  subtitle,
  actions,
  children,
  className,
  bodyClassName,
  flush = false,
  id,
}: {
  title?: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
  bodyClassName?: string;
  flush?: boolean;
  id?: string;
}) {
  return (
    <section id={id} className={cn(ADMIN_PANEL, className)}>
      {title || actions ? (
        <header className="flex flex-wrap items-start justify-between gap-3 px-5 pb-1 pt-5 sm:px-6 sm:pt-6">
          <div className="min-w-0">
            {title ? (
              <h2 className="font-serif text-[18px] font-bold leading-snug text-ink">{title}</h2>
            ) : null}
            {subtitle ? (
              <p className="mt-1 text-[12px] leading-relaxed text-muted">{subtitle}</p>
            ) : null}
          </div>
          {actions ? <div className="flex shrink-0 items-center gap-2">{actions}</div> : null}
        </header>
      ) : null}
      <div
        className={cn(
          flush ? '' : 'px-5 pb-5 pt-4 sm:px-6 sm:pb-6',
          !title && !actions && !flush ? 'pt-5 sm:pt-6' : '',
          bodyClassName,
        )}
      >
        {children}
      </div>
    </section>
  );
}

/* -------------------------------------------------------------------------- */
/* Compact empty state                                                        */
/* -------------------------------------------------------------------------- */

export function QuietEmpty({
  icon,
  title,
  description,
  action,
  className,
}: {
  icon?: ReactNode;
  title: string;
  description?: ReactNode;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        'flex flex-col items-center justify-center rounded-[20px] border border-dashed border-line-strong/80 bg-cream/40 px-5 py-10 text-center',
        className,
      )}
    >
      {icon ? (
        <div className="mb-3 grid h-11 w-11 place-items-center rounded-2xl bg-card text-crimson-600 shadow-[0_10px_24px_-18px_rgba(62,39,23,.5)]">
          {icon}
        </div>
      ) : null}
      <h3 className="font-serif text-[16px] font-bold text-ink">{title}</h3>
      {description ? (
        <p className="mt-1.5 max-w-sm text-[12px] leading-relaxed text-muted">{description}</p>
      ) : null}
      {action ? <div className="mt-4">{action}</div> : null}
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Error state                                                                */
/* -------------------------------------------------------------------------- */

export function ErrorState({
  message,
  onRetry,
  title = '数据加载失败',
  className,
}: {
  message: string;
  onRetry: () => void;
  title?: string;
  className?: string;
}) {
  return (
    <div
      className={cn(
        'flex flex-col items-center justify-center rounded-[24px] border border-dashed border-crimson-200 bg-crimson-50/40 px-6 py-14 text-center',
        className,
      )}
      role="alert"
    >
      <div className="mb-4 grid h-14 w-14 place-items-center rounded-2xl bg-card text-crimson-600 shadow-[0_10px_24px_-18px_rgba(62,39,23,.5)]">
        <CircleAlert size={24} />
      </div>
      <h3 className="font-serif text-lg font-bold text-ink">{title}</h3>
      <p className="mt-2 max-w-md text-sm leading-relaxed text-muted">{message}</p>
      <Button
        variant="secondary"
        icon={<RefreshCw size={14} />}
        onClick={onRetry}
        className="mt-5 min-h-10"
      >
        重新加载
      </Button>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Search box                                                                 */
/* -------------------------------------------------------------------------- */

export function SearchBox({
  value,
  onChange,
  onSubmit,
  onClear,
  placeholder = '搜索…',
  label,
  className,
}: {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  onClear?: () => void;
  placeholder?: string;
  label?: string;
  className?: string;
}) {
  return (
    <form
      role="search"
      className={cn('relative w-full sm:w-[286px]', className)}
      onSubmit={(event) => {
        event.preventDefault();
        onSubmit();
      }}
    >
      <Search
        size={15}
        className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-muted"
        aria-hidden
      />
      <input
        type="text"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        placeholder={placeholder}
        aria-label={label ?? placeholder}
        enterKeyHint="search"
        autoComplete="off"
        className="h-11 w-full rounded-full border border-line bg-cream/65 pl-10 pr-[102px] text-[13px] text-ink transition placeholder:text-muted/80 focus:border-crimson-600 focus:bg-card"
      />
      {value ? (
        <button
          type="button"
          aria-label="清空搜索"
          onClick={() => {
            onChange('');
            onClear?.();
          }}
          className="absolute right-[52px] top-1/2 grid h-10 w-10 -translate-y-1/2 place-items-center rounded-full text-muted transition hover:bg-ink/5 hover:text-ink"
        >
          <X size={14} aria-hidden />
        </button>
      ) : null}
      <button
        type="submit"
        className="absolute right-0.5 top-1/2 inline-flex h-10 -translate-y-1/2 items-center gap-1 rounded-full bg-ink px-3.5 text-[11.5px] font-semibold tracking-wide text-cream transition hover:bg-[#332a22]"
      >
        搜索
      </button>
    </form>
  );
}

/* -------------------------------------------------------------------------- */
/* Data table (desktop table + mobile cards)                                  */
/* -------------------------------------------------------------------------- */

export type MobileRole = 'title' | 'badge' | 'actions' | 'detail' | 'stack' | 'hidden';

export interface AdminTableColumn<T> {
  key: string;
  header: ReactNode;
  cell: (row: T) => ReactNode;
  thClassName?: string;
  tdClassName?: string;
  /** Mobile card role. Defaults to `detail`. */
  mobile?: MobileRole;
  mobileLabel?: string;
}

export function DataTable<T>({
  columns,
  rows,
  rowKey,
  loading = false,
  skeletonRows = 5,
  empty,
  minWidthClass = 'min-w-[780px]',
  className,
}: {
  columns: AdminTableColumn<T>[];
  rows: T[];
  rowKey: (row: T) => string | number;
  loading?: boolean;
  skeletonRows?: number;
  empty?: ReactNode;
  minWidthClass?: string;
  className?: string;
}) {
  if (loading) return <TableSkeleton rows={skeletonRows} />;
  if (rows.length === 0) return <>{empty ?? null}</>;

  const titleCols = columns.filter((col) => col.mobile === 'title');
  const badgeCols = columns.filter((col) => col.mobile === 'badge');
  const detailCols = columns.filter((col) => col.mobile === 'detail' || !col.mobile);
  const stackCols = columns.filter((col) => col.mobile === 'stack');
  const actionCols = columns.filter((col) => col.mobile === 'actions');

  return (
    <div className={className}>
      {/* Desktop */}
      <div className="hidden md:block">
        <div className="overflow-x-auto pb-1">
          <table className={cn('w-full border-separate border-spacing-0 text-left align-middle', minWidthClass)}>
            <thead>
              <tr>
                {columns.map((col) => (
                  <th
                    key={col.key}
                    scope="col"
                    className={cn(
                      'border-b border-line/80 px-3 pb-2.5 text-[10.5px] font-semibold uppercase tracking-[0.13em] text-muted first:pl-2 last:pr-2',
                      col.thClassName,
                    )}
                  >
                    {col.header}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="[&>tr:last-child>td]:border-b-0">
              {rows.map((row) => (
                <tr key={rowKey(row)} className="group transition-colors hover:bg-cream/60">
                  {columns.map((col) => (
                    <td
                      key={col.key}
                      className={cn(
                        'border-b border-line/55 px-3 py-3.5 align-middle text-[13px] text-ink-soft first:pl-2 last:pr-2',
                        col.tdClassName,
                      )}
                    >
                      {col.cell(row)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Mobile */}
      <div className="space-y-3 md:hidden">
        {rows.map((row) => (
          <article
            key={rowKey(row)}
            className="rounded-[20px] border border-line/80 bg-cream/40 p-4"
          >
            {titleCols.length > 0 || badgeCols.length > 0 ? (
              <div className="flex items-start gap-3">
                <div className="min-w-0 flex-1 space-y-1">
                  {titleCols.map((col) => (
                    <div key={col.key}>{col.cell(row)}</div>
                  ))}
                </div>
                {badgeCols.length > 0 ? (
                  <div className="flex shrink-0 flex-wrap items-center justify-end gap-1.5">
                    {badgeCols.map((col) => (
                      <div key={col.key}>{col.cell(row)}</div>
                    ))}
                  </div>
                ) : null}
              </div>
            ) : null}

            {detailCols.length > 0 ? (
              <dl
                className={cn(
                  'space-y-2',
                  titleCols.length > 0 || badgeCols.length > 0
                    ? 'mt-3 border-t border-line/60 pt-3'
                    : '',
                )}
              >
                {detailCols.map((col) => (
                  <div key={col.key} className="flex items-start justify-between gap-4 text-[12.5px]">
                    <dt className="shrink-0 text-muted">{col.mobileLabel ?? col.key}</dt>
                    <dd className="min-w-0 text-right text-ink-soft">{col.cell(row)}</dd>
                  </div>
                ))}
              </dl>
            ) : null}

            {stackCols.length > 0 ? (
              <div className="mt-3 space-y-2.5 border-t border-line/60 pt-3">
                {stackCols.map((col) => (
                  <div key={col.key}>
                    <div className="mb-1 text-[10px] font-medium uppercase tracking-[0.12em] text-muted">
                      {col.mobileLabel ?? col.key}
                    </div>
                    <div className="break-words text-[12.5px] leading-relaxed text-ink-soft">
                      {col.cell(row)}
                    </div>
                  </div>
                ))}
              </div>
            ) : null}

            {actionCols.length > 0 ? (
              <div className="mt-3.5 flex flex-wrap gap-2 border-t border-line/60 pt-3.5">
                {actionCols.map((col) => (
                  <div key={col.key} className="flex flex-wrap gap-2">
                    {col.cell(row)}
                  </div>
                ))}
              </div>
            ) : null}
          </article>
        ))}
      </div>
    </div>
  );
}

function TableSkeleton({ rows }: { rows: number }) {
  return (
    <div aria-busy="true" aria-label="正在加载列表">
      <div className="hidden space-y-0 md:block">
        {Array.from({ length: rows }).map((_, index) => (
          <div
            key={index}
            className="flex items-center gap-5 border-b border-line/50 px-2 py-4 last:border-b-0"
          >
            <Skeleton className="h-11 w-11 shrink-0 rounded-xl" />
            <div className="flex-1 space-y-2">
              <Skeleton className="h-3 w-[42%]" />
              <Skeleton className="h-2.5 w-[24%]" />
            </div>
            <Skeleton className="h-3 w-14" />
            <Skeleton className="h-3 w-20" />
            <Skeleton className="h-6 w-16 rounded-full" />
            <Skeleton className="h-9 w-20 rounded-full" />
          </div>
        ))}
      </div>
      <div className="space-y-3 md:hidden">
        {Array.from({ length: Math.min(rows, 3) }).map((_, index) => (
          <div key={index} className="rounded-[20px] border border-line/80 bg-cream/40 p-4">
            <div className="flex items-start gap-3">
              <Skeleton className="h-11 w-11 shrink-0 rounded-xl" />
              <div className="flex-1 space-y-2">
                <Skeleton className="h-3 w-3/4" />
                <Skeleton className="h-2.5 w-1/2" />
              </div>
              <Skeleton className="h-6 w-14 rounded-full" />
            </div>
            <div className="mt-3 space-y-2 border-t border-line/60 pt-3">
              <Skeleton className="h-2.5 w-full" />
              <Skeleton className="h-2.5 w-2/3" />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Pagination                                                                 */
/* -------------------------------------------------------------------------- */

type PageItem = number | 'gap-start' | 'gap-end';

function buildPageItems(current: number, total: number): PageItem[] {
  if (total <= 7) return Array.from({ length: total }, (_, index) => index + 1);
  if (current <= 4) return [1, 2, 3, 4, 5, 'gap-end', total];
  if (current >= total - 3) return [1, 'gap-start', total - 4, total - 3, total - 2, total - 1, total];
  return [1, 'gap-start', current - 1, current, current + 1, 'gap-end', total];
}

function scrollToTop(): void {
  const reduce =
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  window.scrollTo({ top: 0, behavior: reduce ? 'auto' : 'smooth' });
}

export function Pagination({
  page,
  pageSize,
  total,
  onChange,
  unit = '条',
  className,
}: {
  page: number;
  pageSize: number;
  total: number;
  onChange: (page: number) => void;
  unit?: string;
  className?: string;
}) {
  if (total <= 0) return null;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const safePage = Math.min(Math.max(1, page), totalPages);
  const from = (safePage - 1) * pageSize + 1;
  const to = Math.min(total, safePage * pageSize);
  const items = buildPageItems(safePage, totalPages);

  const go = (next: number) => {
    if (next < 1 || next > totalPages || next === safePage) return;
    onChange(next);
    scrollToTop();
  };

  const baseBtn =
    'inline-flex h-10 w-10 items-center justify-center rounded-xl border text-[12.5px] font-medium tabular-nums transition disabled:cursor-not-allowed disabled:opacity-35';

  return (
    <div
      className={cn(
        'flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between',
        className,
      )}
    >
      <p className="text-[11.5px] tabular-nums text-muted">
        共 <span className="font-semibold text-ink-soft">{formatNumber(total)}</span> {unit}
        <span className="mx-1.5 text-line-strong">/</span>
        第 {from}–{to} 条
      </p>
      {totalPages > 1 ? (
        <nav className="flex items-center gap-1.5" aria-label="分页">
          <button
            type="button"
            onClick={() => go(safePage - 1)}
            disabled={safePage <= 1}
            aria-label="上一页"
            className={cn(baseBtn, 'border-line bg-card text-ink-soft hover:border-line-strong hover:text-ink')}
          >
            <ChevronLeft size={16} aria-hidden />
          </button>
          <div className="hidden items-center gap-1 sm:flex">
            {items.map((item) =>
              typeof item === 'number' ? (
                <button
                  key={item}
                  type="button"
                  onClick={() => go(item)}
                  aria-label={`第 ${item} 页`}
                  aria-current={item === safePage ? 'page' : undefined}
                  className={cn(
                    baseBtn,
                    item === safePage
                      ? 'border-ink bg-ink text-cream shadow-[0_10px_20px_-14px_rgba(34,28,23,.9)]'
                      : 'border-transparent text-ink-soft hover:border-line hover:bg-card hover:text-ink',
                  )}
                >
                  {item}
                </button>
              ) : (
                <span
                  key={item}
                  className="inline-flex h-10 w-7 items-center justify-center text-[12px] text-muted"
                  aria-hidden
                >
                  …
                </span>
              ),
            )}
          </div>
          <span className="px-2 text-[11.5px] tabular-nums text-muted sm:hidden">
            {safePage} / {totalPages}
          </span>
          <button
            type="button"
            onClick={() => go(safePage + 1)}
            disabled={safePage >= totalPages}
            aria-label="下一页"
            className={cn(baseBtn, 'border-line bg-card text-ink-soft hover:border-line-strong hover:text-ink')}
          >
            <ChevronRight size={16} aria-hidden />
          </button>
        </nav>
      ) : null}
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Confirmation dialog                                                        */
/* -------------------------------------------------------------------------- */

export function ConfirmModal({
  open,
  onClose,
  onConfirm,
  title,
  description,
  children,
  confirmLabel = '确认',
  cancelLabel = '取消',
  tone = 'primary',
  loading = false,
  error,
}: {
  open: boolean;
  onClose: () => void;
  onConfirm: () => void;
  title: ReactNode;
  description?: ReactNode;
  children?: ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  tone?: 'primary' | 'danger' | 'success' | 'dark';
  loading?: boolean;
  error?: string | null;
}) {
  return (
    <Modal
      open={open}
      onClose={() => {
        if (!loading) onClose();
      }}
      title={title}
      description={description}
      size="sm"
      footer={
        <>
          <Button
            variant="secondary"
            className="min-h-10 flex-1 sm:flex-none"
            onClick={onClose}
            disabled={loading}
          >
            {cancelLabel}
          </Button>
          <Button
            variant={tone}
            className="min-h-10 flex-1 sm:flex-none"
            loading={loading}
            onClick={onConfirm}
          >
            {confirmLabel}
          </Button>
        </>
      }
    >
      <div className="space-y-3 pb-1 text-[13px] leading-relaxed text-ink-soft">
        {children}
        {error ? <Alert tone="error">{error}</Alert> : null}
      </div>
    </Modal>
  );
}

/* -------------------------------------------------------------------------- */
/* Misc                                                                       */
/* -------------------------------------------------------------------------- */

/** A back link used in nested detail screens (kept for consistency). */
export function BackLink({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="inline-flex items-center gap-1.5 rounded-full py-1 text-[12px] font-medium text-muted transition hover:text-ink"
    >
      <ArrowLeft size={14} aria-hidden />
      {label}
    </button>
  );
}
