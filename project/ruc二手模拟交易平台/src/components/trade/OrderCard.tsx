import { Link } from 'react-router-dom';
import type { LucideIcon } from 'lucide-react';
import {
  ArrowRight,
  CheckCircle2,
  Clock,
  Handshake,
  ReceiptText,
  RotateCcw,
  ScanLine,
  ShieldAlert,
  Star,
  Wallet,
  XCircle,
} from 'lucide-react';
import type { OrderSummary } from '@shared/types';
import { Avatar, OrderStatusBadge, Points, Skeleton } from '@/components/ui';
import { cn } from '@/lib/cn';
import { formatDateTime, formatPoints } from '@/lib/format';
import { SafeImage } from './shared';

type CardAction = 'pay' | 'confirm' | 'handover' | 'review';

interface PrimaryCta {
  label: string;
  action?: CardAction;
  icon: LucideIcon;
}

function getPrimaryCta(order: OrderSummary): PrimaryCta {
  const isBuyer = order.role === 'buyer';
  switch (order.status) {
    case 'pending_payment':
      return isBuyer ? { label: '去支付', action: 'pay', icon: Wallet } : { label: '查看订单', icon: ArrowRight };
    case 'pending_handover':
      return isBuyer
        ? { label: '查看交接码', icon: ScanLine }
        : { label: '输入交接码', action: 'handover', icon: ScanLine };
    case 'pending_confirm':
      return isBuyer ? { label: '确认收货', action: 'confirm', icon: CheckCircle2 } : { label: '查看订单', icon: ArrowRight };
    case 'disputed':
      return { label: '查看纠纷', icon: ShieldAlert };
    case 'completed':
      return order.canReview ? { label: '评价对方', action: 'review', icon: Star } : { label: '查看订单', icon: ArrowRight };
    case 'cancelled':
    case 'refunded':
    default:
      return { label: '查看订单', icon: ArrowRight };
  }
}

function getCardHint(order: OrderSummary): { text: string; icon: LucideIcon } | null {
  const isBuyer = order.role === 'buyer';
  switch (order.status) {
    case 'pending_payment':
      return isBuyer
        ? {
            text: order.expiresAt ? `请在 ${formatDateTime(order.expiresAt)} 前完成支付` : '等待完成支付',
            icon: Clock,
          }
        : { text: '等待买家在支付时限内付款', icon: Clock };
    case 'pending_handover':
      return isBuyer
        ? { text: '向卖家出示 6 位交接码，当面完成交接', icon: Handshake }
        : { text: '验货后输入买家出示的 6 位交接码', icon: ScanLine };
    case 'pending_confirm':
      return isBuyer
        ? { text: '确认收货后，托管积分将结算给卖家', icon: CheckCircle2 }
        : { text: '等待买家确认收货，到期自动结算', icon: Clock };
    case 'disputed':
      return { text: '平台仲裁中，托管积分保持冻结', icon: ShieldAlert };
    case 'completed':
      return order.canReview
        ? { text: '交易已完成，给对方留下一句真实评价吧', icon: Star }
        : { text: '交易已完成，积分已结算', icon: CheckCircle2 };
    case 'refunded':
      return { text: '售后已裁定退款，托管积分已退回买家', icon: RotateCcw };
    case 'cancelled':
      return order.paidAt
        ? { text: '订单已取消，托管积分已退回买家', icon: RotateCcw }
        : { text: '订单已取消，未产生积分变动', icon: XCircle };
    default:
      return null;
  }
}

/**
 * One order in 「我的订单」. The title link stretches across the card through an
 * ::after overlay so the whole card is clickable; footer actions sit above it.
 */
export function OrderCard({ order, index = 0 }: { order: OrderSummary; index?: number }) {
  const href = `/me/orders/${order.id}`;
  const cta = getPrimaryCta(order);
  const CtaIcon = cta.icon;
  const hint = getCardHint(order);
  const HintIcon = hint?.icon ?? null;
  const other = order.role === 'buyer' ? order.seller : order.buyer;
  const otherWord = order.role === 'buyer' ? '卖家' : '买家';
  const ctaHref = cta.action ? `${href}?action=${cta.action}` : href;

  return (
    <article
      className="card group relative animate-rise p-4 transition-all duration-300 hover:-translate-y-0.5 hover:border-line-strong hover:shadow-[0_28px_54px_-36px_rgba(62,39,23,.52)] sm:p-5"
      style={{ animationDelay: `${Math.min(index, 5) * 60}ms` }}
    >
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-b border-line/60 pb-3">
        <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-muted">
          <span className="inline-flex items-center gap-1.5 font-medium tracking-wide text-ink-soft">
            <ReceiptText size={12.5} className="text-crimson-600/80" aria-hidden />
            订单号 {order.orderNo}
          </span>
          <span className="hidden h-3 w-px bg-line sm:block" aria-hidden />
          <span title={formatDateTime(order.createdAt)}>{formatDateTime(order.createdAt)} 下单</span>
        </div>
        <OrderStatusBadge status={order.status} />
      </div>

      <div className="flex gap-3.5 pt-4 sm:gap-4">
        <div className="relative h-[92px] w-[100px] shrink-0 overflow-hidden rounded-[18px] bg-[#e9e1d4] sm:h-[112px] sm:w-[132px]">
          <SafeImage
            src={order.listing.images[0]}
            alt={order.listing.title}
            className="h-full w-full object-cover transition-transform duration-700 ease-out group-hover:scale-[1.045]"
          />
          <span className="pointer-events-none absolute left-2 top-2 rounded-full bg-cream/90 px-2 py-0.5 text-[10px] font-semibold leading-none text-ink backdrop-blur-sm">
            {order.listing.condition}
          </span>
        </div>

        <div className="flex min-w-0 flex-1 flex-col">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <Link
                to={href}
                aria-label={`查看订单：${order.listing.title}`}
                className="block rounded-lg after:absolute after:inset-0 after:content-[''] focus-visible:outline-none"
              >
                <h3 className="clamp-2 font-serif text-[16px] font-bold leading-[1.5] tracking-[0.005em] text-ink transition-colors group-hover:text-crimson-700 sm:text-[17.5px]">
                  {order.listing.title}
                </h3>
              </Link>
              <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-muted">
                <span className="font-medium text-crimson-700/80">{order.listing.category.name}</span>
                <span className="h-2.5 w-px bg-line-strong" aria-hidden />
                <span>{order.listing.campus}</span>
                <span className="h-2.5 w-px bg-line-strong" aria-hidden />
                <span>
                  {order.listing.tradeMethod === 'meetup'
                    ? '面交'
                    : order.listing.tradeMethod === 'express'
                      ? '快递'
                      : '面交 / 快递'}
                </span>
              </div>
            </div>
            <div className="hidden shrink-0 text-right sm:block">
              <Points value={order.amountPoints} size="md" />
              <p className="mt-1 text-[10px] text-muted">成交积分</p>
            </div>
          </div>

          <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-[11.5px] text-muted">
            <span className="inline-flex items-center gap-1.5">
              <Avatar user={other} size={20} />
              <span className="text-ink-soft">
                {otherWord} · {other.nickname}
              </span>
            </span>
            {order.role === 'seller' ? (
              <span>
                卖家实收 <span className="font-medium text-ink-soft">{formatPoints(order.sellerReceives)}</span> 积分
              </span>
            ) : null}
          </div>
        </div>
      </div>

      {hint && HintIcon ? (
        <p className="mt-3.5 flex items-center gap-1.5 text-[11.5px] leading-relaxed text-ink-soft">
          <HintIcon size={13} className="shrink-0 text-crimson-600/80" aria-hidden />
          <span>{hint.text}</span>
        </p>
      ) : null}

      <div className="relative z-10 mt-4 flex flex-wrap items-center justify-between gap-2.5 border-t border-line/60 pt-3.5">
        <div className="min-w-0 text-[11px] text-muted">
          <span className="sm:hidden">
            <Points value={order.amountPoints} size="sm" />
          </span>
          <span className="hidden sm:inline">
            {order.role === 'buyer' ? '本单成交' : '卖家实收'}{' '}
            <span className="font-medium tabular-nums text-ink-soft">
              {formatPoints(order.role === 'buyer' ? order.amountPoints : order.sellerReceives)}
            </span>{' '}
            积分
          </span>
        </div>
        <div className="ml-auto flex items-center gap-2">
          {cta.action ? (
            <Link to={href} className="btn btn-secondary btn-sm min-h-[40px] px-3.5">
              查看订单
            </Link>
          ) : null}
          <Link
            to={ctaHref}
            className={cn('btn btn-primary btn-sm min-h-[40px] px-4', cta.action ? '' : 'px-5')}
          >
            {cta.label}
            <CtaIcon size={14} aria-hidden />
          </Link>
        </div>
      </div>
    </article>
  );
}

export function OrderCardSkeleton() {
  return (
    <div className="card p-4 sm:p-5" aria-hidden>
      <div className="flex items-center justify-between gap-3 border-b border-line/60 pb-3">
        <Skeleton className="h-3.5 w-44" />
        <Skeleton className="h-5 w-16 rounded-full" />
      </div>
      <div className="flex gap-4 pt-4">
        <Skeleton className="h-[92px] w-[100px] shrink-0 rounded-[18px] sm:h-[112px] sm:w-[132px]" />
        <div className="min-w-0 flex-1 space-y-2.5">
          <Skeleton className="h-5 w-4/5" />
          <Skeleton className="h-3 w-2/5" />
          <Skeleton className="h-3 w-3/5" />
          <div className="flex justify-end pt-3">
            <Skeleton className="h-9 w-36 rounded-full" />
          </div>
        </div>
      </div>
    </div>
  );
}
