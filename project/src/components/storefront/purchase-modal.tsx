import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Clock3, Coins, MapPin, Plus, ShieldCheck } from 'lucide-react';
import { toast } from 'sonner';
import { POINT_RULES } from '@shared/constants';
import type { ListingDetail, OrderDetail } from '@shared/types';
import { Alert, Button, Modal, Points } from '@/components/ui';
import { api, errorMessage } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { cn } from '@/lib/cn';
import { formatPoints } from '@/lib/format';
import { SmartImage } from './smart-image';

export interface PurchaseModalProps {
  open: boolean;
  listing: ListingDetail;
  onClose: () => void;
  /** Called when POST /orders fails, so the page can refresh a stale listing. */
  onListingStale?: () => void;
}

/**
 * Purchase confirmation dialog.
 * Flow: POST /orders {listingId} → POST /orders/:id/pay → refresh() → /me/orders/:orderId.
 * If the order was created but payment failed (e.g. insufficient points), the
 * user is sent to the pending-payment order detail so they can retry there.
 */
export function PurchaseModal({ open, listing, onClose, onListingStale }: PurchaseModalProps) {
  const { user, refresh } = useAuth();
  const navigate = useNavigate();
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!open) return;
    setSubmitting(false);
    setError('');
  }, [open, listing.id]);

  if (!user) return null;

  const available = user.points?.available ?? 0;
  const shortfall = Math.max(0, listing.pricePoints - available);
  const afterBalance = available - listing.pricePoints;
  const blocked = shortfall > 0;

  async function handleConfirm() {
    if (submitting || blocked) return;
    setSubmitting(true);
    setError('');
    let orderId: number | null = null;
    try {
      const created = await api<{ order: OrderDetail }>('/orders', {
        method: 'POST',
        body: { listingId: listing.id },
      });
      orderId = created.order.id;
      await api<{ order: OrderDetail }>(`/orders/${orderId}/pay`, { method: 'POST' });
      toast.success('支付成功，积分已由平台托管');
      await refresh();
      onClose();
      navigate(`/me/orders/${orderId}`);
    } catch (err) {
      const msg = errorMessage(err);
      if (orderId === null) {
        setError(msg);
        toast.error(msg);
        onListingStale?.();
        setSubmitting(false);
      } else {
        toast.error(`${msg} 订单已为你保留，可前往订单详情继续支付`);
        await refresh();
        onClose();
        navigate(`/me/orders/${orderId}`);
      }
    }
  }

  return (
    <Modal
      open={open}
      onClose={submitting ? () => undefined : onClose}
      title="确认兑换这件好物"
      description="核对积分与托管说明，支付后就可以和卖家约时间交接了。"
      size="md"
      footer={
        blocked ? (
          <>
            <Button variant="ghost" onClick={onClose} disabled={submitting}>
              再想想
            </Button>
            <Link to="/me/points" className="btn btn-secondary" onClick={onClose}>
              <Coins size={15} /> 去赚积分
            </Link>
            <Link to="/publish" className="btn btn-primary" onClick={onClose}>
              <Plus size={15} /> 发布闲置
            </Link>
          </>
        ) : (
          <>
            <Button variant="ghost" onClick={onClose} disabled={submitting}>
              再想想
            </Button>
            <Button
              onClick={() => void handleConfirm()}
              loading={submitting}
              icon={<ShieldCheck size={16} />}
            >
              {submitting ? '正在锁定并支付…' : `确认支付 ${formatPoints(listing.pricePoints)} 积分`}
            </Button>
          </>
        )
      }
    >
      <div className="space-y-4 py-1">
        {/* item */}
        <div className="flex items-center gap-3 rounded-[20px] border border-line/80 bg-cream/55 p-3">
          <div className="h-[68px] w-[84px] shrink-0 overflow-hidden rounded-[14px] bg-[#e9e1d4]">
            <SmartImage src={listing.images?.[0]} alt={listing.title} className="h-full w-full object-cover" />
          </div>
          <div className="min-w-0 flex-1">
            <p className="text-[10.5px] font-semibold tracking-wide text-crimson-700">
              {listing.category.name} · {listing.condition}
            </p>
            <p className="clamp-2 mt-1 font-serif text-[15px] font-bold leading-snug text-ink">{listing.title}</p>
            <p className="mt-1 inline-flex items-center gap-1 text-[11px] text-muted">
              <MapPin size={11} aria-hidden />
              <span className="truncate">
                {listing.campus}
                {listing.pickupLocation ? ` · ${listing.pickupLocation}` : ''}
              </span>
            </p>
          </div>
          <Points value={listing.pricePoints} size="md" className="shrink-0" />
        </div>

        {/* balance */}
        <div className="overflow-hidden rounded-[20px] border border-line/80">
          <div className="flex items-center justify-between px-4 py-2.5 text-[12.5px]">
            <span className="text-muted">当前可用积分</span>
            <span className="font-serif text-[16px] font-semibold tabular-nums text-ink">{formatPoints(available)}</span>
          </div>
          <div className="flex items-center justify-between border-t border-line/60 bg-cream/40 px-4 py-2.5 text-[12.5px]">
            <span className="text-muted">本单支付（进入平台托管）</span>
            <span className="font-serif text-[16px] font-semibold tabular-nums text-crimson-700">
              − {formatPoints(listing.pricePoints)}
            </span>
          </div>
          <div
            className={cn(
              'flex items-center justify-between border-t border-line/60 px-4 py-3',
              blocked ? 'bg-crimson-50/70' : 'bg-sage-soft/40',
            )}
          >
            <span className={cn('text-[12.5px]', blocked ? 'font-medium text-crimson-800' : 'text-ink-soft')}>
              {blocked ? '还差积分' : '支付后可用余额'}
            </span>
            <span
              className={cn(
                'font-serif text-[18px] font-bold tabular-nums',
                blocked ? 'text-crimson-700' : 'text-sage',
              )}
            >
              {blocked ? formatPoints(shortfall) : formatPoints(Math.max(0, afterBalance))}
            </span>
          </div>
        </div>

        {blocked ? (
          <Alert tone="warning">
            可用积分不足，还差 <b className="font-semibold">{formatPoints(shortfall)}</b> 积分。可以先每日签到赚积分，或发布一件闲置；也可以先到「我的积分」看看获取方式。
          </Alert>
        ) : null}

        {/* escrow */}
        <div className="flex items-start gap-3 rounded-[20px] border border-sage-soft bg-sage-soft/35 p-4">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-card text-sage shadow-[0_8px_18px_-14px_rgba(62,39,23,.6)]">
            <ShieldCheck size={17} aria-hidden />
          </span>
          <div className="min-w-0">
            <p className="text-[12.5px] font-semibold text-ink">积分先托管，确认收货再到账</p>
            <p className="mt-1 text-[11.5px] leading-[1.85] text-muted">
              支付后，{formatPoints(listing.pricePoints)} 积分会从你的可用余额转入冻结余额，卖家不会立刻收到。等你当面验货并确认收货后，平台再将积分结算给卖家；若取消订单或发生纠纷，会按规则原路退回。
            </p>
          </div>
        </div>

        <ol className="flex flex-wrap items-center gap-x-2 gap-y-1.5 rounded-2xl bg-cream/50 px-4 py-3 text-[11px] text-ink-soft">
          <li className="inline-flex items-center gap-1.5">
            <span className="grid h-5 w-5 place-items-center rounded-full bg-ink text-[9px] font-bold text-cream">1</span>
            支付并锁定商品
          </li>
          <li className="text-line-strong" aria-hidden>
            →
          </li>
          <li className="inline-flex items-center gap-1.5">
            <span className="grid h-5 w-5 place-items-center rounded-full bg-ink text-[9px] font-bold text-cream">2</span>
            约面交，向卖家出示交接码
          </li>
          <li className="text-line-strong" aria-hidden>
            →
          </li>
          <li className="inline-flex items-center gap-1.5">
            <span className="grid h-5 w-5 place-items-center rounded-full bg-ink text-[9px] font-bold text-cream">3</span>
            确认收货，完成流转
          </li>
        </ol>

        <p className="flex items-start gap-1.5 text-[11px] leading-relaxed text-muted">
          <Clock3 size={12} className="mt-0.5 shrink-0" aria-hidden />
          订单创建后需在 {POINT_RULES.payTimeoutMinutes} 分钟内完成支付，超时自动取消并释放商品。支付成功后，可在订单详情页查看 6 位交接码。
        </p>

        {error ? (
          <div role="alert">
            <Alert tone="error">{error}</Alert>
          </div>
        ) : null}
        {submitting ? (
          <p className="text-center text-[11px] text-muted" role="status">
            正在为你锁定好物并完成支付，请不要关闭窗口…
          </p>
        ) : null}
      </div>
    </Modal>
  );
}
