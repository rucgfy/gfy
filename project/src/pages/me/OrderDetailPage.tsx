import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import type { LucideIcon } from 'lucide-react';
import {
  ArrowRight,
  ArrowUpRight,
  BadgeCheck,
  Check,
  ChevronLeft,
  Clock,
  Copy,
  Handshake,
  History,
  Hourglass,
  MapPin,
  MessageCircle,
  PackageOpen,
  ReceiptText,
  RefreshCw,
  RotateCcw,
  Scale,
  ShieldAlert,
  ShieldCheck,
  Star,
  WifiOff,
  XCircle,
} from 'lucide-react';
import { toast } from 'sonner';
import type { DisputeStatus, OrderStatus } from '@shared/constants';
import { DISPUTE_STATUS_LABELS, TRADE_METHOD_LABELS } from '@shared/constants';
import type { OrderDetail, OrderDetailResponse, Review } from '@shared/types';
import {
  Avatar,
  Badge,
  Button,
  EmptyState,
  ListingStatusBadge,
  OrderStatusBadge,
  Points,
  RatingStars,
  Skeleton,
  VerifiedMark,
} from '@/components/ui';
import { ApiError, api, errorMessage } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { cn } from '@/lib/cn';
import { formatDate, formatPoints } from '@/lib/format';
import { SafeImage } from '@/components/trade/shared';
import { useCountdown, formatAutoConfirm, formatPaymentCountdown } from '@/components/trade/Countdown';
import { OrderProgress } from '@/components/trade/OrderProgress';
import { OrderTimeline } from '@/components/trade/OrderTimeline';
import { OrderActionPanel } from '@/components/trade/OrderActionPanel';
import { ReviewCard } from '@/components/trade/ReviewCard';
import {
  CancelOrderModal,
  ConfirmReceiptModal,
  DisputeModal,
  HandoverModal,
  PayOrderModal,
  ReviewModal,
  type DisputePayload,
  type ReviewPayload,
} from '@/components/trade/OrderModals';
import {
  ORDER_MODAL_KINDS,
  getCounterparty,
  getEventMeta,
  getOrderGuidance,
  isActionAllowed,
  type OrderModalKind,
} from '@/components/trade/order-meta';

/* -------------------------------------------------------------------------- */
/* Status-tinted hero backdrop                                                */
/* -------------------------------------------------------------------------- */

const HERO_TINT: Record<OrderStatus, string> = {
  pending_payment: 'from-gold-soft/55 via-transparent to-transparent',
  pending_handover: 'from-sky-soft/70 via-transparent to-transparent',
  pending_confirm: 'from-crimson-50/90 via-transparent to-transparent',
  completed: 'from-sage-soft/85 via-transparent to-transparent',
  cancelled: 'from-[#f0ebe2]/85 via-transparent to-transparent',
  refunded: 'from-[#f0ebe2]/85 via-transparent to-transparent',
  disputed: 'from-crimson-50/80 via-transparent to-transparent',
};

const DISPUTE_TONE: Record<DisputeStatus, 'red' | 'blue' | 'green'> = {
  open: 'red',
  resolved_refund: 'blue',
  resolved_release: 'green',
};

/* -------------------------------------------------------------------------- */
/* Hero pieces                                                                */
/* -------------------------------------------------------------------------- */

function OrderDial({
  order,
  payRemainingMs,
  autoRemainingMs,
}: {
  order: OrderDetail;
  payRemainingMs: number;
  autoRemainingMs: number;
}) {
  let label = '';
  let value: ReactNode = null;
  let sub = '';

  switch (order.status) {
    case 'pending_payment':
      label = order.role === 'buyer' ? '支付剩余时间' : '等待买家支付';
      value = order.expiresAt ? (
        <span className="font-serif text-[38px] font-bold leading-none tracking-wide text-[#f3d9a6] tabular-nums">
          {formatPaymentCountdown(payRemainingMs)}
        </span>
      ) : (
        <span className="font-serif text-[30px] font-bold leading-none text-[#f3d9a6]">待支付</span>
      );
      sub = '超时自动取消 · 不扣除积分';
      break;
    case 'pending_handover':
      label = '当面交接进行中';
      value = (
        <span className="font-serif text-[29px] font-bold leading-none text-[#f3d9a6]">
          {order.role === 'buyer' ? '出示交接码' : '输入交接码'}
        </span>
      );
      sub = '卖家确认后进入待确认';
      break;
    case 'pending_confirm':
      label = '自动确认倒计时';
      value = order.autoConfirmAt ? (
        <span className="font-serif text-[26px] font-bold leading-tight tracking-wide text-[#f3d9a6] tabular-nums">
          {formatAutoConfirm(autoRemainingMs)}
        </span>
      ) : (
        <span className="font-serif text-[28px] font-bold leading-none text-[#f3d9a6]">待确认收货</span>
      );
      sub = '到期自动确认并结算积分';
      break;
    case 'disputed':
      label = '平台仲裁中';
      value = (
        <span className="font-serif text-[29px] font-bold leading-none text-[#f3d9a6]">等待裁定</span>
      );
      sub = '托管积分保持冻结';
      break;
    case 'completed':
      label = '交易完成';
      value = (
        <span className="font-serif text-[31px] font-bold leading-none text-[#f3d9a6]">
          {formatDate(order.confirmedAt, 'M月D日')}
        </span>
      );
      sub = `${formatDate(order.confirmedAt, 'HH:mm')} 已结算`;
      break;
    case 'refunded':
      label = '已退款';
      value = (
        <span className="font-serif text-[31px] font-bold leading-none text-[#f3d9a6]">
          {formatDate(order.cancelledAt, 'M月D日')}
        </span>
      );
      sub = '托管积分已退回买家';
      break;
    case 'cancelled':
    default:
      label = '订单已取消';
      value = (
        <span className="font-serif text-[31px] font-bold leading-none text-[#f3d9a6]">
          {formatDate(order.cancelledAt, 'M月D日')}
        </span>
      );
      sub = order.paidAt ? '托管积分已退回买家' : '未支付 · 无积分变动';
      break;
  }

  return (
    <div className="relative w-full shrink-0 overflow-hidden rounded-[22px] bg-[#221a15] px-5 py-5 text-cream shadow-[0_24px_46px_-28px_rgba(34,28,23,.9)] sm:w-[236px]">
      <div className="pointer-events-none absolute -right-12 -top-12 h-36 w-36 rounded-full bg-crimson-500/35 blur-2xl" aria-hidden />
      <div className="pointer-events-none absolute -bottom-10 -left-10 h-32 w-32 rounded-full bg-gold/20 blur-2xl" aria-hidden />
      <div className="pointer-events-none absolute inset-x-4 top-0 h-px bg-gradient-to-r from-transparent via-gold/60 to-transparent" aria-hidden />
      <div className="relative">
        <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-cream/40">SHIJI · ESCROW</p>
        <p className="mt-4 text-[11px] tracking-wide text-cream/55">{label}</p>
        <div className="mt-1.5 flex min-h-[44px] items-center">{value}</div>
        <p className="mt-3 flex items-center gap-1.5 text-[10.5px] leading-relaxed text-cream/40">
          <span className="h-1 w-1 shrink-0 rounded-full bg-gold" aria-hidden />
          {sub}
        </p>
      </div>
      <span
        className="pointer-events-none absolute bottom-3 right-3 select-none font-serif text-[34px] font-bold leading-none text-cream/[0.07]"
        aria-hidden
      >
        拾集
      </span>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Section cards                                                              */
/* -------------------------------------------------------------------------- */

function HandoverCodeCard({ code }: { code: string }) {
  const digits = Array.from({ length: 6 }, (_, index) => code[index] ?? '·');
  return (
    <section
      aria-label="交接码"
      className="relative animate-rise overflow-hidden rounded-[26px] border border-crimson-200/80 bg-[linear-gradient(135deg,#fffbf5_0%,#fbf1ec_55%,#f7e8e2_100%)] p-5 shadow-[0_24px_48px_-34px_rgba(100,30,25,.45)] sm:p-6"
    >
      <div className="pointer-events-none absolute -right-12 -top-14 h-44 w-44 rounded-full border-[18px] border-crimson-100/50" aria-hidden />
      <div className="relative">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="eyebrow text-crimson-700/70">HANDOVER CODE · 交接码</p>
            <h2 className="mt-2 font-serif text-[22px] font-bold leading-snug text-ink sm:text-[25px]">
              向卖家出示这 6 位交接码
            </h2>
            <p className="mt-2 max-w-lg text-[12.5px] leading-relaxed text-ink-soft/80">
              请当面验货无误后，再让卖家输入。交接码只对你可见，请不要提前告诉对方或发给其他人。
            </p>
          </div>
          <span className="hidden shrink-0 rotate-[-6deg] rounded-[12px] border border-crimson-300/70 px-3 py-2 text-center font-serif text-[11px] font-bold leading-tight tracking-[0.12em] text-crimson-700/75 sm:block">
            当面交接
            <br />
            仅你可见
          </span>
        </div>

        <div
          className="mt-5 flex justify-center gap-1.5 sm:justify-start sm:gap-2.5"
          role="group"
          aria-label={`交接码 ${code.split('').join(' ')}`}
        >
          {digits.map((digit, index) => (
            <span
              key={index}
              className="grid h-[58px] w-[42px] place-items-center rounded-[16px] border border-crimson-200/90 bg-card font-serif text-[30px] font-bold leading-none text-crimson-800 shadow-[0_12px_22px_-18px_rgba(100,30,25,.65)] tabular-nums sm:h-[68px] sm:w-[52px] sm:rounded-[18px] sm:text-[36px]"
            >
              {digit}
            </span>
          ))}
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[11.5px] text-muted">
          <span className="inline-flex items-center gap-1.5 text-sage">
            <ShieldCheck size={13} aria-hidden />
            卖家输入后进入待确认
          </span>
          <span className="inline-flex items-center gap-1.5">
            <MessageCircle size={13} aria-hidden />
            有疑问可先申请售后
          </span>
        </div>
      </div>
    </section>
  );
}

function ProductCard({ order }: { order: OrderDetail }) {
  const listing = order.listing;
  const methodLabel = TRADE_METHOD_LABELS[listing.tradeMethod] ?? listing.tradeMethod;
  return (
    <section className="card overflow-hidden" aria-label="商品信息">
      <div className="flex flex-col gap-4 p-4 sm:flex-row sm:items-stretch sm:p-5">
        <Link
          to={`/item/${listing.id}`}
          className="group relative block aspect-[16/10] shrink-0 overflow-hidden rounded-[20px] bg-[#e9e1d4] sm:aspect-auto sm:h-[152px] sm:w-[196px]"
          aria-label={`查看商品：${listing.title}`}
        >
          <SafeImage
            src={listing.images[0]}
            alt={listing.title}
            className="h-full w-full object-cover transition-transform duration-700 group-hover:scale-[1.04]"
          />
          <span className="pointer-events-none absolute left-3 top-3 rounded-full bg-cream/90 px-2.5 py-1 text-[10.5px] font-semibold leading-none text-ink backdrop-blur-sm">
            {listing.condition}
          </span>
        </Link>

        <div className="flex min-w-0 flex-1 flex-col">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="text-[11px] font-semibold tracking-wide text-crimson-700/85">{listing.category.name}</span>
            <span className="h-2.5 w-px bg-line-strong" aria-hidden />
            <span className="text-[11px] text-muted">{listing.campus}</span>
            <ListingStatusBadge status={listing.status} className="ml-0.5" />
          </div>
          <Link to={`/item/${listing.id}`} className="mt-1.5 block">
            <h2 className="clamp-2 font-serif text-[19px] font-bold leading-[1.45] text-ink transition-colors hover:text-crimson-700 sm:text-[21px]">
              {listing.title}
            </h2>
          </Link>
          <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-[11.5px] text-muted">
            <span>{methodLabel}</span>
            {listing.pickupLocation ? (
              <span className="inline-flex items-center gap-1">
                <MapPin size={11.5} aria-hidden />
                {listing.pickupLocation}
              </span>
            ) : null}
          </div>
          <div className="mt-auto flex flex-wrap items-end justify-between gap-3 pt-3">
            <div className="flex flex-wrap items-baseline gap-2">
              <span className="text-[11px] text-muted">成交价</span>
              <Points value={order.amountPoints} size="lg" />
            </div>
            <Link
              to={`/item/${listing.id}`}
              className="inline-flex min-h-[34px] items-center gap-1 rounded-full text-[12px] font-medium text-crimson-700 transition hover:text-crimson-800"
            >
              查看商品
              <ArrowUpRight size={13} aria-hidden />
            </Link>
          </div>
        </div>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-t border-line/60 bg-cream/30 px-4 py-2.5 text-[11px] text-muted sm:px-5">
        <span className="inline-flex items-center gap-1.5">
          <PackageOpen size={12.5} aria-hidden />
          订单号 {order.orderNo}
        </span>
        <span>下单时间 {formatDate(order.createdAt, 'YYYY年M月D日 HH:mm')}</span>
      </div>
    </section>
  );
}

function HandoverInfoCard({ order }: { order: OrderDetail }) {
  const methodLabel = TRADE_METHOD_LABELS[order.listing.tradeMethod] ?? order.listing.tradeMethod;
  const items: { icon: LucideIcon; label: string; value: string }[] = [
    { icon: Handshake, label: '交易方式', value: methodLabel },
    {
      icon: MapPin,
      label: '交接地点',
      value: order.handoverLocation || order.listing.pickupLocation || '与对方自行协商',
    },
    { icon: MapPin, label: '所在校区', value: order.listing.campus },
    {
      icon: Clock,
      label: '支付时间',
      value: order.paidAt ? formatDate(order.paidAt, 'YYYY年M月D日 HH:mm') : '尚未支付',
    },
  ];
  if (order.handedOverAt) {
    items.push({
      icon: Handshake,
      label: '交接确认时间',
      value: formatDate(order.handedOverAt, 'YYYY年M月D日 HH:mm'),
    });
  }
  if (order.autoConfirmAt) {
    items.push({
      icon: Hourglass,
      label: '自动确认时间',
      value: formatDate(order.autoConfirmAt, 'YYYY年M月D日 HH:mm'),
    });
  }

  return (
    <section className="card p-5 sm:p-6" aria-label="交接信息">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2.5">
          <span className="grid h-9 w-9 place-items-center rounded-[12px] bg-crimson-50 text-crimson-700">
            <MapPin size={16} aria-hidden />
          </span>
          <h2 className="font-serif text-[18px] font-bold text-ink">交接信息</h2>
        </div>
        <span className="text-[10.5px] text-muted">以双方实际约定为准</span>
      </div>

      <div className="mt-4 grid gap-2.5 sm:grid-cols-2">
        {items.map((item) => (
          <div
            key={item.label}
            className="flex items-start gap-2.5 rounded-2xl border border-line/60 bg-cream/40 px-3.5 py-3"
          >
            <item.icon size={15} className="mt-0.5 shrink-0 text-crimson-600/70" aria-hidden />
            <div className="min-w-0">
              <p className="text-[10.5px] text-muted">{item.label}</p>
              <p className="mt-0.5 break-words text-[13px] font-medium text-ink">{item.value}</p>
            </div>
          </div>
        ))}
      </div>

      {order.autoConfirmAt ? (
        <p className="mt-3 flex items-start gap-1.5 rounded-2xl bg-gold-soft/40 px-3.5 py-2.5 text-[11.5px] leading-relaxed text-[#735426]">
          <Hourglass size={13.5} className="mt-0.5 shrink-0" aria-hidden />
          <span>
            若买家未手动确认，系统将在 {formatDate(order.autoConfirmAt, 'YYYY年M月D日 HH:mm')} 自动确认收货并结算积分。
          </span>
        </p>
      ) : null}
    </section>
  );
}

function DisputeCard({ order, dispute }: { order: OrderDetail; dispute: NonNullable<OrderDetail['dispute']> }) {
  const open = dispute.status === 'open';
  const applicantIsBuyer = dispute.applicantId === order.buyer.id;
  const applicantName =
    dispute.applicantName ?? (applicantIsBuyer ? order.buyer.nickname : order.seller.nickname);

  return (
    <section className="card relative animate-rise overflow-hidden p-5 sm:p-6" aria-label="售后纠纷">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <span className="grid h-10 w-10 shrink-0 place-items-center rounded-[14px] bg-crimson-50 text-crimson-700">
            <ShieldAlert size={18} aria-hidden />
          </span>
          <div>
            <p className="eyebrow no-rule text-[10px]">AFTER-SALES · 售后记录</p>
            <h2 className="mt-1 font-serif text-[19px] font-bold text-ink">
              {open ? '纠纷处理中，等待平台仲裁' : '售后已处理'}
            </h2>
          </div>
        </div>
        <Badge tone={DISPUTE_TONE[dispute.status] ?? 'neutral'}>{DISPUTE_STATUS_LABELS[dispute.status] ?? dispute.status}</Badge>
      </div>

      <div className="mt-4 rounded-2xl border border-line/70 bg-cream/50 px-4 py-3.5">
        <p className="text-[10.5px] tracking-wide text-muted">申请原因</p>
        <p className="mt-1 text-[14px] font-semibold text-ink">{dispute.reason}</p>
        {dispute.description ? (
          <>
            <p className="mt-3 text-[10.5px] tracking-wide text-muted">情况说明</p>
            <p className="mt-1 whitespace-pre-wrap break-words text-[13px] leading-relaxed text-ink-soft">
              {dispute.description}
            </p>
          </>
        ) : (
          <p className="mt-3 text-[12px] text-muted">申请人没有补充文字说明。</p>
        )}
      </div>

      <div className="mt-4 grid gap-x-5 gap-y-2 text-[11.5px] text-muted sm:grid-cols-2">
        <p>
          申请人：
          <span className="text-ink-soft">
            {applicantName}
            {applicantIsBuyer ? '（买家）' : '（卖家）'}
          </span>
        </p>
        <p>
          申请时间：
          <span className="text-ink-soft">{formatDate(dispute.createdAt, 'YYYY年M月D日 HH:mm')}</span>
        </p>
        {dispute.resolvedAt ? (
          <p>
            处理时间：
            <span className="text-ink-soft">{formatDate(dispute.resolvedAt, 'YYYY年M月D日 HH:mm')}</span>
          </p>
        ) : null}
        <p>
          关联订单：
          <span className="text-ink-soft tabular-nums">{order.orderNo}</span>
        </p>
      </div>

      {dispute.resolutionNote ? (
        <div className="mt-4 rounded-2xl border border-sage/20 bg-sage-soft/50 px-4 py-3.5">
          <p className="flex items-center gap-1.5 text-[11px] font-medium text-sage">
            <Scale size={13} aria-hidden />
            平台仲裁说明
          </p>
          <p className="mt-1.5 whitespace-pre-wrap break-words text-[13px] leading-relaxed text-ink-soft">
            {dispute.resolutionNote}
          </p>
        </div>
      ) : null}

      {open ? (
        <div className="mt-4 flex items-start gap-2 rounded-2xl border border-crimson-100 bg-crimson-50/60 px-4 py-3 text-xs leading-relaxed text-crimson-700">
          <ShieldCheck size={15} className="mt-0.5 shrink-0" aria-hidden />
          <span>
            托管的积分已保持冻结，管理员会结合双方说明核实并作出裁定。处理期间请保持沟通顺畅，结果会通过站内通知告知。
          </span>
        </div>
      ) : null}
    </section>
  );
}

function SettlementCard({ order }: { order: OrderDetail }) {
  const isBuyer = order.role === 'buyer';
  return (
    <section
      className="relative animate-rise overflow-hidden rounded-[24px] border border-sage/25 bg-gradient-to-br from-sage-soft/70 via-card to-card p-5 shadow-[0_24px_48px_-36px_rgba(62,39,23,.4)] sm:p-6"
      aria-label="结算明细"
    >
      <div className="flex items-start gap-3">
        <span className="grid h-11 w-11 shrink-0 place-items-center rounded-[15px] bg-sage text-cream shadow-[0_14px_24px_-16px_rgba(78,106,85,.9)]">
          <BadgeCheck size={21} aria-hidden />
        </span>
        <div className="min-w-0">
          <p className="eyebrow no-rule text-[10px] text-sage/80">SETTLEMENT · 结算明细</p>
          <h2 className="mt-1 font-serif text-[20px] font-bold text-ink">交易完成，积分已结算</h2>
          <p className="mt-1.5 text-xs leading-relaxed text-muted">
            {isBuyer
              ? `本次你支付的 ${formatPoints(order.amountPoints)} 积分已由平台结算：平台服务费 ${formatPoints(order.feePoints)} 积分，卖家实收 ${formatPoints(order.sellerReceives)} 积分。`
              : `本次成交 ${formatPoints(order.amountPoints)} 积分，扣除平台服务费 ${formatPoints(order.feePoints)} 积分后，你实收 ${formatPoints(order.sellerReceives)} 积分，已到账可用余额。`}
          </p>
        </div>
      </div>

      <div className="mt-5 grid grid-cols-3 gap-2 sm:gap-3">
        <div className="rounded-2xl border border-sage/15 bg-card/75 px-3 py-3 sm:px-4">
          <p className="text-[10.5px] text-muted">成交积分</p>
          <p className="mt-1 font-serif text-[20px] font-bold leading-none tabular-nums text-ink sm:text-[23px]">
            {formatPoints(order.amountPoints)}
          </p>
        </div>
        <div className="rounded-2xl border border-sage/15 bg-card/75 px-3 py-3 sm:px-4">
          <p className="text-[10.5px] text-muted">平台服务费</p>
          <p className="mt-1 font-serif text-[20px] font-bold leading-none tabular-nums text-ink-soft sm:text-[23px]">
            {formatPoints(order.feePoints)}
          </p>
        </div>
        <div className="rounded-2xl border border-crimson-100 bg-crimson-50/50 px-3 py-3 sm:px-4">
          <p className="text-[10.5px] text-muted">{isBuyer ? '卖家实收' : '我的实收'}</p>
          <p className="mt-1 font-serif text-[20px] font-bold leading-none tabular-nums text-crimson-700 sm:text-[23px]">
            {formatPoints(order.sellerReceives)}
          </p>
        </div>
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-1.5 border-t border-sage/15 pt-3.5 text-[11px] text-muted">
        <span>
          支付时间 <span className="text-ink-soft">{formatDate(order.paidAt, 'M月D日 HH:mm')}</span>
        </span>
        <span>
          确认时间 <span className="text-ink-soft">{formatDate(order.confirmedAt, 'M月D日 HH:mm')}</span>
        </span>
        <span>
          订单号 <span className="tabular-nums text-ink-soft">{order.orderNo}</span>
        </span>
      </div>
    </section>
  );
}

function ClosedCard({ order }: { order: OrderDetail }) {
  const refunded = order.status === 'refunded';
  const paid = Boolean(order.paidAt);
  let refundText = `订单在支付前取消，本单未发生积分扣款或冻结，不会影响你的积分余额。`;
  if (refunded) {
    refundText = `平台已裁定退款，托管的 ${formatPoints(order.amountPoints)} 积分已全额退回买家可用余额（原路退回，不扣手续费）。`;
  } else if (paid) {
    refundText = `取消已支付订单后，托管的 ${formatPoints(order.amountPoints)} 积分已全额退回买家可用余额（原路退回，不扣手续费）。`;
  }

  return (
    <section className="card animate-rise p-5 sm:p-6" aria-label="订单关闭说明">
      <div className="flex items-start gap-3">
        <span className="grid h-10 w-10 shrink-0 place-items-center rounded-[14px] bg-[#f0ebe2] text-ink-soft">
          {refunded ? <RotateCcw size={18} aria-hidden /> : <XCircle size={18} aria-hidden />}
        </span>
        <div>
          <p className="eyebrow no-rule text-[10px]">CLOSED · 订单关闭说明</p>
          <h2 className="mt-1 font-serif text-[19px] font-bold text-ink">
            {refunded ? '平台已裁定退款' : paid ? '订单已取消，积分已退回' : '订单已取消，未产生扣款'}
          </h2>
        </div>
      </div>

      <dl className="mt-4 grid gap-x-6 gap-y-3 sm:grid-cols-2">
        <div>
          <dt className="text-[10.5px] tracking-wide text-muted">取消时间</dt>
          <dd className="mt-0.5 text-[13px] text-ink-soft">
            {formatDate(order.cancelledAt, 'YYYY年M月D日 HH:mm')}
          </dd>
        </div>
        <div>
          <dt className="text-[10.5px] tracking-wide text-muted">取消原因</dt>
          <dd className="mt-0.5 whitespace-pre-wrap break-words text-[13px] text-ink-soft">
            {order.cancelReason || '未填写原因'}
          </dd>
        </div>
        <div className="sm:col-span-2">
          <dt className="text-[10.5px] tracking-wide text-muted">积分与退款说明</dt>
          <dd className="mt-1 rounded-2xl border border-line/70 bg-cream/50 px-4 py-3 text-[13px] leading-relaxed text-ink-soft">
            {refundText}
          </dd>
        </div>
      </dl>

      {order.listing.status === 'active' ? (
        <div className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-line/70 bg-cream/50 px-4 py-3">
          <p className="text-xs leading-relaxed text-ink-soft">这件好物已重新上架，仍在等待下一位同学。</p>
          <Link
            to={`/item/${order.listing.id}`}
            className="inline-flex min-h-[36px] items-center gap-1 rounded-full text-[12px] font-semibold text-crimson-700 transition hover:text-crimson-800"
          >
            查看商品
            <ArrowRight size={13} aria-hidden />
          </Link>
        </div>
      ) : null}
    </section>
  );
}

function ReviewPlaceholder({ icon, title, desc }: { icon: ReactNode; title: string; desc: string }) {
  return (
    <div className="flex h-full flex-col items-center justify-center rounded-[20px] border border-dashed border-line-strong bg-cream/30 px-5 py-8 text-center">
      <span className="mb-2 grid h-10 w-10 place-items-center rounded-full bg-card text-muted">{icon}</span>
      <p className="text-[12.5px] font-medium text-ink-soft">{title}</p>
      <p className="mt-1 max-w-[230px] text-[11.5px] leading-relaxed text-muted">{desc}</p>
    </div>
  );
}

function ReviewsSection({ order, onReview }: { order: OrderDetail; onReview: () => void }) {
  const isBuyer = order.role === 'buyer';
  const target = isBuyer ? order.seller : order.buyer;
  const targetWord = isBuyer ? '卖家' : '买家';
  const me = isBuyer ? order.buyer : order.seller;

  return (
    <section className="card p-5 sm:p-6" aria-label="双向评价">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="eyebrow">REVIEWS · 双向评价</p>
          <h2 className="mt-2 font-serif text-[20px] font-bold text-ink">这次流转，感受如何？</h2>
          <p className="mt-1.5 text-xs leading-relaxed text-muted">
            完成交易后，双方可以各留一次评价；评价会展示在对方的主页，也会成为其他同学的参考。
          </p>
        </div>
        {order.canReview ? (
          <Button onClick={onReview} icon={<Star size={15} />} className="min-h-[42px]">
            评价{targetWord}
          </Button>
        ) : null}
      </div>

      {order.canReview ? (
        <div className="mt-4 flex flex-wrap items-center gap-3 rounded-2xl border border-gold-soft bg-gold-soft/30 px-4 py-3">
          <Avatar user={target} size="sm" />
          <p className="min-w-0 flex-1 text-xs leading-relaxed text-ink-soft">
            你和 {target.nickname} 的这笔交易已经完成，来为对方留下真实评价吧。
          </p>
        </div>
      ) : null}

      <div className="mt-4 grid items-stretch gap-3.5 sm:grid-cols-2">
        {order.myReview ? (
          <ReviewCard review={order.myReview} label="我的评价" tone="gold" author={me} />
        ) : (
          <ReviewPlaceholder
            icon={<Star size={16} aria-hidden />}
            title="我的评价"
            desc={order.canReview ? '还没评价，点击上方按钮写下感受。' : '你还没有留下评价。'}
          />
        )}
        {order.otherReview ? (
          <ReviewCard review={order.otherReview} label={`${targetWord}给我的评价`} tone="green" author={target} />
        ) : (
          <ReviewPlaceholder
            icon={<MessageCircle size={16} aria-hidden />}
            title={`${targetWord}给我的评价`}
            desc={order.canReview ? '对方还没有评价，也许正在斟酌。' : '对方还没有留下评价。'}
          />
        )}
      </div>
    </section>
  );
}

function CounterpartyCard({ order }: { order: OrderDetail }) {
  const other = getCounterparty(order);
  const isBuyer = order.role === 'buyer';
  return (
    <section className="card p-5" aria-label="交易对方">
      <p className="eyebrow no-rule mb-3 text-[10px]">
        {isBuyer ? 'SELLER' : 'BUYER'} · 交易{isBuyer ? '卖家' : '买家'}
      </p>
      <div className="flex items-center gap-3">
        <Avatar user={other} size="lg" ring />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <h3 className="truncate font-serif text-[17px] font-bold text-ink">{other.nickname}</h3>
            {other.verified ? <VerifiedMark /> : null}
          </div>
          <p className="mt-0.5 truncate text-[11.5px] text-muted">
            {[other.school, other.degree].filter(Boolean).join(' · ') || '中国人民大学'}
          </p>
          <div className="mt-1.5 flex items-center gap-2">
            {other.ratingCount > 0 ? (
              <RatingStars rating={other.ratingAvg} count={other.ratingCount} size={12} />
            ) : (
              <span className="text-[11px] text-muted">暂无评价</span>
            )}
          </div>
        </div>
      </div>
      <div className="mt-4 flex items-center justify-between gap-2 border-t border-line/70 pt-3.5">
        <span className="text-[11px] text-muted">已完成 {other.completedDeals} 笔流转</span>
        <Link
          to={`/user/${other.id}`}
          className="inline-flex min-h-[34px] items-center gap-1 rounded-full text-[12px] font-medium text-crimson-700 transition hover:text-crimson-800"
        >
          查看主页
          <ArrowUpRight size={13} aria-hidden />
        </Link>
      </div>
    </section>
  );
}

function AmountCard({ order }: { order: OrderDetail }) {
  const isBuyer = order.role === 'buyer';
  const settled = order.status === 'completed';
  let note = '';
  switch (order.status) {
    case 'pending_payment':
      note = '尚未支付，积分未发生变动；超时后订单会自动取消。';
      break;
    case 'pending_handover':
      note = `已托管 ${formatPoints(order.amountPoints)} 积分，等待当面交接后再结算。`;
      break;
    case 'pending_confirm':
      note = '积分仍在平台托管，等待买家确认收货后结算给卖家。';
      break;
    case 'disputed':
      note = '托管积分保持冻结，等待平台仲裁结果。';
      break;
    case 'completed':
      note = isBuyer ? '已结算完成，卖家实收金额已到账。' : '积分已扣除 2% 服务费后结算到你的可用余额。';
      break;
    case 'refunded':
      note = '托管积分已全额退回买家可用余额。';
      break;
    case 'cancelled':
    default:
      note = order.paidAt ? '托管积分已全额退回买家可用余额。' : '未支付，未产生积分变动。';
      break;
  }

  return (
    <section className="card p-5" aria-label="费用明细">
      <div className="flex items-center justify-between gap-2">
        <p className="eyebrow no-rule text-[10px]">AMOUNT · 金额明细</p>
        <span className="rounded-full border border-line bg-cream/60 px-2.5 py-1 text-[10px] text-muted">
          {isBuyer ? '买家视角' : '卖家视角'}
        </span>
      </div>
      <div className="mt-4 space-y-2.5 text-[13px]">
        <div className="flex items-baseline justify-between gap-4">
          <span className="text-muted">商品成交价</span>
          <span className="tabular-nums text-ink-soft">{formatPoints(order.amountPoints)} 积分</span>
        </div>
        <div className="flex items-baseline justify-between gap-4">
          <span className="text-muted">平台服务费（2%）</span>
          <span className="tabular-nums text-ink-soft">− {formatPoints(order.feePoints)} 积分</span>
        </div>
        <div className="h-px bg-line/70" />
        <div className="flex items-baseline justify-between gap-4">
          <span className="font-medium text-ink-soft">
            {isBuyer ? '本单实付' : settled ? '已结算实收' : '预计实收'}
          </span>
          <span className="inline-flex items-baseline gap-1">
            <span className="font-serif text-[21px] font-bold leading-none tabular-nums text-crimson-700">
              {formatPoints(isBuyer ? order.amountPoints : order.sellerReceives)}
            </span>
            <span className="text-[10.5px] text-muted">积分</span>
          </span>
        </div>
      </div>
      <div className="mt-4 flex items-start gap-2 rounded-2xl bg-cream/60 px-3 py-2.5 text-[11px] leading-relaxed text-muted">
        <ShieldCheck size={13.5} className="mt-0.5 shrink-0 text-sage" aria-hidden />
        <span>{note}</span>
      </div>
    </section>
  );
}

function SafetyCard() {
  return (
    <section
      className="relative overflow-hidden rounded-[24px] bg-[#221a15] p-5 text-cream shadow-[0_24px_44px_-30px_rgba(34,28,23,.9)]"
      aria-label="交易安全提示"
    >
      <div className="pointer-events-none absolute -right-10 -top-12 h-32 w-32 rounded-full bg-crimson-500/25 blur-2xl" aria-hidden />
      <div className="relative flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.16em] text-gold">
        <ShieldCheck size={15} aria-hidden />
        交易安全提示
      </div>
      <ul className="relative mt-3.5 space-y-2.5 text-[12px] leading-relaxed text-cream/65">
        <li className="flex gap-2">
          <span className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-gold/70" aria-hidden />
          所有支付都在平台内以积分完成，对方私下要求转账请拒绝。
        </li>
        <li className="flex gap-2">
          <span className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-gold/70" aria-hidden />
          面交请选择校内公共场所，当面验货后再输入交接码。
        </li>
        <li className="flex gap-2">
          <span className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-gold/70" aria-hidden />
          遇到问题不要争执，可在订单内申请售后，由平台介入核实。
        </li>
      </ul>
      <Link
        to="/rules#safety"
        className="relative mt-4 inline-flex min-h-[34px] items-center gap-1 text-[11.5px] font-medium text-[#e8c384] transition hover:text-[#f1d6a4]"
      >
        查看平台规则
        <ArrowUpRight size={12.5} aria-hidden />
      </Link>
    </section>
  );
}

/* -------------------------------------------------------------------------- */
/* Loading / error shells                                                     */
/* -------------------------------------------------------------------------- */

function BackBar({
  onRefresh,
  refreshing = false,
}: {
  onRefresh?: () => void;
  refreshing?: boolean;
}) {
  return (
    <div className="mb-4 flex items-center justify-between gap-3">
      <Link
        to="/me/orders"
        className="inline-flex h-10 items-center gap-1 rounded-full pr-3 text-[12.5px] font-medium text-ink-soft transition hover:text-crimson-700"
      >
        <ChevronLeft size={16} aria-hidden />
        返回我的订单
      </Link>
      {onRefresh ? (
        <button
          type="button"
          onClick={onRefresh}
          disabled={refreshing}
          className="inline-flex h-10 items-center gap-1.5 rounded-full border border-line bg-card/70 px-3.5 text-[11.5px] font-medium text-ink-soft transition hover:border-line-strong hover:bg-card hover:text-ink disabled:opacity-50"
        >
          <RefreshCw size={13} className={refreshing ? 'animate-spin' : ''} aria-hidden />
          刷新订单
        </button>
      ) : null}
    </div>
  );
}

function DetailSkeleton() {
  return (
    <div className="space-y-5" aria-busy="true" aria-label="正在加载订单详情">
      <div className="card p-5 sm:p-7">
        <div className="flex flex-col gap-5 lg:flex-row lg:justify-between">
          <div className="flex-1 space-y-3">
            <Skeleton className="h-5 w-24 rounded-full" />
            <Skeleton className="h-9 w-3/4 max-w-md" />
            <Skeleton className="h-4 w-full max-w-lg" />
            <Skeleton className="h-4 w-2/3 max-w-md" />
            <Skeleton className="h-3.5 w-56" />
          </div>
          <Skeleton className="h-[128px] w-full rounded-[22px] sm:w-[236px]" />
        </div>
        <div className="mt-7 flex gap-3 border-t border-line/60 pt-5">
          {[0, 1, 2, 3].map((item) => (
            <div key={item} className="flex flex-1 flex-col items-center gap-2">
              <Skeleton className="h-9 w-9 rounded-full" />
              <Skeleton className="h-3 w-14" />
            </div>
          ))}
        </div>
      </div>
      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_336px]">
        <div className="space-y-5">
          <Skeleton className="h-[176px] rounded-[24px]" />
          <Skeleton className="h-[150px] rounded-[24px]" />
          <Skeleton className="h-[280px] rounded-[24px]" />
        </div>
        <div className="space-y-5">
          <Skeleton className="h-[250px] rounded-[24px]" />
          <Skeleton className="h-[170px] rounded-[24px]" />
        </div>
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Page                                                                       */
/* -------------------------------------------------------------------------- */

interface LoadError {
  message: string;
  status: number;
}

export default function OrderDetailPage() {
  const params = useParams<{ orderId: string }>();
  const orderId = Number(params.orderId);
  const validId = Number.isInteger(orderId) && orderId > 0;
  const navigate = useNavigate();
  const { user, refresh: refreshAuth } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();

  const [order, setOrder] = useState<OrderDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<LoadError | null>(null);
  const [modal, setModal] = useState<OrderModalKind | null>(null);
  const [busy, setBusy] = useState(false);
  const [contacting, setContacting] = useState(false);
  const [manualRefreshing, setManualRefreshing] = useState(false);
  const [copied, setCopied] = useState(false);

  const contactGuardRef = useRef(false);
  const copyTimerRef = useRef<number | null>(null);

  const loadOrder = useCallback(
    async (opts?: { silent?: boolean }): Promise<OrderDetail | null> => {
      if (!validId) return null;
      if (!opts?.silent) {
        setLoading(true);
        setError(null);
      }
      try {
        const data = await api<OrderDetailResponse>(`/orders/${orderId}`);
        setOrder(data.order);
        setError(null);
        return data.order;
      } catch (err) {
        if (!opts?.silent) {
          setOrder(null);
          setError({
            message: errorMessage(err),
            status: err instanceof ApiError ? err.status : 0,
          });
        }
        return null;
      } finally {
        if (!opts?.silent) setLoading(false);
      }
    },
    [orderId, validId],
  );

  /* Initial load + reset on route change */
  useEffect(() => {
    setOrder(null);
    setError(null);
    setModal(null);
    setBusy(false);
    setContacting(false);
    setCopied(false);
    if (!validId) {
      setLoading(false);
      setError({ message: '订单编号不正确', status: 404 });
      return;
    }
    void loadOrder();
    void refreshAuth();
  }, [orderId, validId, loadOrder, refreshAuth]);

  /* Clear the copy feedback timer on unmount */
  useEffect(
    () => () => {
      if (copyTimerRef.current) window.clearTimeout(copyTimerRef.current);
    },
    [],
  );

  /* Poll active orders silently (and refresh when the tab becomes visible again) */
  const activeStatus = order?.status;
  useEffect(() => {
    if (!activeStatus) return;
    if (!['pending_payment', 'pending_handover', 'pending_confirm', 'disputed'].includes(activeStatus)) return;
    const refreshSilently = () => {
      if (document.visibilityState === 'visible') void loadOrder({ silent: true });
    };
    const timer = window.setInterval(refreshSilently, 12000);
    document.addEventListener('visibilitychange', refreshSilently);
    window.addEventListener('focus', refreshSilently);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', refreshSilently);
      window.removeEventListener('focus', refreshSilently);
    };
  }, [activeStatus, loadOrder]);

  /* Countdown expiry → re-fetch so server-side maintenance is reflected */
  const handlePayExpire = useCallback(async () => {
    if (!order || order.status !== 'pending_payment') return;
    const latest = await loadOrder({ silent: true });
    if (latest?.status === 'cancelled') {
      toast.error('支付超时，订单已自动取消，未扣除任何积分');
    } else if (latest && latest.status === 'pending_payment') {
      toast('支付时限已到，正在等待系统确认订单状态，请稍候刷新');
    }
  }, [order, loadOrder]);

  const handleAutoExpire = useCallback(async () => {
    if (!order || order.status !== 'pending_confirm') return;
    const latest = await loadOrder({ silent: true });
    if (latest?.status === 'completed') {
      toast.success(
        latest.role === 'buyer'
          ? '已到自动确认时间，订单已自动确认收货并完成结算'
          : '已到自动确认时间，积分已结算到你的可用账户',
      );
    } else if (latest && latest.status === 'pending_confirm') {
      toast('自动确认时间已到，正在等待系统确认订单状态，请稍候刷新');
    }
  }, [order, loadOrder]);

  const payTarget = order && order.status === 'pending_payment' ? order.expiresAt : null;
  const autoTarget = order && order.status === 'pending_confirm' ? order.autoConfirmAt : null;
  const paymentCountdown = useCountdown(payTarget, () => void handlePayExpire());
  const confirmCountdown = useCountdown(autoTarget, () => void handleAutoExpire());

  /* Apply `?action=pay|confirm|...` deep links from the order list, then strip it */
  const actionParam = searchParams.get('action');
  useEffect(() => {
    if (!order || !actionParam) return;
    if ((ORDER_MODAL_KINDS as string[]).includes(actionParam)) {
      const kind = actionParam as OrderModalKind;
      if (isActionAllowed(kind, order)) setModal(kind);
    }
    const next = new URLSearchParams(searchParams);
    next.delete('action');
    setSearchParams(next, { replace: true });
  }, [order, actionParam, searchParams, setSearchParams]);

  /* Close a modal automatically when the order has moved on (other tab, expiry, success) */
  useEffect(() => {
    if (!modal || !order) return;
    if (!isActionAllowed(modal, order)) setModal(null);
  }, [modal, order]);

  async function runOrderAction(
    path: 'pay' | 'cancel' | 'handover' | 'confirm' | 'dispute' | 'reviews',
    body: Record<string, unknown> | undefined,
    successMsg: string,
  ): Promise<string | null> {
    if (busy) return '操作正在进行，请稍候片刻。';
    setBusy(true);
    try {
      const data = await api<OrderDetailResponse | { review: Review }>(`/orders/${orderId}/${path}`, {
        method: 'POST',
        body: body ?? {},
      });
      if ('order' in data && data.order) setOrder(data.order);
      await refreshAuth();
      await loadOrder({ silent: true });
      toast.success(successMsg);
      return null;
    } catch (err) {
      const message = errorMessage(err);
      toast.error(message);
      void loadOrder({ silent: true });
      return message;
    } finally {
      setBusy(false);
    }
  }

  async function handleManualRefresh() {
    if (manualRefreshing) return;
    setManualRefreshing(true);
    const latest = await loadOrder({ silent: true });
    if (!latest) toast.error('刷新失败，请稍后重试');
    await refreshAuth();
    setManualRefreshing(false);
  }

  async function handleContact() {
    if (!order || contactGuardRef.current) return;
    contactGuardRef.current = true;
    setContacting(true);
    try {
      const body =
        order.role === 'seller'
          ? { listingId: order.listing.id, buyerId: order.buyer.id }
          : { listingId: order.listing.id };
      const res = await api<{ conversation: { id: number } }>('/conversations', { method: 'POST', body });
      navigate(`/messages/${res.conversation.id}`);
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      contactGuardRef.current = false;
      setContacting(false);
    }
  }

  async function handleCopyOrderNo() {
    if (!order) return;
    try {
      await navigator.clipboard.writeText(order.orderNo);
      setCopied(true);
      toast.success('订单号已复制');
      if (copyTimerRef.current) window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = window.setTimeout(() => setCopied(false), 1800);
    } catch {
      toast.error('复制失败，请手动选择订单号复制');
    }
  }

  function closeModal() {
    if (busy) return;
    setModal(null);
  }

  function openModal(kind: OrderModalKind) {
    if (order && isActionAllowed(kind, order)) setModal(kind);
  }

  /* ------------------------------ early states ------------------------------ */

  if (loading) {
    return (
      <div className="pb-8">
        <BackBar />
        <DetailSkeleton />
      </div>
    );
  }

  if (error || !order) {
    const notFound = error?.status === 404 || error?.status === 403;
    return (
      <div className="space-y-5 pb-8">
        <BackBar />
        <EmptyState
          icon={notFound ? <PackageOpen size={22} /> : <WifiOff size={22} />}
          title={notFound ? '没有找到这笔订单' : '订单详情暂时没有加载出来'}
          description={
            notFound
              ? '订单可能不存在，或当前账号无权查看。请返回订单列表，确认这笔订单是否属于你。'
              : error?.message || '可能是网络开了个小差，稍等片刻再试一次就好。'
          }
          action={
            notFound ? (
              <Link to="/me/orders" className="btn btn-primary min-h-[44px]">
                返回我的订单
              </Link>
            ) : (
              <div className="flex flex-wrap items-center justify-center gap-2.5">
                <Button variant="primary" onClick={() => void loadOrder()} icon={<RefreshCw size={15} />}>
                  重新加载
                </Button>
                <Link to="/me/orders" className="btn btn-secondary min-h-[42px]">
                  返回我的订单
                </Link>
              </div>
            )
          }
        />
      </div>
    );
  }

  /* ------------------------------ ready state ------------------------------ */

  const guidance = getOrderGuidance(order);
  const isBuyer = order.role === 'buyer';
  const otherWord = isBuyer ? '卖家' : '买家';
  const other = getCounterparty(order);
  const showCode = order.status === 'pending_handover' && isBuyer && Boolean(order.handoverCode);
  const showReviews = order.status === 'completed' || Boolean(order.myReview) || Boolean(order.otherReview);
  const latestEvent = order.events.length > 0 ? order.events[order.events.length - 1] : null;
  const latestEventMeta = latestEvent ? getEventMeta(latestEvent.type) : null;

  async function submitPay(): Promise<string | null> {
    return runOrderAction('pay', undefined, `支付成功，${formatPoints(order?.amountPoints ?? 0)} 积分已由平台托管`);
  }

  async function submitCancel(reason: string): Promise<string | null> {
    return runOrderAction(
      'cancel',
      { reason },
      order?.paidAt ? '订单已取消，托管积分已全额退回买家' : '订单已取消，未产生积分变动',
    );
  }

  async function submitHandover(code: string): Promise<string | null> {
    return runOrderAction('handover', { code }, '已确认交付，等待买家确认收货');
  }

  async function submitConfirm(): Promise<string | null> {
    return runOrderAction('confirm', undefined, '已确认收货，托管积分已结算给卖家');
  }

  async function submitDispute(payload: DisputePayload): Promise<string | null> {
    return runOrderAction(
      'dispute',
      { reason: payload.reason, description: payload.description },
      '售后申请已提交，等待平台仲裁',
    );
  }

  async function submitReview(payload: ReviewPayload): Promise<string | null> {
    return runOrderAction(
      'reviews',
      { rating: payload.rating, content: payload.content, tags: payload.tags },
      '评价已提交，感谢你的真实反馈',
    );
  }

  return (
    <div className="space-y-5 pb-8">
      <BackBar onRefresh={() => void handleManualRefresh()} refreshing={manualRefreshing} />

      {/* ------------------------------- Hero ------------------------------- */}
      <section className="card relative animate-rise overflow-hidden">
        <div
          className={cn('pointer-events-none absolute inset-0 bg-gradient-to-br', HERO_TINT[order.status])}
          aria-hidden
        />
        <div
          className="pointer-events-none absolute -right-24 -top-24 h-64 w-64 rounded-full bg-gold-soft/40 blur-3xl"
          aria-hidden
        />
        <div className="relative px-5 py-5 sm:px-7 sm:py-7">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
            <OrderStatusBadge status={order.status} />
            <span className="text-[11px] tracking-wide text-muted">
              订单号 <span className="font-medium tabular-nums text-ink-soft">{order.orderNo}</span>
            </span>
            <button
              type="button"
              onClick={() => void handleCopyOrderNo()}
              aria-label="复制订单号"
              className="inline-flex h-8 items-center gap-1 rounded-full border border-line/80 bg-card/70 px-2.5 text-[10.5px] text-muted transition hover:border-line-strong hover:text-ink"
            >
              {copied ? <Check size={11.5} className="text-sage" aria-hidden /> : <Copy size={11.5} aria-hidden />}
              {copied ? '已复制' : '复制'}
            </button>
          </div>

          <div className="mt-3 flex flex-col gap-5 lg:flex-row lg:items-start lg:justify-between">
            <div className="min-w-0 flex-1">
              <h1 className="text-balance font-serif text-[26px] font-bold leading-[1.25] tracking-tight text-ink sm:text-[34px]">
                {guidance.title}
              </h1>
              <p className="mt-2.5 max-w-[560px] text-[13px] leading-relaxed text-ink-soft/85 sm:text-sm">
                {guidance.description}
              </p>
              <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[11.5px] text-muted">
                <span className="inline-flex items-center gap-1.5">
                  <Clock size={12.5} aria-hidden />
                  下单于 {formatDate(order.createdAt, 'YYYY年M月D日 HH:mm')}
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <ReceiptText size={12.5} aria-hidden />
                  成交 {formatPoints(order.amountPoints)} 积分
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <Handshake size={12.5} aria-hidden />
                  你是{isBuyer ? '买家' : '卖家'} · 对方是{otherWord} {other.nickname}
                </span>
              </div>
            </div>
            <OrderDial
              order={order}
              payRemainingMs={paymentCountdown.remainingMs}
              autoRemainingMs={confirmCountdown.remainingMs}
            />
          </div>

          <OrderProgress order={order} />

          {latestEvent && latestEventMeta ? (
            <p className="mt-4 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-muted">
              <span className="h-1.5 w-1.5 rounded-full bg-crimson-500" aria-hidden />
              最新动态：{latestEventMeta.label} · {latestEvent.note}
              <span className="tabular-nums text-muted/80">{formatDate(latestEvent.createdAt, 'M月D日 HH:mm')}</span>
            </p>
          ) : null}
        </div>
      </section>

      {/* ------------------------------ Two columns --------------------------- */}
      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_336px] lg:items-start lg:gap-6">
        <div className="min-w-0 space-y-5">
          {showCode && order.handoverCode ? <HandoverCodeCard code={order.handoverCode} /> : null}

          <OrderActionPanel
            order={order}
            onOpen={openModal}
            onContact={() => void handleContact()}
            contacting={contacting}
            className="lg:hidden"
          />

          <ProductCard order={order} />

          {order.dispute ? <DisputeCard order={order} dispute={order.dispute} /> : null}

          {order.status === 'completed' ? <SettlementCard order={order} /> : null}

          {order.status === 'cancelled' || order.status === 'refunded' ? <ClosedCard order={order} /> : null}

          <HandoverInfoCard order={order} />

          {showReviews ? <ReviewsSection order={order} onReview={() => openModal('review')} /> : null}

          <section className="card p-5 sm:p-6" aria-label="订单时间线">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <p className="eyebrow">ORDER TIMELINE · 订单时间线</p>
                <h2 className="mt-2 font-serif text-[20px] font-bold text-ink">一路走来的每一步</h2>
              </div>
              <span className="rounded-full border border-line bg-cream/60 px-3 py-1 text-[10.5px] text-muted">
                共 {order.events.length} 条记录
              </span>
            </div>
            <div className="mt-5">
              <OrderTimeline events={order.events} />
            </div>
          </section>

          <p className="flex flex-wrap items-center justify-center gap-x-2 gap-y-1 pt-1 text-center text-[11px] leading-relaxed text-muted">
            <ShieldCheck size={12.5} aria-hidden />
            积分由平台托管 · 当面验货后再确认收货 · 有疑问可在订单内申请售后
          </p>
        </div>

        <aside className="space-y-5 lg:sticky lg:top-24" aria-label="订单摘要">
          <OrderActionPanel
            order={order}
            onOpen={openModal}
            onContact={() => void handleContact()}
            contacting={contacting}
            className="hidden lg:block"
          />
          <CounterpartyCard order={order} />
          <AmountCard order={order} />
          <SafetyCard />
        </aside>
      </div>

      {/* -------------------------------- Modals ------------------------------- */}
      <PayOrderModal
        open={modal === 'pay'}
        order={order}
        balance={user?.points.available ?? 0}
        loading={busy}
        onClose={closeModal}
        onConfirm={submitPay}
      />
      <CancelOrderModal
        open={modal === 'cancel'}
        order={order}
        loading={busy}
        onClose={closeModal}
        onConfirm={submitCancel}
      />
      <HandoverModal
        open={modal === 'handover'}
        order={order}
        loading={busy}
        onClose={closeModal}
        onConfirm={submitHandover}
      />
      <ConfirmReceiptModal
        open={modal === 'confirm'}
        order={order}
        loading={busy}
        onClose={closeModal}
        onConfirm={submitConfirm}
      />
      <DisputeModal
        open={modal === 'dispute'}
        order={order}
        loading={busy}
        onClose={closeModal}
        onConfirm={submitDispute}
      />
      <ReviewModal
        open={modal === 'review'}
        order={order}
        loading={busy}
        onClose={closeModal}
        onConfirm={submitReview}
      />
    </div>
  );
}
