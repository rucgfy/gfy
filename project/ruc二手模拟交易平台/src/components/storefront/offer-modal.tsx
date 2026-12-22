import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowRight, CheckCircle2, Coins } from 'lucide-react';
import { toast } from 'sonner';
import type { ListingDetail } from '@shared/types';
import { Alert, Button, Field, Modal, Points, Textarea } from '@/components/ui';
import { api, errorMessage } from '@/lib/api';
import { cn } from '@/lib/cn';
import { formatPoints } from '@/lib/format';

export interface OfferModalProps {
  open: boolean;
  listing: ListingDetail;
  onClose: () => void;
  onSubmitted?: (nextPendingCount: number) => void;
}

const QUICK_DISCOUNTS = [
  { label: '九五折', percent: 95 },
  { label: '九折', percent: 90 },
  { label: '八五折', percent: 85 },
  { label: '八折', percent: 80 },
];

export function OfferModal({ open, listing, onClose, onSubmitted }: OfferModalProps) {
  const navigate = useNavigate();
  const price = listing.pricePoints;
  const [amount, setAmount] = useState(String(price));
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const [doneAmount, setDoneAmount] = useState(price);

  useEffect(() => {
    if (!open) return;
    setAmount(String(price));
    setMessage('');
    setError('');
    setSubmitting(false);
    setSubmitted(false);
    setDoneAmount(price);
  }, [open, price, listing.id]);

  const trimmed = amount.trim();
  const numeric = Number(trimmed);
  const isInteger = /^\d+$/.test(trimmed);
  const valid = isInteger && numeric >= 1 && numeric <= price;
  const pct = valid ? Math.round((numeric / price) * 100) : 0;
  const saving = valid ? price - numeric : 0;

  function setQuick(percent: number) {
    const next = Math.max(1, Math.round((price * percent) / 100));
    setAmount(String(next));
    if (error) setError('');
  }

  async function handleSubmit() {
    if (submitting) return;
    if (!trimmed) {
      setError('请输入你的出价');
      return;
    }
    if (!isInteger) {
      setError('出价需为整数积分');
      return;
    }
    if (numeric < 1) {
      setError('出价不能低于 1 积分');
      return;
    }
    if (numeric > price) {
      setError(`出价不能高于商品标价 ${formatPoints(price)} 积分`);
      return;
    }
    if (message.length > 200) {
      setError('留言不能超过 200 个字');
      return;
    }
    setSubmitting(true);
    setError('');
    try {
      await api(`/listings/${listing.id}/offers`, {
        method: 'POST',
        body: { amount: numeric, message: message.trim() },
      });
      setDoneAmount(numeric);
      setSubmitted(true);
      onSubmitted?.((listing.offersCount ?? 0) + 1);
      toast.success('报价已发送，等待卖家回复');
    } catch (err) {
      const msg = errorMessage(err);
      setError(msg);
      toast.error(msg);
    } finally {
      setSubmitting(false);
    }
  }

  function goOffers() {
    onClose();
    navigate('/me/offers?box=sent');
  }

  return (
    <Modal
      open={open}
      onClose={submitting ? () => undefined : onClose}
      title={submitted ? '报价已送达' : '向卖家出个价'}
      description={
        submitted ? undefined : '合理出价，卖家更愿意回复。卖家接受后，会为你生成一个待支付订单。'
      }
      size="md"
      footer={
        submitted ? (
          <>
            <Button variant="secondary" onClick={onClose}>
              继续看看
            </Button>
            <Button onClick={goOffers}>
              查看我的报价 <ArrowRight size={15} />
            </Button>
          </>
        ) : (
          <>
            <Button variant="ghost" onClick={onClose} disabled={submitting}>
              取消
            </Button>
            <Button onClick={() => void handleSubmit()} loading={submitting} icon={<Coins size={15} />}>
              {submitting ? '正在发送…' : '发送报价'}
            </Button>
          </>
        )
      }
    >
      {submitted ? (
        <div className="flex flex-col items-center py-7 text-center">
          <span className="grid h-16 w-16 place-items-center rounded-full bg-sage-soft text-sage">
            <CheckCircle2 size={30} aria-hidden />
          </span>
          <h3 className="mt-4 font-serif text-[22px] font-bold text-ink">报价已发送给卖家</h3>
          <p className="mt-2 max-w-sm text-[12.5px] leading-[1.9] text-muted">
            你的出价 <b className="font-semibold text-crimson-700">{formatPoints(doneAmount)} 积分</b> 已送达。卖家接受后会生成待支付订单，
            请在 15 分钟内完成支付；也可以到「我的报价」查看回复进度。
          </p>
          <div className="mt-5 flex w-full max-w-sm items-center justify-between rounded-2xl border border-line/80 bg-cream/60 px-4 py-3 text-left">
            <div className="min-w-0">
              <p className="text-[10.5px] text-muted">商品标价</p>
              <p className="mt-0.5 truncate text-[12.5px] font-medium text-ink">{listing.title}</p>
            </div>
            <div className="shrink-0 text-right">
              <p className="text-[10.5px] text-muted">你的出价</p>
              <p className="mt-0.5 font-serif text-[18px] font-bold text-crimson-700 tabular-nums">
                {formatPoints(doneAmount)}
              </p>
            </div>
          </div>
        </div>
      ) : (
        <div className="space-y-4 py-1">
          <div className="flex items-center justify-between gap-3 rounded-[18px] border border-line/80 bg-cream/55 px-4 py-3">
            <div className="min-w-0">
              <p className="text-[10.5px] text-muted">正在出价的好物</p>
              <p className="mt-0.5 truncate font-serif text-[14px] font-bold text-ink">{listing.title}</p>
            </div>
            <div className="shrink-0 text-right">
              <p className="text-[10.5px] text-muted">卖家标价</p>
              <Points value={price} size="sm" className="mt-0.5" />
            </div>
          </div>

          <Field label="你的出价" htmlFor="offer-amount" required>
            <div className="flex items-center gap-2 rounded-2xl border border-line bg-cream/50 px-4 py-2 transition focus-within:border-crimson-400 focus-within:bg-card focus-within:shadow-[0_0_0_4px_rgba(155,28,44,.085)]">
              <Coins size={18} className="shrink-0 text-gold" aria-hidden />
              <input
                id="offer-amount"
                value={amount}
                onChange={(e) => {
                  setAmount(e.target.value.replace(/[^\d]/g, '').slice(0, 5));
                  if (error) setError('');
                }}
                inputMode="numeric"
                autoComplete="off"
                aria-describedby="offer-amount-hint"
                className="h-10 min-w-0 flex-1 bg-transparent font-serif text-[26px] font-bold text-ink outline-none tabular-nums"
              />
              <span className="shrink-0 text-[12px] text-muted">积分</span>
            </div>
          </Field>

          <div className="-mt-1 flex flex-wrap items-center gap-1.5">
            <span className="text-[11px] text-muted">快捷出价</span>
            {QUICK_DISCOUNTS.map((item) => {
              const quickValue = Math.max(1, Math.round((price * item.percent) / 100));
              const active = valid && numeric === quickValue;
              return (
                <button
                  key={item.label}
                  type="button"
                  onClick={() => setQuick(item.percent)}
                  className={cn(
                    'rounded-full border px-2.5 py-1 text-[10.5px] transition-colors',
                    active
                      ? 'border-crimson-300 bg-crimson-50 font-semibold text-crimson-700'
                      : 'border-line text-muted hover:border-line-strong hover:text-ink',
                  )}
                >
                  {item.label} · {formatPoints(quickValue)}
                </button>
              );
            })}
          </div>

          <div className="flex items-center gap-3">
            <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-line/70" aria-hidden>
              <div
                className={cn('h-full rounded-full transition-all duration-300', valid ? 'bg-crimson-600' : 'bg-line-strong')}
                style={{ width: `${Math.min(100, Math.max(0, pct))}%` }}
              />
            </div>
            <span id="offer-amount-hint" className="shrink-0 text-[11px] tabular-nums text-muted">
              {valid
                ? saving > 0
                  ? `约为标价的 ${pct}% · 少 ${formatPoints(saving)} 积分`
                  : '按标价出价'
                : trimmed
                  ? `出价需在 1 – ${formatPoints(price)} 积分之间`
                  : '请输入出价'}
            </span>
          </div>

          <Field label="给卖家留句话" htmlFor="offer-message" hint={`选填 · ${message.length} / 200 字`}>
            <Textarea
              id="offer-message"
              value={message}
              onChange={(e) => setMessage(e.target.value.slice(0, 200))}
              rows={3}
              placeholder="例如：今晚可以在图书馆南门面交，诚心想要～"
            />
          </Field>

          <div className="flex items-start gap-2 rounded-2xl bg-cream/60 px-3.5 py-3 text-[11px] leading-relaxed text-muted">
            <span className="mt-0.5 h-1.5 w-1.5 shrink-0 rounded-full bg-gold" aria-hidden />
            同一件商品同时只能有一个待回复的报价；卖家接受后，需要在 15 分钟内完成支付，否则订单会自动取消。
          </div>

          {error ? (
            <div role="alert">
              <Alert tone="error">{error}</Alert>
            </div>
          ) : null}
        </div>
      )}
    </Modal>
  );
}
