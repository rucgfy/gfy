import {
  forwardRef,
  useEffect,
  useId,
  useRef,
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from 'react';
import { createPortal } from 'react-dom';
import {
  BadgeCheck,
  CheckCircle2,
  CircleAlert,
  Info,
  LoaderCircle,
  Star,
  TriangleAlert,
  X,
} from 'lucide-react';
import type { ListingStatus, OfferStatus, OrderStatus, WantedStatus } from '@shared/constants';
import {
  LISTING_STATUS_LABELS,
  OFFER_STATUS_LABELS,
  ORDER_STATUS_LABELS,
  WANTED_STATUS_LABELS,
} from '@shared/constants';
import { cn } from '@/lib/cn';
import { formatPoints, getInitial } from '@/lib/format';

/* -------------------------------------------------------------------------- */
/* Button                                                                     */
/* -------------------------------------------------------------------------- */

type ButtonVariant = 'primary' | 'dark' | 'secondary' | 'ghost' | 'outline' | 'soft' | 'danger' | 'success';
type ButtonSize = 'sm' | 'md' | 'lg' | 'icon';

const BUTTON_VARIANTS: Record<ButtonVariant, string> = {
  primary: 'btn-primary',
  dark: 'btn-dark',
  secondary: 'btn-secondary',
  ghost: 'btn-ghost',
  outline: 'btn-outline',
  soft: 'btn-soft',
  danger: 'btn-danger',
  success: 'btn-success',
};

const BUTTON_SIZES: Record<ButtonSize, string> = {
  sm: 'btn-sm',
  md: '',
  lg: 'btn-lg',
  icon: 'btn-icon',
};

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
  icon?: ReactNode;
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = 'primary', size = 'md', loading = false, icon, children, className, type = 'button', disabled, ...rest },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      className={cn('btn', BUTTON_VARIANTS[variant], BUTTON_SIZES[size], className)}
      disabled={disabled || loading}
      {...rest}
    >
      {loading ? <LoaderCircle size={16} className="animate-spin" aria-hidden /> : icon}
      {children}
    </button>
  );
});

/* -------------------------------------------------------------------------- */
/* Badge & status pills                                                       */
/* -------------------------------------------------------------------------- */

type BadgeTone = 'neutral' | 'red' | 'green' | 'gold' | 'blue' | 'dark' | 'outline';

const BADGE_TONES: Record<BadgeTone, string> = {
  neutral: 'bg-[#f0ebe2] text-ink-soft border-transparent',
  red: 'bg-crimson-50 text-crimson-700 border-crimson-100',
  green: 'bg-sage-soft text-sage border-transparent',
  gold: 'bg-gold-soft text-[#80602e] border-transparent',
  blue: 'bg-sky-soft text-sky border-transparent',
  dark: 'bg-ink text-cream border-transparent',
  outline: 'bg-transparent text-ink-soft border-line-strong',
};

export function Badge({
  tone = 'neutral',
  children,
  className,
}: {
  tone?: BadgeTone;
  children: ReactNode;
  className?: string;
}) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-medium leading-none tracking-wide',
        BADGE_TONES[tone],
        className,
      )}
    >
      {children}
    </span>
  );
}

const LISTING_TONES: Record<ListingStatus, BadgeTone> = {
  draft: 'neutral',
  pending: 'gold',
  active: 'green',
  reserved: 'blue',
  sold: 'dark',
  off_shelf: 'neutral',
  rejected: 'red',
};

export function ListingStatusBadge({ status, className }: { status: ListingStatus; className?: string }) {
  return (
    <Badge tone={LISTING_TONES[status] ?? 'neutral'} className={className}>
      {LISTING_STATUS_LABELS[status] ?? status}
    </Badge>
  );
}

const ORDER_TONES: Record<OrderStatus, BadgeTone> = {
  pending_payment: 'gold',
  pending_handover: 'blue',
  pending_confirm: 'red',
  completed: 'green',
  cancelled: 'neutral',
  refunded: 'neutral',
  disputed: 'red',
};

export function OrderStatusBadge({ status, className }: { status: OrderStatus; className?: string }) {
  return (
    <Badge tone={ORDER_TONES[status] ?? 'neutral'} className={className}>
      {ORDER_STATUS_LABELS[status] ?? status}
    </Badge>
  );
}

const OFFER_TONES: Record<OfferStatus, BadgeTone> = {
  pending: 'gold',
  accepted: 'green',
  rejected: 'neutral',
  withdrawn: 'neutral',
  expired: 'neutral',
};

export function OfferStatusBadge({ status, className }: { status: OfferStatus; className?: string }) {
  return (
    <Badge tone={OFFER_TONES[status] ?? 'neutral'} className={className}>
      {OFFER_STATUS_LABELS[status] ?? status}
    </Badge>
  );
}

const WANTED_TONES: Record<WantedStatus, BadgeTone> = {
  open: 'green',
  fulfilled: 'blue',
  closed: 'neutral',
};

export function WantedStatusBadge({ status, className }: { status: WantedStatus; className?: string }) {
  return (
    <Badge tone={WANTED_TONES[status] ?? 'neutral'} className={className}>
      {WANTED_STATUS_LABELS[status] ?? status}
    </Badge>
  );
}

/* -------------------------------------------------------------------------- */
/* Form primitives                                                            */
/* -------------------------------------------------------------------------- */

export function Field({
  label,
  htmlFor,
  required,
  hint,
  error,
  className,
  children,
}: {
  label?: ReactNode;
  htmlFor?: string;
  required?: boolean;
  hint?: ReactNode;
  error?: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div className={cn('w-full', className)}>
      {label ? (
        <label htmlFor={htmlFor} className="field-label">
          {label}
          {required ? <span className="text-crimson-600">*</span> : null}
        </label>
      ) : null}
      {children}
      {error ? <p className="field-error">{error}</p> : hint ? <p className="field-hint">{hint}</p> : null}
    </div>
  );
}

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(function Input(
  { className, ...props },
  ref,
) {
  return <input ref={ref} className={cn('input', className)} {...props} />;
});

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaHTMLAttributes<HTMLTextAreaElement>>(function Textarea(
  { className, ...props },
  ref,
) {
  return <textarea ref={ref} className={cn('textarea', className)} {...props} />;
});

export const Select = forwardRef<HTMLSelectElement, SelectHTMLAttributes<HTMLSelectElement>>(function Select(
  { className, children, ...props },
  ref,
) {
  return (
    <select ref={ref} className={cn('select', className)} {...props}>
      {children}
    </select>
  );
});

/* -------------------------------------------------------------------------- */
/* Modal                                                                      */
/* -------------------------------------------------------------------------- */

type ModalSize = 'sm' | 'md' | 'lg' | 'xl';

const MODAL_WIDTHS: Record<ModalSize, string> = {
  sm: 'max-w-[420px]',
  md: 'max-w-[540px]',
  lg: 'max-w-[720px]',
  xl: 'max-w-[920px]',
};

export interface ModalProps {
  open: boolean;
  onClose: () => void;
  title?: ReactNode;
  description?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  size?: ModalSize;
  hideClose?: boolean;
  className?: string;
}

export function Modal({ open, onClose, title, description, children, footer, size = 'md', hideClose, className }: ModalProps) {
  const panelRef = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const previousFocus = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!open) return;
    previousFocus.current = document.activeElement as HTMLElement | null;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        onClose();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    const timer = window.setTimeout(() => {
      if (panelRef.current) {
        const focusable = panelRef.current.querySelector<HTMLElement>(
          'button:not([disabled]), [href], input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])',
        );
        focusable?.focus();
      }
    }, 40);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      window.clearTimeout(timer);
      document.body.style.overflow = prevOverflow;
      previousFocus.current?.focus?.();
    };
  }, [open, onClose]);

  if (!open) return null;

  return createPortal(
    <div
      className="fixed inset-0 z-[100] flex items-end justify-center bg-[#1a120d]/55 p-0 backdrop-blur-[3px] animate-fade-in sm:items-center sm:p-6"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
      role="presentation"
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={title ? titleId : undefined}
        className={cn(
          'flex max-h-[92dvh] w-full flex-col overflow-hidden rounded-t-[26px] border border-line bg-card shadow-[0_30px_90px_-24px_rgba(23,15,10,.65)] animate-modal-in sm:rounded-[26px]',
          MODAL_WIDTHS[size],
          className,
        )}
      >
        {title || !hideClose ? (
          <div className="flex shrink-0 items-start justify-between gap-4 px-5 pb-3 pt-5 sm:px-7 sm:pt-6">
            <div className="min-w-0">
              {title ? (
                <h2 id={titleId} className="font-serif text-[22px] font-bold leading-snug text-ink">
                  {title}
                </h2>
              ) : null}
              {description ? <p className="mt-1.5 text-[13px] leading-relaxed text-muted">{description}</p> : null}
            </div>
            {!hideClose ? (
              <button
                type="button"
                onClick={onClose}
                aria-label="关闭"
                className="-mr-1 -mt-1 grid h-9 w-9 shrink-0 place-items-center rounded-full text-muted transition hover:bg-ink/5 hover:text-ink"
              >
                <X size={18} />
              </button>
            ) : null}
          </div>
        ) : null}
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-3 sm:px-7">{children}</div>
        {footer ? (
          <div className="flex shrink-0 flex-wrap items-center justify-end gap-2.5 border-t border-line/70 bg-cream/50 px-5 py-4 sm:px-7">
            {footer}
          </div>
        ) : (
          <div className="h-4 shrink-0 sm:h-5" />
        )}
      </div>
    </div>,
    document.body,
  );
}

/* -------------------------------------------------------------------------- */
/* Feedback & states                                                          */
/* -------------------------------------------------------------------------- */

export function Spinner({ size = 18, className }: { size?: number; className?: string }) {
  return <LoaderCircle size={size} className={cn('animate-spin', className)} aria-hidden />;
}

export function PageLoader({ label = '正在整理好物…' }: { label?: string }) {
  return (
    <div className="flex min-h-[52vh] flex-col items-center justify-center gap-3 text-muted">
      <span className="relative grid h-12 w-12 place-items-center rounded-full border border-line bg-card">
        <span className="absolute inset-0 rounded-full border-2 border-transparent border-t-crimson-600 animate-spin" />
        <span className="font-serif text-lg font-bold text-crimson-700">拾</span>
      </span>
      <span className="text-xs tracking-[0.14em]">{label}</span>
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn('skeleton', className)} aria-hidden />;
}

export function EmptyState({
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
        'flex flex-col items-center justify-center rounded-[24px] border border-dashed border-line-strong bg-cream/45 px-6 py-14 text-center',
        className,
      )}
    >
      {icon ? (
        <div className="mb-4 grid h-14 w-14 place-items-center rounded-2xl bg-card text-crimson-600 shadow-[0_10px_24px_-18px_rgba(62,39,23,.5)]">
          {icon}
        </div>
      ) : null}
      <h3 className="font-serif text-lg font-bold text-ink">{title}</h3>
      {description ? <p className="mt-2 max-w-sm text-sm leading-relaxed text-muted">{description}</p> : null}
      {action ? <div className="mt-5">{action}</div> : null}
    </div>
  );
}

type AlertTone = 'info' | 'warning' | 'error' | 'success';

const ALERT_STYLES: Record<AlertTone, { box: string; icon: ReactNode }> = {
  info: { box: 'border-sky-soft bg-sky-soft/55 text-sky-700', icon: <Info size={15} /> },
  warning: { box: 'border-gold-soft bg-gold-soft/50 text-[#735426]', icon: <TriangleAlert size={15} /> },
  error: { box: 'border-crimson-200 bg-crimson-50 text-crimson-700', icon: <CircleAlert size={15} /> },
  success: { box: 'border-sage-soft bg-sage-soft/60 text-sage', icon: <CheckCircle2 size={15} /> },
};

export function Alert({
  tone = 'info',
  children,
  className,
  icon,
}: {
  tone?: AlertTone;
  children: ReactNode;
  className?: string;
  icon?: ReactNode;
}) {
  const style = ALERT_STYLES[tone];
  return (
    <div className={cn('flex items-start gap-2.5 rounded-2xl border px-4 py-3 text-[13px] leading-relaxed', style.box, className)}>
      <span className="mt-0.5 shrink-0">{icon ?? style.icon}</span>
      <div className="min-w-0">{children}</div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Avatar, verification, points                                               */
/* -------------------------------------------------------------------------- */

const AVATAR_SIZES: Record<string, number> = { xs: 24, sm: 32, md: 40, lg: 52, xl: 76 };

export function Avatar({
  user,
  size = 'md',
  className,
  ring = false,
}: {
  user?: { nickname?: string; avatarColor?: string; name?: string } | null;
  size?: 'xs' | 'sm' | 'md' | 'lg' | 'xl' | number;
  className?: string;
  ring?: boolean;
}) {
  const px = typeof size === 'number' ? size : AVATAR_SIZES[size] ?? 40;
  const name = user?.nickname || user?.name || '拾';
  const color = user?.avatarColor || '#9b1c2c';
  return (
    <span
      title={name}
      aria-label={name}
      className={cn(
        'relative inline-grid shrink-0 place-items-center overflow-hidden rounded-full font-serif font-bold text-[#fff8ed] select-none',
        ring && 'ring-2 ring-card ring-offset-1 ring-offset-line',
        className,
      )}
      style={{
        width: px,
        height: px,
        fontSize: Math.max(11, Math.round(px * 0.42)),
        backgroundColor: color,
        backgroundImage: `radial-gradient(circle at 28% 22%, rgba(255,255,255,.28), transparent 55%), linear-gradient(145deg, ${color}, #241a15)`,
      }}
    >
      {getInitial(name)}
    </span>
  );
}

export function VerifiedMark({ className, showLabel = false }: { className?: string; showLabel?: boolean }) {
  return (
    <span className={cn('inline-flex items-center gap-1 text-sky', className)} title="已通过校园学号认证">
      <BadgeCheck size={14} className="shrink-0" aria-hidden />
      {showLabel ? <span className="text-[11px] font-medium">校园认证</span> : <span className="sr-only">已认证</span>}
    </span>
  );
}

export function PointCoin({ className }: { className?: string }) {
  return (
    <span className={cn('point-coin', className)} aria-hidden>
      积
    </span>
  );
}

export function Points({
  value,
  originalPrice,
  size = 'md',
  showUnit = true,
  className,
}: {
  value: number;
  originalPrice?: number | null;
  size?: 'sm' | 'md' | 'lg' | 'xl';
  showUnit?: boolean;
  className?: string;
}) {
  const sizeClass = {
    sm: 'text-[15px] gap-1',
    md: 'text-[19px] gap-1',
    lg: 'text-[27px] gap-1.5',
    xl: 'text-[38px] gap-2',
  }[size];
  const unitClass = { sm: 'text-[10px]', md: 'text-[11px]', lg: 'text-[12px]', xl: 'text-[14px]' }[size];
  return (
    <span className={cn('inline-flex items-baseline gap-1 text-crimson-700', className)}>
      <PointCoin className="translate-y-[0.06em]" />
      <span className={cn('font-serif font-bold leading-none tracking-tight', sizeClass)}>{formatPoints(value)}</span>
      {showUnit ? <span className={cn('font-medium text-crimson-700/75', unitClass)}>积分</span> : null}
      {typeof originalPrice === 'number' && originalPrice > 0 ? (
        <span className={cn('ml-1 font-normal text-muted line-through', size === 'sm' ? 'text-[11px]' : 'text-xs')}>
          {formatPoints(originalPrice)}
        </span>
      ) : null}
    </span>
  );
}

/* -------------------------------------------------------------------------- */
/* Ratings, headings, tabs                                                    */
/* -------------------------------------------------------------------------- */

export function RatingStars({
  rating,
  count,
  size = 14,
  showValue = true,
  className,
}: {
  rating: number;
  count?: number;
  size?: number;
  showValue?: boolean;
  className?: string;
}) {
  const rounded = Math.round(Number(rating || 0));
  return (
    <span className={cn('inline-flex items-center gap-1.5', className)}>
      <span className="inline-flex items-center gap-[1px] text-gold" aria-label={`评分 ${rating} / 5`}>
        {[1, 2, 3, 4, 5].map((i) => (
          <Star
            key={i}
            size={size}
            strokeWidth={1.8}
            className={i <= rounded ? 'fill-gold text-gold' : 'fill-transparent text-line-strong'}
          />
        ))}
      </span>
      {showValue ? <span className="text-xs font-semibold text-ink-soft">{Number(rating || 0).toFixed(1)}</span> : null}
      {typeof count === 'number' ? <span className="text-[11px] text-muted">({count})</span> : null}
    </span>
  );
}

export function SectionHeading({
  eyebrow,
  title,
  description,
  action,
  light = false,
  className,
}: {
  eyebrow?: ReactNode;
  title: ReactNode;
  description?: ReactNode;
  action?: ReactNode;
  light?: boolean;
  className?: string;
}) {
  return (
    <div className={cn('flex flex-wrap items-end justify-between gap-4', className)}>
      <div className="min-w-0 max-w-2xl">
        {eyebrow ? <div className={cn('eyebrow mb-2.5', light && 'text-cream/60')}>{eyebrow}</div> : null}
        <h2 className={cn('font-serif text-[26px] font-bold leading-tight tracking-tight sm:text-[32px]', light ? 'text-cream' : 'text-ink')}>
          {title}
        </h2>
        {description ? (
          <p className={cn('mt-2 text-[13px] leading-relaxed sm:text-sm', light ? 'text-cream/65' : 'text-muted')}>{description}</p>
        ) : null}
      </div>
      {action ? <div className="shrink-0">{action}</div> : null}
    </div>
  );
}

export interface TabItem {
  value: string;
  label: ReactNode;
  count?: number;
  icon?: ReactNode;
}

export function Tabs({
  items,
  value,
  onChange,
  className,
}: {
  items: TabItem[];
  value: string;
  onChange: (value: string) => void;
  className?: string;
}) {
  return (
    <div className={cn('no-scrollbar flex max-w-full items-center gap-1 overflow-x-auto rounded-full border border-line bg-cream/75 p-1', className)}>
      {items.map((item) => {
        const active = item.value === value;
        return (
          <button
            key={item.value}
            type="button"
            onClick={() => onChange(item.value)}
            className={cn(
              'inline-flex shrink-0 items-center gap-1.5 rounded-full px-3.5 py-2 text-[13px] font-medium transition-all',
              active ? 'bg-ink text-cream shadow-[0_8px_18px_-12px_rgba(34,28,23,.85)]' : 'text-ink-soft hover:bg-card hover:text-ink',
            )}
            aria-pressed={active}
          >
            {item.icon}
            {item.label}
            {typeof item.count === 'number' ? (
              <span className={cn('rounded-full px-1.5 py-0.5 text-[10px] leading-none', active ? 'bg-cream/15 text-cream' : 'bg-ink/5 text-muted')}>
                {item.count}
              </span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}
