import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Check,
  CircleAlert,
  Clock3,
  Gavel,
  HandCoins,
  Scale,
  Undo2,
} from 'lucide-react';
import type { AdminDispute, OrderDetail, OrderDetailResponse } from '@shared/types';
import { toast } from 'sonner';
import { api, errorMessage } from '@/lib/api';
import { cn } from '@/lib/cn';
import { formatDate, formatPoints } from '@/lib/format';
import { Alert, Button, Field, Modal, OrderStatusBadge, Skeleton, Textarea } from '@/components/ui';
import { AdminAvatar, CharCounter, DetailRow, SafeImage } from './AdminKit';
import { handleAdminError } from './hooks';
import { OrderParties, OrderTimeline } from './order-shared';
import { DisputeStatusBadge } from './status';

type Resolution = 'refund' | 'release';
type Step = 'form' | 'confirm';

const EMPTY_NOTE = '请填写至少 2 个字的仲裁说明';

export function DisputeDetailModal({
  dispute,
  open,
  onClose,
  onResolved,
}: {
  dispute: AdminDispute | null;
  open: boolean;
  onClose: () => void;
  onResolved: () => void;
}) {
  const navigate = useNavigate();
  const [step, setStep] = useState<Step>('form');
  const [resolution, setResolution] = useState<Resolution | null>(null);
  const [note, setNote] = useState('');
  const [errors, setErrors] = useState<{ resolution?: string; note?: string }>({});
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const [order, setOrder] = useState<OrderDetail | null>(null);
  const [orderLoading, setOrderLoading] = useState(false);
  const [orderError, setOrderError] = useState<string | null>(null);
  const [orderNonce, setOrderNonce] = useState(0);

  const disputeId = dispute?.id ?? null;
  const orderId = dispute?.orderId ?? null;

  // Reset the arbitration flow whenever a different dispute is opened.
  useEffect(() => {
    if (!open || disputeId === null) return;
    setStep('form');
    setResolution(null);
    setNote('');
    setErrors({});
    setSubmitError(null);
    setSubmitting(false);
  }, [open, disputeId]);

  // Fetch the full order (events, handover info) for context.
  useEffect(() => {
    if (!open || orderId === null) return;
    let active = true;
    setOrder(null);
    setOrderError(null);
    setOrderLoading(true);

    void (async () => {
      try {
        const res = await api<OrderDetailResponse>(`/orders/${orderId}`);
        if (!active) return;
        setOrder(res.order);
      } catch (err) {
        if (!active) return;
        setOrderError(errorMessage(err));
        handleAdminError(err, navigate);
      } finally {
        if (active) setOrderLoading(false);
      }
    })();

    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, orderId, orderNonce]);

  if (!dispute) {
    return (
      <Modal open={false} onClose={onClose} title="纠纷处理" size="xl">
        <div />
      </Modal>
    );
  }

  const isOpen = dispute.status === 'open';
  const isRefund = dispute.status === 'resolved_refund';
  const trimmedNote = note.trim();

  const close = () => {
    if (submitting) return;
    onClose();
  };

  const selectResolution = (next: Resolution) => {
    setResolution(next);
    setErrors((prev) => ({ ...prev, resolution: undefined }));
    setSubmitError(null);
  };

  const goConfirm = () => {
    const nextErrors: { resolution?: string; note?: string } = {};
    if (!resolution) nextErrors.resolution = '请选择一种裁决结果';
    if (trimmedNote.length < 2) nextErrors.note = EMPTY_NOTE;
    else if (trimmedNote.length > 200) nextErrors.note = '仲裁说明不能超过 200 字';
    setErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) return;
    setSubmitError(null);
    setStep('confirm');
  };

  const submitResolve = async () => {
    if (!resolution || submitting) return;
    setSubmitting(true);
    setSubmitError(null);
    try {
      await api(`/admin/disputes/${dispute.id}/resolve`, {
        method: 'POST',
        body: { resolution, note: trimmedNote },
      });
      toast.success(
        resolution === 'refund'
          ? '已裁定退款给买家，订单已退款'
          : '已裁定放款给卖家，订单已完成',
      );
      onResolved();
      onClose();
    } catch (err) {
      setSubmitError(errorMessage(err));
      handleAdminError(err, navigate);
    } finally {
      setSubmitting(false);
    }
  };

  const orderSummary = dispute.order;
  const refundAmount = formatPoints(orderSummary.amountPoints);
  const feeAmount = formatPoints(order?.feePoints ?? orderSummary.feePoints);
  const receiveAmount = formatPoints(order?.sellerReceives ?? orderSummary.sellerReceives);

  const footer =
    isOpen && step === 'confirm' ? (
      <>
        <Button
          variant="secondary"
          className="min-h-10"
          onClick={() => {
            setStep('form');
            setSubmitError(null);
          }}
          disabled={submitting}
        >
          返回修改
        </Button>
        <Button
          variant={resolution === 'refund' ? 'danger' : 'success'}
          className="min-h-10"
          loading={submitting}
          onClick={() => void submitResolve()}
        >
          {resolution === 'refund' ? '确认退款给买家' : '确认放款给卖家'}
        </Button>
      </>
    ) : (
      <>
        <Button variant="secondary" className="min-h-10" onClick={close} disabled={submitting}>
          关闭
        </Button>
        {isOpen ? (
          <Button
            variant="primary"
            className="min-h-10"
            icon={<Gavel size={14} />}
            onClick={goConfirm}
          >
            下一步：确认裁决
          </Button>
        ) : null}
      </>
    );

  return (
    <Modal
      open={open}
      onClose={close}
      title={isOpen ? '纠纷处理' : '纠纷详情'}
      description={`纠纷 #${dispute.id} · 订单 ${orderSummary.orderNo} · ${formatDate(dispute.createdAt, 'YYYY年M月D日 HH:mm')} 发起`}
      size="xl"
      footer={footer}
    >
      {isOpen && step === 'confirm' && resolution ? (
        /* ----------------------------- Confirm step ----------------------------- */
        <div className="space-y-4 pb-1">
          <div className="rounded-[22px] border border-line/80 bg-cream/45 p-5">
            <div className="flex items-center gap-3">
              <div
                className={cn(
                  'grid h-12 w-12 shrink-0 place-items-center rounded-2xl',
                  resolution === 'refund'
                    ? 'bg-crimson-50 text-crimson-700'
                    : 'bg-sage-soft text-sage',
                )}
              >
                {resolution === 'refund' ? <Undo2 size={21} /> : <HandCoins size={21} />}
              </div>
              <div>
                <div className="text-[9.5px] font-semibold uppercase tracking-[0.18em] text-muted">
                  确认仲裁结果
                </div>
                <h3 className="mt-0.5 font-serif text-[22px] font-bold text-ink">
                  {resolution === 'refund' ? '退款给买家' : '放款给卖家'}
                </h3>
              </div>
            </div>

            <div className="mt-4 rounded-2xl border border-line/70 bg-card p-4 text-[13px] leading-[1.85] text-ink-soft">
              {resolution === 'refund' ? (
                <>
                  将买家被冻结的 <b className="font-semibold text-ink">{refundAmount}</b>{' '}
                  积分全额退回其可用余额；订单状态转为「已退款」，相关商品重新上架为「在售」。
                  买家可再次购买或另作安排。
                </>
              ) : (
                <>
                  将从买家冻结积分中扣除平台手续费{' '}
                  <b className="font-semibold text-ink">{feeAmount}</b> 积分，把{' '}
                  <b className="font-semibold text-ink">{receiveAmount}</b>{' '}
                  积分结算至卖家可用余额；订单状态转为「已完成」，商品标记为「已售出」。
                </>
              )}
            </div>

            <Alert tone="warning" className="mt-3">
              此操作不可撤销。确认后将实时变更订单、商品与双方积分，并通知买卖双方、写入审计日志。
            </Alert>

            <div className="mt-4 rounded-2xl border border-line/70 bg-card p-3.5">
              <div className="text-[9.5px] font-semibold uppercase tracking-[0.16em] text-muted">
                仲裁说明
              </div>
              <p className="mt-1.5 whitespace-pre-wrap break-words text-[12.5px] leading-relaxed text-ink-soft">
                {trimmedNote}
              </p>
            </div>

            {submitError ? (
              <Alert tone="error" className="mt-3">
                {submitError}
              </Alert>
            ) : null}
          </div>

          <div className="rounded-2xl border border-line/70 bg-cream/35 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2 text-[12px] text-muted">
              <span className="font-medium text-ink-soft">
                申请人 {dispute.applicantName || dispute.applicant.nickname}
              </span>
              <span className="tabular-nums">订单 #{orderSummary.id}</span>
            </div>
            <p className="mt-2 text-[13px] font-medium leading-relaxed text-ink">
              {dispute.reason}
            </p>
            {dispute.description ? (
              <p className="mt-1 text-[12px] leading-relaxed text-ink-soft">{dispute.description}</p>
            ) : null}
          </div>
        </div>
      ) : (
        /* ------------------------- Read / form step ------------------------- */
        <div className="space-y-4 pb-1">
          {/* Dispute + order summary */}
          <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.02fr)]">
            <section className="rounded-[22px] border border-line/80 bg-cream/45 p-4 sm:p-5">
              <div className="flex items-start justify-between gap-3">
                <div className="flex min-w-0 items-center gap-3">
                  <AdminAvatar user={dispute.applicant} size="md" />
                  <div className="min-w-0">
                    <div className="truncate text-[13px] font-medium text-ink">
                      {dispute.applicantName || dispute.applicant.nickname}
                    </div>
                    <div className="mt-0.5 truncate text-[11px] text-muted">
                      {[dispute.applicant.school, dispute.applicant.degree]
                        .filter(Boolean)
                        .join(' · ') || '申请人'}
                    </div>
                  </div>
                </div>
                <DisputeStatusBadge status={dispute.status} />
              </div>

              <div className="mt-4">
                <div className="text-[9.5px] font-semibold uppercase tracking-[0.16em] text-muted">
                  纠纷原因
                </div>
                <h3 className="mt-1.5 font-serif text-[20px] font-bold leading-snug text-ink">
                  {dispute.reason}
                </h3>
                <div className="mt-2 whitespace-pre-wrap break-words rounded-2xl border border-line/70 bg-card p-3.5 text-[12.5px] leading-[1.85] text-ink-soft">
                  {dispute.description || '申请人未填写详细情况说明。'}
                </div>
              </div>

              <div className="mt-3.5 flex items-center gap-1.5 text-[10.5px] text-muted">
                <Clock3 size={12} aria-hidden />
                发起于 {formatDate(dispute.createdAt, 'YYYY年M月D日 HH:mm')}
              </div>

              {!isOpen ? (
                <div
                  className={cn(
                    'mt-4 rounded-2xl border p-4',
                    isRefund
                      ? 'border-sky-soft bg-sky-soft/40'
                      : 'border-sage-soft bg-sage-soft/45',
                  )}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 text-[12.5px] font-semibold text-ink">
                      {isRefund ? <Undo2 size={15} /> : <HandCoins size={15} />}
                      已裁决：{isRefund ? '退款给买家' : '放款给卖家'}
                    </span>
                    <span className="text-[10.5px] tabular-nums text-muted">
                      {formatDate(dispute.resolvedAt, 'YYYY年M月D日 HH:mm')}
                    </span>
                  </div>
                  <p className="mt-2 whitespace-pre-wrap break-words text-[12.5px] leading-relaxed text-ink-soft">
                    {dispute.resolutionNote || '管理员未填写处理说明。'}
                  </p>
                  <div className="mt-2 text-[10.5px] text-muted">
                    {isRefund
                      ? '买家冻结积分已退回可用余额，商品已重新上架。'
                      : '已扣除手续费并结算给卖家，商品已标记售出。'}
                    {dispute.resolvedBy ? ` · 处理管理员 #${dispute.resolvedBy}` : ''}
                  </div>
                </div>
              ) : null}
            </section>

            {/* Related order summary */}
            <section className="rounded-[22px] border border-line/80 bg-cream/45 p-4 sm:p-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-[10.5px] font-semibold uppercase tracking-[0.15em] text-muted">
                  关联订单
                </h3>
                <div className="flex items-center gap-2">
                  <OrderStatusBadge status={orderSummary.status} />
                  <span className="font-mono text-[10.5px] text-muted">#{orderSummary.id}</span>
                </div>
              </div>

              <div className="mt-3 flex items-center gap-3 rounded-2xl border border-line/70 bg-card p-3">
                <SafeImage
                  src={orderSummary.listing.images?.[0]}
                  alt={orderSummary.listing.title}
                  className="h-14 w-14 rounded-[14px]"
                />
                <div className="min-w-0 flex-1">
                  <p className="line-clamp-2 text-[13px] font-medium leading-snug text-ink">
                    {orderSummary.listing.title}
                  </p>
                  <p className="mt-1 truncate font-mono text-[10.5px] text-muted">
                    {orderSummary.orderNo}
                  </p>
                </div>
              </div>

              <div className="mt-3 grid grid-cols-3 gap-2 rounded-2xl border border-line/70 bg-card p-3">
                <div>
                  <div className="text-[10px] text-muted">成交积分</div>
                  <div className="mt-1 font-serif text-[18px] font-bold tabular-nums text-crimson-700">
                    {formatPoints(orderSummary.amountPoints)}
                  </div>
                </div>
                <div>
                  <div className="text-[10px] text-muted">平台手续费</div>
                  <div className="mt-1 font-serif text-[18px] font-bold tabular-nums text-ink">
                    {formatPoints(order?.feePoints ?? orderSummary.feePoints)}
                  </div>
                </div>
                <div>
                  <div className="text-[10px] text-muted">卖家实收</div>
                  <div className="mt-1 font-serif text-[18px] font-bold tabular-nums text-sage">
                    {formatPoints(order?.sellerReceives ?? orderSummary.sellerReceives)}
                  </div>
                </div>
              </div>

              <div className="mt-2.5">
                <OrderParties order={orderSummary} />
              </div>

              <div className="mt-2.5 rounded-2xl border border-line/70 bg-card px-3.5 py-1">
                <DetailRow label="下单时间">
                  {formatDate(orderSummary.createdAt, 'YYYY年M月D日 HH:mm')}
                </DetailRow>
                <DetailRow label="商品编号">#{orderSummary.listing.id}</DetailRow>
                <DetailRow label="当前订单状态">
                  <OrderStatusBadge status={orderSummary.status} />
                </DetailRow>
              </div>
            </section>
          </div>

          {/* Order timeline */}
          <section>
            <h3 className="mb-2.5 flex items-center gap-1.5 text-[10.5px] font-semibold uppercase tracking-[0.15em] text-muted">
              <Clock3 size={13} aria-hidden />
              订单事件时间线
            </h3>
            {orderLoading ? (
              <div
                className="space-y-4 rounded-2xl border border-line/70 bg-cream/30 p-4"
                aria-busy="true"
                aria-label="正在加载订单事件"
              >
                {[0, 1, 2].map((item) => (
                  <div key={item} className="flex gap-3">
                    <Skeleton className="h-3.5 w-3.5 shrink-0 rounded-full" />
                    <div className="flex-1 space-y-2">
                      <Skeleton className="h-3 w-1/3" />
                      <Skeleton className="h-2.5 w-2/3" />
                    </div>
                  </div>
                ))}
              </div>
            ) : orderError ? (
              <Alert tone="error">
                订单事件加载失败：{orderError}
                <button
                  type="button"
                  onClick={() => setOrderNonce((value) => value + 1)}
                  className="ml-1.5 font-semibold underline underline-offset-2"
                >
                  重新加载
                </button>
              </Alert>
            ) : order ? (
              <div className="rounded-2xl border border-line/70 bg-cream/30 p-4">
                <OrderTimeline events={order.events} />
              </div>
            ) : null}
          </section>

          {/* Arbitration form */}
          {isOpen ? (
            <section className="rounded-[22px] border border-line/80 bg-card p-4 sm:p-5">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <h3 className="flex items-center gap-2 font-serif text-[17px] font-bold text-ink">
                    <Gavel size={16} className="text-crimson-700" aria-hidden />
                    仲裁裁决
                  </h3>
                  <p className="mt-1 text-[11.5px] leading-relaxed text-muted">
                    请选择退款或放款，并填写仲裁说明。提交后会先进入确认页，确认后不可撤销。
                  </p>
                </div>
                <Scale size={22} className="hidden shrink-0 text-line-strong sm:block" aria-hidden />
              </div>

              <div
                className="mt-3.5 grid gap-2.5 sm:grid-cols-2"
                role="radiogroup"
                aria-label="裁决结果"
              >
                <button
                  type="button"
                  role="radio"
                  aria-checked={resolution === 'refund'}
                  onClick={() => selectResolution('refund')}
                  className={cn(
                    'rounded-2xl border p-3.5 text-left transition',
                    resolution === 'refund'
                      ? 'border-crimson-600 bg-crimson-50/70 ring-2 ring-crimson-600/15'
                      : 'border-line bg-cream/35 hover:border-line-strong hover:bg-cream/60',
                  )}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="flex items-center gap-2 text-[13px] font-semibold text-ink">
                      <span className="grid h-8 w-8 place-items-center rounded-xl bg-card text-crimson-700 shadow-[0_8px_18px_-14px_rgba(62,39,23,.6)]">
                        <Undo2 size={15} aria-hidden />
                      </span>
                      退款给买家
                    </span>
                    <span
                      className={cn(
                        'grid h-5 w-5 shrink-0 place-items-center rounded-full border',
                        resolution === 'refund'
                          ? 'border-crimson-600 bg-crimson-600 text-white'
                          : 'border-line-strong text-transparent',
                      )}
                      aria-hidden
                    >
                      <Check size={12} />
                    </span>
                  </div>
                  <p className="mt-2 text-[11.5px] leading-relaxed text-muted">
                    冻结积分 <b className="font-semibold text-ink-soft">{refundAmount}</b>{' '}
                    退回买家可用余额；订单转为「已退款」，商品重新上架为「在售」。
                  </p>
                </button>

                <button
                  type="button"
                  role="radio"
                  aria-checked={resolution === 'release'}
                  onClick={() => selectResolution('release')}
                  className={cn(
                    'rounded-2xl border p-3.5 text-left transition',
                    resolution === 'release'
                      ? 'border-sage bg-sage-soft/80 ring-2 ring-sage/20'
                      : 'border-line bg-cream/35 hover:border-line-strong hover:bg-cream/60',
                  )}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="flex items-center gap-2 text-[13px] font-semibold text-ink">
                      <span className="grid h-8 w-8 place-items-center rounded-xl bg-card text-sage shadow-[0_8px_18px_-14px_rgba(62,39,23,.6)]">
                        <HandCoins size={15} aria-hidden />
                      </span>
                      放款给卖家
                    </span>
                    <span
                      className={cn(
                        'grid h-5 w-5 shrink-0 place-items-center rounded-full border',
                        resolution === 'release'
                          ? 'border-sage bg-sage text-white'
                          : 'border-line-strong text-transparent',
                      )}
                      aria-hidden
                    >
                      <Check size={12} />
                    </span>
                  </div>
                  <p className="mt-2 text-[11.5px] leading-relaxed text-muted">
                    扣除手续费 <b className="font-semibold text-ink-soft">{feeAmount}</b>{' '}
                    后结算 <b className="font-semibold text-ink-soft">{receiveAmount}</b>{' '}
                    给卖家；订单完成，商品标记「已售出」。
                  </p>
                </button>
              </div>
              {errors.resolution ? (
                <p className="field-error flex items-center gap-1">
                  <CircleAlert size={12} aria-hidden />
                  {errors.resolution}
                </p>
              ) : null}

              <div className="mt-4">
                <Field
                  label="仲裁说明"
                  htmlFor="dispute-resolution-note"
                  required
                  error={errors.note}
                  hint="2–200 字。将同步给买卖双方，并写入审计日志。"
                >
                  <Textarea
                    id="dispute-resolution-note"
                    value={note}
                    onChange={(event) => {
                      setNote(event.target.value);
                      setErrors((prev) => ({ ...prev, note: undefined }));
                      setSubmitError(null);
                    }}
                    maxLength={200}
                    placeholder="请写明裁决依据与处理安排，例如：经核实卖家未能按约交付，退回买家冻结积分，商品重新上架。"
                    aria-invalid={Boolean(errors.note)}
                    style={{ minHeight: 104 }}
                  />
                </Field>
                <CharCounter value={note} max={200} />
              </div>

              {submitError ? (
                <Alert tone="error" className="mt-3">
                  {submitError}
                </Alert>
              ) : null}
            </section>
          ) : null}
        </div>
      )}
    </Modal>
  );
}
