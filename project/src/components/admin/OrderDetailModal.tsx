import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Clock3, Info, Package, Scale } from 'lucide-react';
import type { OrderDetail, OrderDetailResponse } from '@shared/types';
import { TRADE_METHOD_LABELS } from '@shared/constants';
import { api, errorMessage } from '@/lib/api';
import { formatDate, formatPoints } from '@/lib/format';
import { Alert, Button, Modal, OrderStatusBadge, Skeleton } from '@/components/ui';
import { DetailRow, ErrorState } from './AdminKit';
import { handleAdminError } from './hooks';
import { OrderParties, OrderProductCard, OrderTimeline } from './order-shared';
import { DisputeStatusBadge } from './status';

function OrderDetailSkeleton() {
  return (
    <div className="space-y-4 py-1" aria-busy="true" aria-label="正在加载订单详情">
      <div className="rounded-[20px] border border-line/70 bg-cream/40 p-4 sm:p-5">
        <div className="flex items-start justify-between gap-4">
          <div className="space-y-2.5">
            <Skeleton className="h-2.5 w-24" />
            <Skeleton className="h-4 w-44" />
            <Skeleton className="h-2.5 w-32" />
          </div>
          <Skeleton className="h-6 w-16 rounded-full" />
        </div>
        <div className="mt-4 grid grid-cols-3 gap-3 border-t border-line/60 pt-4">
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
        </div>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-2.5">
          <Skeleton className="h-2.5 w-20" />
          <Skeleton className="h-20 w-full rounded-2xl" />
          <Skeleton className="h-24 w-full rounded-2xl" />
        </div>
        <div className="space-y-2.5">
          <Skeleton className="h-2.5 w-20" />
          <Skeleton className="h-24 w-full rounded-2xl" />
          <Skeleton className="h-24 w-full rounded-2xl" />
        </div>
      </div>
      <div className="space-y-2.5">
        <Skeleton className="h-2.5 w-28" />
        <Skeleton className="h-36 w-full rounded-2xl" />
      </div>
    </div>
  );
}

export function OrderDetailModal({
  orderId,
  open,
  onClose,
}: {
  orderId: number | null;
  open: boolean;
  onClose: () => void;
}) {
  const [order, setOrder] = useState<OrderDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [nonce, setNonce] = useState(0);
  const navigate = useNavigate();

  useEffect(() => {
    if (!open || orderId === null) return;
    let active = true;
    setLoading(true);
    setError(null);
    setOrder(null);

    void (async () => {
      try {
        const res = await api<OrderDetailResponse>(`/orders/${orderId}`);
        if (!active) return;
        setOrder(res.order);
      } catch (err) {
        if (!active) return;
        setError(errorMessage(err));
        handleAdminError(err, navigate);
      } finally {
        if (active) setLoading(false);
      }
    })();

    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, orderId, nonce]);

  const close = () => {
    setOrder(null);
    setError(null);
    onClose();
  };

  const shown = order && orderId !== null && order.id === orderId ? order : null;
  const showSkeleton = loading || (!shown && !error);

  const facts: { label: string; value: string }[] = [];
  if (shown) {
    if (shown.status === 'pending_payment' && shown.expiresAt) {
      facts.push({ label: '支付截止', value: shown.expiresAt });
    }
    if (shown.paidAt) facts.push({ label: '支付时间', value: shown.paidAt });
    if (shown.handedOverAt) facts.push({ label: '交接时间', value: shown.handedOverAt });
    if (shown.status === 'pending_confirm' && shown.autoConfirmAt) {
      facts.push({ label: '自动确认', value: shown.autoConfirmAt });
    }
    if (shown.confirmedAt) facts.push({ label: '确认完成', value: shown.confirmedAt });
    if (shown.cancelledAt) facts.push({ label: '取消时间', value: shown.cancelledAt });
  }

  return (
    <Modal
      open={open}
      onClose={close}
      title="订单详情"
      description={
        shown
          ? `订单号 ${shown.orderNo} · 创建于 ${formatDate(shown.createdAt, 'YYYY年M月D日 HH:mm')}`
          : '查看订单金额、交易双方与完整事件时间线'
      }
      size="lg"
      footer={
        <>
          {shown?.dispute?.status === 'open' ? (
            <Link to="/admin/disputes?status=open" onClick={close} className="btn btn-soft btn-sm min-h-10">
              前往纠纷处理
            </Link>
          ) : null}
          <Button variant="secondary" className="min-h-10" onClick={close}>
            关闭
          </Button>
        </>
      }
    >
      {showSkeleton ? (
        <OrderDetailSkeleton />
      ) : error ? (
        <div className="py-2">
          <ErrorState
            title="订单详情加载失败"
            message={error}
            onRetry={() => setNonce((value) => value + 1)}
          />
        </div>
      ) : shown ? (
        <div className="space-y-5 pb-1">
          {/* Summary */}
          <section className="rounded-[20px] border border-line/80 bg-cream/50 p-4 sm:p-5">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="text-[9.5px] font-semibold uppercase tracking-[0.18em] text-muted">
                  Order No.
                </div>
                <div className="mt-1 break-all font-mono text-[15px] font-semibold tracking-tight text-ink">
                  {shown.orderNo}
                </div>
                <div className="mt-1 text-[11px] text-muted">
                  创建于 {formatDate(shown.createdAt, 'YYYY年M月D日 HH:mm')}
                </div>
              </div>
              <div className="flex flex-col items-end gap-2">
                <OrderStatusBadge status={shown.status} />
                <span className="text-[10.5px] tabular-nums text-muted">订单 #{shown.id}</span>
              </div>
            </div>

            <div className="mt-4 grid grid-cols-3 gap-3 border-t border-line/70 pt-3.5">
              <div>
                <div className="text-[10px] text-muted">成交积分</div>
                <div className="mt-1 font-serif text-[20px] font-bold tabular-nums leading-none text-crimson-700 sm:text-[22px]">
                  {formatPoints(shown.amountPoints)}
                </div>
              </div>
              <div>
                <div className="text-[10px] text-muted">平台手续费</div>
                <div className="mt-1 font-serif text-[20px] font-bold tabular-nums leading-none text-ink sm:text-[22px]">
                  {formatPoints(shown.feePoints)}
                </div>
              </div>
              <div>
                <div className="text-[10px] text-muted">卖家实收</div>
                <div className="mt-1 font-serif text-[20px] font-bold tabular-nums leading-none text-sage sm:text-[22px]">
                  {formatPoints(shown.sellerReceives)}
                </div>
              </div>
            </div>
            <p className="mt-3 text-[10.5px] leading-relaxed text-muted">
              平台手续费按成交积分的 2% 计提，卖家实收 = 成交积分 − 手续费。
            </p>
          </section>

          {/* Product + parties */}
          <div className="grid gap-4 lg:grid-cols-[minmax(0,1.08fr)_minmax(0,0.92fr)]">
            <section className="space-y-2.5">
              <h3 className="flex items-center gap-1.5 text-[10.5px] font-semibold uppercase tracking-[0.15em] text-muted">
                <Package size={13} aria-hidden />
                商品与交接
              </h3>
              <OrderProductCard order={shown} />
              <div className="rounded-2xl border border-line/70 bg-cream/30 px-3.5 py-1">
                <DetailRow label="商品编号">#{shown.listing.id}</DetailRow>
                <DetailRow label="成色">{shown.listing.condition || '—'}</DetailRow>
                <DetailRow label="交易方式">
                  {TRADE_METHOD_LABELS[shown.listing.tradeMethod] ?? shown.listing.tradeMethod}
                </DetailRow>
                <DetailRow label="面交地点">
                  {shown.handoverLocation || shown.listing.pickupLocation || '双方自行协商'}
                </DetailRow>
              </div>
            </section>

            <section className="space-y-2.5">
              <h3 className="flex items-center gap-1.5 text-[10.5px] font-semibold uppercase tracking-[0.15em] text-muted">
                <Clock3 size={13} aria-hidden />
                交易双方与关键时间
              </h3>
              <OrderParties order={shown} />
              {facts.length > 0 ? (
                <div className="rounded-2xl border border-line/70 bg-cream/30 px-3.5 py-1">
                  {facts.map((fact) => (
                    <DetailRow key={fact.label} label={fact.label}>
                      {formatDate(fact.value, 'M月D日 HH:mm')}
                    </DetailRow>
                  ))}
                </div>
              ) : null}
            </section>
          </div>

          {shown.cancelReason ? (
            <Alert tone="info">取消原因：{shown.cancelReason}</Alert>
          ) : null}

          {shown.dispute ? (
            <section className="rounded-2xl border border-gold-soft bg-gold-soft/30 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="flex items-center gap-2 font-serif text-[15px] font-bold text-ink">
                  <Scale size={15} className="text-[#9f5c27]" aria-hidden />
                  售后纠纷
                </h3>
                <DisputeStatusBadge status={shown.dispute.status} />
              </div>
              <div className="mt-3 grid gap-x-6 gap-y-1.5 text-[12.5px] leading-relaxed sm:grid-cols-2">
                <div>
                  <span className="text-muted">申请原因：</span>
                  <span className="text-ink-soft">{shown.dispute.reason}</span>
                </div>
                <div>
                  <span className="text-muted">申请人：</span>
                  <span className="text-ink-soft">
                    {shown.dispute.applicantName || `用户 #${shown.dispute.applicantId}`}
                  </span>
                </div>
                <div className="sm:col-span-2">
                  <span className="text-muted">情况说明：</span>
                  <span className="text-ink-soft">{shown.dispute.description || '未填写'}</span>
                </div>
                {shown.dispute.resolutionNote ? (
                  <div className="sm:col-span-2">
                    <span className="text-muted">处理说明：</span>
                    <span className="text-ink-soft">{shown.dispute.resolutionNote}</span>
                  </div>
                ) : null}
              </div>
            </section>
          ) : null}

          {/* Timeline */}
          <section>
            <h3 className="mb-2.5 flex items-center gap-1.5 text-[10.5px] font-semibold uppercase tracking-[0.15em] text-muted">
              <Clock3 size={13} aria-hidden />
              订单事件时间线
            </h3>
            <div className="rounded-2xl border border-line/70 bg-cream/30 p-4">
              <OrderTimeline events={shown.events} />
            </div>
          </section>

          <p className="flex items-start gap-1.5 text-[11px] leading-relaxed text-muted">
            <Info size={13} className="mt-0.5 shrink-0" aria-hidden />
            订单流转由买卖双方在订单页完成；如遇售后争议，请前往「纠纷处理」进行仲裁。
          </p>
        </div>
      ) : null}
    </Modal>
  );
}
