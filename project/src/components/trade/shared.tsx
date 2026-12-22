import type { ReactNode } from 'react';
import { RefreshCw, WifiOff } from 'lucide-react';
import { Button, EmptyState } from '@/components/ui';
import { cn } from '@/lib/cn';

/* -------------------------------------------------------------------------- */
/* Images                                                                     */
/* -------------------------------------------------------------------------- */

export function SafeImage({
  src,
  alt,
  className,
  loading = 'lazy',
}: {
  src?: string | null;
  alt: string;
  className?: string;
  loading?: 'lazy' | 'eager';
}) {
  return (
    <img
      src={src || '/images/placeholder.svg'}
      alt={alt}
      loading={loading}
      className={className}
      onError={(event) => {
        const target = event.currentTarget;
        if (!target.src.endsWith('/images/placeholder.svg')) target.src = '/images/placeholder.svg';
      }}
    />
  );
}

/* -------------------------------------------------------------------------- */
/* Page heading (used inside MeLayout's content column)                       */
/* -------------------------------------------------------------------------- */

export function TradePageHeading({
  eyebrow,
  title,
  description,
  aside,
}: {
  eyebrow: ReactNode;
  title: ReactNode;
  description?: ReactNode;
  aside?: ReactNode;
}) {
  return (
    <header className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
      <div className="min-w-0">
        <p className="eyebrow mb-2.5">{eyebrow}</p>
        <h1 className="text-balance font-serif text-[27px] font-bold leading-[1.22] tracking-tight text-ink sm:text-[34px]">
          {title}
        </h1>
        {description ? (
          <p className="mt-2.5 max-w-2xl text-[13px] leading-relaxed text-muted sm:text-sm">{description}</p>
        ) : null}
      </div>
      {aside ? <div className="flex shrink-0 flex-wrap items-center gap-2">{aside}</div> : null}
    </header>
  );
}

/* -------------------------------------------------------------------------- */
/* Filter chips (status, with counts)                                         */
/* -------------------------------------------------------------------------- */

export interface FilterChipItem {
  value: string;
  label: string;
  count?: number;
}

export function FilterChips({
  items,
  value,
  onChange,
  label,
  disabled = false,
  className,
}: {
  items: FilterChipItem[];
  value: string;
  onChange: (value: string) => void;
  label: string;
  disabled?: boolean;
  className?: string;
}) {
  return (
    <div
      className={cn('-mx-1 flex flex-wrap items-center gap-1.5 px-1 py-1', className)}
      role="group"
      aria-label={label}
    >
      {items.map((item) => {
        const active = item.value === value;
        return (
          <button
            key={item.value}
            type="button"
            aria-pressed={active}
            disabled={disabled}
            onClick={() => {
              if (!active) onChange(item.value);
            }}
            className={cn(
              'inline-flex h-10 shrink-0 items-center gap-1.5 rounded-full border px-3.5 text-[12.5px] font-medium transition-all disabled:opacity-60',
              active
                ? 'border-crimson-600 bg-crimson-600 text-cream shadow-[0_12px_22px_-16px_rgba(126,21,35,.95)]'
                : 'border-line bg-card/70 text-ink-soft hover:border-line-strong hover:bg-card hover:text-ink',
            )}
          >
            <span>{item.label}</span>
            {typeof item.count === 'number' ? (
              <span
                className={cn(
                  'rounded-full px-1.5 py-0.5 text-[10px] font-semibold leading-none tabular-nums',
                  active ? 'bg-cream/15 text-cream/85' : 'bg-ink/[0.055] text-muted',
                )}
              >
                {item.count}
              </span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Small utilities                                                            */
/* -------------------------------------------------------------------------- */

export function RefreshButton({
  onClick,
  loading = false,
  label = '刷新',
  className,
}: {
  onClick: () => void;
  loading?: boolean;
  label?: string;
  className?: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={loading}
      aria-label={label}
      title={label}
      className={cn(
        'grid h-10 w-10 shrink-0 place-items-center rounded-full border border-line bg-card/70 text-ink-soft transition hover:border-line-strong hover:bg-card hover:text-ink disabled:opacity-60',
        className,
      )}
    >
      <RefreshCw size={15} className={loading ? 'animate-spin' : ''} aria-hidden />
    </button>
  );
}

export function TradeErrorState({
  title = '内容暂时没有加载出来',
  description,
  onRetry,
}: {
  title?: string;
  description?: ReactNode;
  onRetry: () => void;
}) {
  return (
    <EmptyState
      icon={<WifiOff size={22} />}
      title={title}
      description={description ?? '可能是网络开了个小差。稍等片刻，再试一次就好。'}
      action={
        <Button variant="primary" onClick={onRetry} icon={<RefreshCw size={15} />}>
          重新加载
        </Button>
      }
    />
  );
}

/** A row of label + value used inside summary cards. */
export function MetaRow({
  label,
  children,
  emphasis = false,
  className,
}: {
  label: ReactNode;
  children: ReactNode;
  emphasis?: boolean;
  className?: string;
}) {
  return (
    <div className={cn('flex items-baseline justify-between gap-4 text-[13px]', className)}>
      <span className={cn('shrink-0 text-muted', emphasis && 'text-ink-soft')}>{label}</span>
      <span className={cn('min-w-0 text-right tabular-nums', emphasis ? 'font-semibold text-ink' : 'text-ink-soft')}>
        {children}
      </span>
    </div>
  );
}
