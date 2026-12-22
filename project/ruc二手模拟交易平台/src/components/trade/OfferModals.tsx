import { useEffect, useState } from 'react';
import { Check, Clock, Handshake, MessageSquareText, ShieldCheck, Undo2, X } from 'lucide-react';
import type { Offer } from '@shared/types';
import { POINT_RULES } from '@shared/constants';
import { Alert, Avatar, Button, Modal, Points, VerifiedMark } from '@/components/ui';
import { formatPoints } from '@/lib/format';
import { SafeImage } from './shared';

interface OfferModalBase {
  open: boolean;
  offer: Offer | null;
  loading: boolean;
  onClose: () => void;
}

function OfferSummary({ offer }: { offer: Offer }) {
  return (
    <div className="flex items-center gap-3 rounded-2xl border border-line/80 bg-cream/55 p-3">
      <SafeImage
        src={offer.listing.images[0]}
        alt={offer.listing.title}
        className="h-14 w-14 shrink-0 rounded-xl object-cover"
      />
      <div className="min-w-0 flex-1">
        <p className="clamp-1 font-serif text-[14px] font-semibold leading-snug text-ink">{offer.listing.title}</p>
        <p className="mt-1 text-[11px] text-muted">
          标价 {formatPoints(offer.listing.pricePoints)} 积分 · 报价 #{offer.id}
        </p>
      </div>
      <div className="shrink-0 text-right">
        <Points value={offer.amount} size="md" />
      </div>
    </div>
  );
}

function useResetError(open: boolean): [string, (value: string) => void] {
  const [error, setError] = useState('');
  useEffect(() => {
    if (open) setError('');
  }, [open]);
  return [error, setError];
}

/* -------------------------------------------------------------------------- */
/* Accept                                                                     */
/* -------------------------------------------------------------------------- */

export function AcceptOfferModal({
  open,
  offer,
  loading,
  onClose,
  onConfirm,
}: OfferModalBase & { onConfirm: () => Promise<string | null> }) {
  const [error, setError] = useResetError(open);
  if (!offer) return null;

  const fee = Math.floor(offer.amount * POINT_RULES.feeRate);
  const sellerReceives = offer.amount - fee;

  async function submit() {
    if (!offer) return;
    setError('');
    const message = await onConfirm();
    if (message) setError(message);
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="接受报价，生成订单"
      description="接受后系统会为买家生成一笔待支付订单，买家需在 15 分钟内完成支付。"
      size="md"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={loading} className="min-h-[42px]">
            再想想
          </Button>
          <Button onClick={() => void submit()} loading={loading} icon={<Check size={16} />} className="min-h-[42px]">
            接受报价并生成订单
          </Button>
        </>
      }
    >
      <div className="space-y-4 py-1">
        <OfferSummary offer={offer} />

        <div className="flex items-center gap-2.5 rounded-2xl border border-line/80 bg-card px-3.5 py-3">
          <Avatar user={offer.buyer} size="sm" />
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-1.5">
              <span className="truncate text-[13px] font-semibold text-ink">{offer.buyer.nickname}</span>
              {offer.buyer.verified ? <VerifiedMark /> : null}
            </div>
            <p className="mt-0.5 text-[11px] text-muted">
              {[offer.buyer.school, offer.buyer.degree].filter(Boolean).join(' · ') || '校园买家'}
            </p>
          </div>
          <span className="shrink-0 text-[11px] text-muted">报价买家</span>
        </div>

        {offer.message ? (
          <div className="rounded-2xl border border-line/70 bg-cream/50 px-3.5 py-3">
            <p className="flex items-center gap-1.5 text-[11px] text-muted">
              <MessageSquareText size={12} aria-hidden />
              买家留言
            </p>
            <p className="mt-1.5 whitespace-pre-wrap break-words text-[13px] leading-relaxed text-ink-soft">
              {offer.message}
            </p>
          </div>
        ) : null}

        <div className="rounded-2xl border border-line/80 bg-card p-4">
          <p className="eyebrow no-rule mb-3 text-[10px]">SETTLEMENT · 实收预览</p>
          <div className="space-y-2.5 text-[13px]">
            <div className="flex items-baseline justify-between gap-4">
              <span className="text-muted">成交积分（报价金额）</span>
              <span className="font-semibold tabular-nums text-ink">{formatPoints(offer.amount)} 积分</span>
            </div>
            <div className="flex items-baseline justify-between gap-4">
              <span className="text-muted">平台服务费（2%，由卖家承担）</span>
              <span className="tabular-nums text-ink-soft">− {formatPoints(fee)} 积分</span>
            </div>
            <div className="h-px bg-line/70" />
            <div className="flex items-baseline justify-between gap-4">
              <span className="font-medium text-ink-soft">预计实收</span>
              <span className="font-serif text-[18px] font-bold tabular-nums text-crimson-700">
                {formatPoints(sellerReceives)} 积分
              </span>
            </div>
          </div>
        </div>

        <Alert tone="warning" icon={<Clock size={15} />}>
          <p className="font-medium">接受后请注意：</p>
          <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs leading-relaxed">
            <li>订单按报价 {formatPoints(offer.amount)} 积分生成，买家需在 15 分钟内完成支付；</li>
            <li>商品会暂时锁定，这件商品的其他待回复报价将自动失效；</li>
            <li>若买家超时未支付，订单自动取消，商品会重新上架。</li>
          </ul>
        </Alert>

        <p className="flex items-start gap-1.5 text-[11px] leading-relaxed text-muted">
          <ShieldCheck size={13} className="mt-0.5 shrink-0" aria-hidden />
          若买家当前可用积分不足，接受会失败并提示你，报价仍保持「等待回复」。
        </p>

        {error ? <Alert tone="error">{error}</Alert> : null}
      </div>
    </Modal>
  );
}

/* -------------------------------------------------------------------------- */
/* Reject                                                                     */
/* -------------------------------------------------------------------------- */

export function RejectOfferModal({
  open,
  offer,
  loading,
  onClose,
  onConfirm,
}: OfferModalBase & { onConfirm: () => Promise<string | null> }) {
  const [error, setError] = useResetError(open);
  if (!offer) return null;

  async function submit() {
    setError('');
    const message = await onConfirm();
    if (message) setError(message);
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="拒绝这条报价？"
      description="拒绝后买家会收到通知，报价将标记为「已拒绝」。"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={loading} className="min-h-[42px]">
            再考虑一下
          </Button>
          <Button variant="danger" onClick={() => void submit()} loading={loading} icon={<X size={16} />} className="min-h-[42px]">
            确认拒绝
          </Button>
        </>
      }
    >
      <div className="space-y-4 py-1">
        <OfferSummary offer={offer} />
        <div className="flex items-center gap-2.5 rounded-2xl border border-line/80 bg-card px-3.5 py-3">
          <Avatar user={offer.buyer} size="sm" />
          <span className="min-w-0 flex-1 truncate text-[13px] font-semibold text-ink">{offer.buyer.nickname}</span>
          <span className="shrink-0 text-[11px] text-muted">报价买家</span>
        </div>
        {offer.message ? (
          <div className="rounded-2xl border border-line/70 bg-cream/50 px-3.5 py-3">
            <p className="text-[11px] text-muted">买家留言</p>
            <p className="mt-1.5 whitespace-pre-wrap break-words text-[13px] leading-relaxed text-ink-soft">
              {offer.message}
            </p>
          </div>
        ) : null}
        <Alert tone="warning" icon={<X size={15} />}>
          <p>拒绝后这条报价无法恢复。买家如果仍想购买，可以重新出价；商品会继续在售。</p>
        </Alert>
        {error ? <Alert tone="error">{error}</Alert> : null}
      </div>
    </Modal>
  );
}

/* -------------------------------------------------------------------------- */
/* Withdraw                                                                   */
/* -------------------------------------------------------------------------- */

export function WithdrawOfferModal({
  open,
  offer,
  loading,
  onClose,
  onConfirm,
}: OfferModalBase & { onConfirm: () => Promise<string | null> }) {
  const [error, setError] = useResetError(open);
  if (!offer) return null;

  async function submit() {
    setError('');
    const message = await onConfirm();
    if (message) setError(message);
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="撤回这条报价？"
      description="撤回后卖家将无法接受这条报价，操作不可恢复。"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={loading} className="min-h-[42px]">
            保留报价
          </Button>
          <Button variant="danger" onClick={() => void submit()} loading={loading} icon={<Undo2 size={16} />} className="min-h-[42px]">
            确认撤回
          </Button>
        </>
      }
    >
      <div className="space-y-4 py-1">
        <OfferSummary offer={offer} />
        <div className="flex items-center gap-2.5 rounded-2xl border border-line/80 bg-card px-3.5 py-3">
          <Avatar user={offer.seller} size="sm" />
          <div className="min-w-0 flex-1">
            <p className="truncate text-[13px] font-semibold text-ink">{offer.seller.nickname}</p>
            <p className="mt-0.5 text-[11px] text-muted">卖家</p>
          </div>
        </div>
        <Alert tone="warning" icon={<Handshake size={15} />}>
          <p>撤回后无法恢复。如果仍想购买，可以回到商品页重新出价，原报价不会保留。</p>
        </Alert>
        {error ? <Alert tone="error">{error}</Alert> : null}
      </div>
    </Modal>
  );
}
