import { useEffect, useRef, useState, type ReactNode, type RefObject } from 'react';
import { Link } from 'react-router-dom';
import {
  Check,
  CheckCircle2,
  Clock,
  Lock,
  MessageSquareText,
  ShieldAlert,
  ShieldCheck,
  Star,
  Wallet,
} from 'lucide-react';
import type { OrderDetail } from '@shared/types';
import { REVIEW_TAGS_BUYER, REVIEW_TAGS_SELLER } from '@shared/constants';
import {
  Alert,
  Avatar,
  Button,
  Field,
  Input,
  Modal,
  Points,
  Select,
  Textarea,
} from '@/components/ui';
import { cn } from '@/lib/cn';
import { formatDate, formatPoints } from '@/lib/format';
import { SafeImage } from './shared';
import { OTHER_REASON, getCancelReasons, getDisputeReasons, getRoleWord } from './order-meta';

/* -------------------------------------------------------------------------- */
/* Shared bits                                                                */
/* -------------------------------------------------------------------------- */

interface BaseModalProps {
  open: boolean;
  order: OrderDetail;
  loading: boolean;
  onClose: () => void;
}

function ProductStrip({ order }: { order: OrderDetail }) {
  const listing = order.listing;
  return (
    <div className="flex items-center gap-3 rounded-2xl border border-line/80 bg-cream/55 p-3">
      <SafeImage
        src={listing.images[0]}
        alt={listing.title}
        className="h-14 w-14 shrink-0 rounded-xl object-cover"
      />
      <div className="min-w-0 flex-1">
        <p className="clamp-1 font-serif text-[14px] font-semibold leading-snug text-ink">{listing.title}</p>
        <p className="mt-1 text-[11px] text-muted">订单号 {order.orderNo}</p>
      </div>
      <div className="shrink-0 text-right">
        <Points value={order.amountPoints} size="sm" />
      </div>
    </div>
  );
}

function SummaryLine({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 text-[13px]">
      <span className="shrink-0 text-muted">{label}</span>
      <span className="min-w-0 text-right tabular-nums text-ink-soft">{children}</span>
    </div>
  );
}

/** Focus an element inside the modal after the shared Modal's own focus timer (40ms). */
function useDelayedFocus(open: boolean, ref: RefObject<HTMLElement | null>, delay = 140) {
  useEffect(() => {
    if (!open) return;
    const timer = window.setTimeout(() => ref.current?.focus(), delay);
    return () => window.clearTimeout(timer);
  }, [open, ref, delay]);
}

/* -------------------------------------------------------------------------- */
/* Pay                                                                        */
/* -------------------------------------------------------------------------- */

export function PayOrderModal({
  open,
  order,
  balance,
  loading,
  onClose,
  onConfirm,
}: BaseModalProps & {
  balance: number;
  onConfirm: () => Promise<string | null>;
}) {
  const [error, setError] = useState('');
  useEffect(() => {
    if (open) setError('');
  }, [open]);

  const after = balance - order.amountPoints;
  const shortage = Math.max(0, -after);

  async function submit() {
    if (shortage > 0) return;
    setError('');
    const message = await onConfirm();
    if (message) setError(message);
    else onClose();
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="确认支付积分"
      description="支付后积分进入平台托管，确认收货后才会结算给卖家。"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={loading} className="min-h-[42px]">
            再想想
          </Button>
          <Button
            onClick={() => void submit()}
            loading={loading}
            disabled={shortage > 0}
            icon={<Wallet size={16} />}
            className="min-h-[42px]"
          >
            确认支付 {formatPoints(order.amountPoints)} 积分
          </Button>
        </>
      }
    >
      <div className="space-y-4 py-1">
        <ProductStrip order={order} />

        <div className="rounded-2xl border border-line/80 bg-card p-4">
          <div className="flex items-center justify-between gap-4">
            <span className="text-[13px] text-ink-soft">本次支付</span>
            <Points value={order.amountPoints} size="md" />
          </div>
          <div className="my-3 h-px bg-line/70" />
          <div className="space-y-2">
            <SummaryLine label="当前可用积分">{formatPoints(balance)} 积分</SummaryLine>
            <SummaryLine label="支付后可用积分">
              {shortage > 0 ? <span className="text-crimson-700">还差 {formatPoints(shortage)} 积分</span> : `${formatPoints(after)} 积分`}
            </SummaryLine>
          </div>
        </div>

        {shortage > 0 ? (
          <Alert tone="error" icon={<Wallet size={15} />}>
            <p className="font-medium">可用积分不足，还差 {formatPoints(shortage)} 积分。</p>
            <p className="mt-1 text-xs leading-relaxed">可以先去每日签到，或发布一件闲置好物赚取积分，再回来完成支付。</p>
            <div className="mt-3 flex flex-wrap gap-2">
              <Link to="/me/points" className="btn btn-secondary btn-sm min-h-[38px]">
                去签到赚积分
              </Link>
              <Link to="/publish" className="btn btn-primary btn-sm min-h-[38px]">
                发布闲置
              </Link>
            </div>
          </Alert>
        ) : (
          <Alert tone="info" icon={<ShieldCheck size={15} />}>
            <p>
              支付后 <strong className="font-semibold">{formatPoints(order.amountPoints)}</strong>{' '}
              积分将由平台托管。确认收货（或到期自动确认）后，平台扣除 2% 服务费 {formatPoints(order.feePoints)}{' '}
              积分，卖家实收 {formatPoints(order.sellerReceives)} 积分；若取消或超时，积分将全额退回。
            </p>
          </Alert>
        )}

        {order.expiresAt ? (
          <p className="flex items-center justify-center gap-1.5 text-center text-[11px] text-muted">
            <Clock size={12} aria-hidden />
            请在 {formatDate(order.expiresAt, 'HH:mm')} 前完成支付，超时订单会自动取消。
          </p>
        ) : null}

        {error ? <Alert tone="error">{error}</Alert> : null}
      </div>
    </Modal>
  );
}

/* -------------------------------------------------------------------------- */
/* Confirm receipt                                                            */
/* -------------------------------------------------------------------------- */

export function ConfirmReceiptModal({
  open,
  order,
  loading,
  onClose,
  onConfirm,
}: BaseModalProps & { onConfirm: () => Promise<string | null> }) {
  const [error, setError] = useState('');
  useEffect(() => {
    if (open) setError('');
  }, [open]);

  const beforeHandover = !order.handedOverAt;

  async function submit() {
    setError('');
    const message = await onConfirm();
    if (message) setError(message);
    else onClose();
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="确认收货"
      description="请确认已收到物品，并当面验货无误。"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={loading} className="min-h-[42px]">
            再核对一下
          </Button>
          <Button
            onClick={() => void submit()}
            loading={loading}
            icon={<CheckCircle2 size={16} />}
            className="min-h-[42px]"
          >
            确认收货并结算
          </Button>
        </>
      }
    >
      <div className="space-y-4 py-1">
        <ProductStrip order={order} />

        <div className="rounded-2xl border border-line/80 bg-card p-4">
          <p className="eyebrow no-rule mb-3 text-[10px]">SETTLEMENT · 结算预览</p>
          <div className="space-y-2.5">
            <SummaryLine label="成交积分">{formatPoints(order.amountPoints)} 积分</SummaryLine>
            <SummaryLine label="平台服务费（2%，由卖家承担）">− {formatPoints(order.feePoints)} 积分</SummaryLine>
            <div className="h-px bg-line/70" />
            <SummaryLine label="卖家实收">
              <span className="font-semibold text-ink">{formatPoints(order.sellerReceives)} 积分</span>
            </SummaryLine>
          </div>
        </div>

        <Alert tone="warning" icon={<ShieldCheck size={15} />}>
          <p>
            确认后，托管的 <strong className="font-semibold">{formatPoints(order.amountPoints)}</strong>{' '}
            积分将立即结算给卖家（卖家实收 {formatPoints(order.sellerReceives)} 积分），订单完成且
            <strong className="font-semibold">不可撤销</strong>。
          </p>
          {beforeHandover ? (
            <p className="mt-1.5">
              卖家尚未输入交接码确认交付。若你已实际拿到物品并验货无误，也可以直接确认收货；否则请先让卖家验码确认。
            </p>
          ) : null}
        </Alert>

        {order.autoConfirmAt ? (
          <p className="flex items-center justify-center gap-1.5 text-center text-[11px] text-muted">
            <Clock size={12} aria-hidden />
            若未手动确认，系统会在 {formatDate(order.autoConfirmAt, 'M月D日 HH:mm')} 自动确认收货。
          </p>
        ) : null}

        {error ? <Alert tone="error">{error}</Alert> : null}
      </div>
    </Modal>
  );
}

/* -------------------------------------------------------------------------- */
/* Cancel order                                                               */
/* -------------------------------------------------------------------------- */

export function CancelOrderModal({
  open,
  order,
  loading,
  onClose,
  onConfirm,
}: BaseModalProps & { onConfirm: (reason: string) => Promise<string | null> }) {
  const reasons = getCancelReasons(order);
  const [reasonCode, setReasonCode] = useState(reasons[0] ?? OTHER_REASON);
  const [detail, setDetail] = useState('');
  const [error, setError] = useState('');
  const selectRef = useRef<HTMLSelectElement>(null);
  useDelayedFocus(open, selectRef);

  useEffect(() => {
    if (!open) return;
    setReasonCode(reasons[0] ?? OTHER_REASON);
    setDetail('');
    setError('');
    // Reset only when the modal opens or the order's step changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, order.status, order.role]);

  const trimmed = detail.trim();
  const finalReason = reasonCode === OTHER_REASON ? trimmed : `${reasonCode}${trimmed ? `：${trimmed}` : ''}`;

  async function submit() {
    if (reasonCode === OTHER_REASON && trimmed.length < 2) {
      setError('请补充具体原因（至少 2 个字），方便对方了解情况。');
      return;
    }
    if (finalReason.length > 200) {
      setError('取消原因不能超过 200 个字符，请精简后再提交。');
      return;
    }
    setError('');
    const message = await onConfirm(finalReason);
    if (message) setError(message);
    else onClose();
  }

  const paid = Boolean(order.paidAt);

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="取消订单"
      description="取消后订单将关闭且无法恢复，如仍需交易需要重新下单。"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={loading} className="min-h-[42px]">
            先不取消
          </Button>
          <Button variant="danger" onClick={() => void submit()} loading={loading} className="min-h-[42px]">
            确认取消订单
          </Button>
        </>
      }
    >
      <div className="space-y-4 py-1">
        <ProductStrip order={order} />

        <Alert tone="warning" icon={paid ? <ShieldCheck size={15} /> : <ShieldAlert size={15} />}>
          {paid ? (
            <p>
              取消后，托管的 <strong className="font-semibold">{formatPoints(order.amountPoints)}</strong>{' '}
              积分将全额退回买家可用余额，商品会重新上架；此操作不可撤销。
            </p>
          ) : (
            <p>取消后订单关闭，商品重新上架；本单尚未支付，不会扣除任何积分，也不影响你的积分余额。</p>
          )}
        </Alert>

        <Field label="取消原因" htmlFor="cancel-reason" required>
          <Select
            id="cancel-reason"
            ref={selectRef}
            value={reasonCode}
            onChange={(event) => {
              setReasonCode(event.target.value);
              if (error) setError('');
            }}
          >
            {reasons.map((reason) => (
              <option key={reason} value={reason}>
                {reason}
              </option>
            ))}
          </Select>
        </Field>

        <Field
          label={reasonCode === OTHER_REASON ? '具体原因' : '补充说明（选填）'}
          htmlFor="cancel-detail"
          required={reasonCode === OTHER_REASON}
          hint={`${detail.length}/100 · ${reasonCode === OTHER_REASON ? '请写下取消的具体原因，至少 2 个字。' : '可以补充说明，方便对方了解情况。'}`}
        >
          <Textarea
            id="cancel-detail"
            value={detail}
            maxLength={100}
            onChange={(event) => {
              setDetail(event.target.value);
              if (error) setError('');
            }}
            placeholder={reasonCode === OTHER_REASON ? '例如：临时有事，改天再约时间面交…' : '选填，最多 100 字'}
            className="min-h-[92px]"
          />
        </Field>

        {error ? <Alert tone="error">{error}</Alert> : null}
      </div>
    </Modal>
  );
}

/* -------------------------------------------------------------------------- */
/* Handover code (seller)                                                     */
/* -------------------------------------------------------------------------- */

export function HandoverModal({
  open,
  order,
  loading,
  onClose,
  onConfirm,
}: BaseModalProps & { onConfirm: (code: string) => Promise<string | null> }) {
  const [code, setCode] = useState('');
  const [error, setError] = useState('');
  const inputRef = useRef<HTMLInputElement>(null);
  useDelayedFocus(open, inputRef);

  useEffect(() => {
    if (!open) return;
    setCode('');
    setError('');
  }, [open]);

  async function submit() {
    if (code.length !== 6) {
      setError('请输入完整的 6 位交接码。');
      return;
    }
    setError('');
    const message = await onConfirm(code);
    if (message) setError(message);
    else onClose();
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="输入交接码，确认交付"
      description="请与买家当面验货，确认无误后再输入买家出示的交接码。"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={loading} className="min-h-[42px]">
            暂不确认
          </Button>
          <Button
            onClick={() => void submit()}
            loading={loading}
            disabled={code.length !== 6}
            icon={<ShieldCheck size={16} />}
            className="min-h-[42px]"
          >
            确认已交付
          </Button>
        </>
      }
    >
      <div className="space-y-4 py-1">
        <ProductStrip order={order} />

        <div className="rounded-2xl border border-line/80 bg-cream/55 px-4 py-4">
          <div className="flex items-center gap-2 text-[12px] font-medium text-ink-soft">
            <MessageSquareText size={15} className="text-crimson-600" aria-hidden />
            向买家当面索取 6 位交接码
          </div>
          <p className="mt-1.5 text-xs leading-relaxed text-muted">
            交接码只展示在买家的订单详情页，是确认你已交付的凭证。数字不区分大小写，仅支持 0–9。
          </p>
        </div>

        <Field
          label="买家出示的 6 位交接码"
          htmlFor="handover-code"
          required
          hint={code.length === 6 ? '已输入完整，请核对无误后确认交付。' : `还需输入 ${6 - code.length} 位数字。`}
        >
          <Input
            id="handover-code"
            ref={inputRef}
            value={code}
            onChange={(event) => {
              setCode(event.target.value.replace(/\D/g, '').slice(0, 6));
              if (error) setError('');
            }}
            onKeyDown={(event) => {
              if (event.key === 'Enter') {
                event.preventDefault();
                void submit();
              }
            }}
            inputMode="numeric"
            autoComplete="one-time-code"
            pattern="[0-9]*"
            maxLength={6}
            placeholder="000000"
            aria-label="6 位交接码"
            className="h-[68px] pl-[0.4em] text-center font-serif text-[32px] font-bold tracking-[0.4em] tabular-nums sm:text-[36px]"
          />
        </Field>

        <Alert tone="warning" icon={<Lock size={15} />}>
          <p>
            确认交付后，订单将进入「待确认」，买家确认收货或 72 小时到期后，积分会自动结算到你的账户。
            请在买家当面验货后再提交，确认后无法撤回。
          </p>
        </Alert>

        {error ? <Alert tone="error">{error}</Alert> : null}
      </div>
    </Modal>
  );
}

/* -------------------------------------------------------------------------- */
/* Dispute                                                                    */
/* -------------------------------------------------------------------------- */

export interface DisputePayload {
  reason: string;
  description?: string;
}

export function DisputeModal({
  open,
  order,
  loading,
  onClose,
  onConfirm,
}: BaseModalProps & { onConfirm: (payload: DisputePayload) => Promise<string | null> }) {
  const reasons = getDisputeReasons(order.role);
  const [reasonCode, setReasonCode] = useState(reasons[0] ?? OTHER_REASON);
  const [description, setDescription] = useState('');
  const [error, setError] = useState('');
  const selectRef = useRef<HTMLSelectElement>(null);
  useDelayedFocus(open, selectRef);

  useEffect(() => {
    if (!open) return;
    setReasonCode(reasons[0] ?? OTHER_REASON);
    setDescription('');
    setError('');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, order.role]);

  const trimmed = description.trim();

  async function submit() {
    if (reasonCode === OTHER_REASON && trimmed.length < 2) {
      setError('选择「其他原因」时，请在情况说明里写下至少 2 个字的具体原因。');
      return;
    }
    setError('');
    const message = await onConfirm({ reason: reasonCode, description: trimmed || undefined });
    if (message) setError(message);
    else onClose();
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="申请售后"
      description="提交后订单会进入纠纷处理，由平台管理员核实并仲裁。"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={loading} className="min-h-[42px]">
            再想想
          </Button>
          <Button
            onClick={() => void submit()}
            loading={loading}
            icon={<ShieldAlert size={15} />}
            className="min-h-[42px]"
          >
            提交售后申请
          </Button>
        </>
      }
    >
      <div className="space-y-4 py-1">
        <ProductStrip order={order} />

        <Alert tone="warning" icon={<ShieldAlert size={15} />}>
          <p className="font-medium">提交后，订单会立即进入「纠纷处理中」：</p>
          <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs leading-relaxed">
            <li>托管的 {formatPoints(order.amountPoints)} 积分会被冻结，暂时不会结算给任何一方；</li>
            <li>管理员会结合双方说明核实，并裁定「退款给买家」或「放款给卖家」；</li>
            <li>处理期间无法确认收货或取消订单，结果会通过站内通知告知。</li>
          </ul>
        </Alert>

        <Field label="售后原因" htmlFor="dispute-reason" required>
          <Select
            id="dispute-reason"
            ref={selectRef}
            value={reasonCode}
            onChange={(event) => {
              setReasonCode(event.target.value);
              if (error) setError('');
            }}
          >
            {reasons.map((reason) => (
              <option key={reason} value={reason}>
                {reason}
              </option>
            ))}
          </Select>
        </Field>

        <Field
          label="情况说明（选填）"
          htmlFor="dispute-description"
          hint={`${description.length}/1000 · 请尽量写清时间、地点与具体经过，有助于管理员判断。${reasonCode === OTHER_REASON ? '选择其他原因时必填。' : ''}`}
        >
          <Textarea
            id="dispute-description"
            value={description}
            maxLength={1000}
            onChange={(event) => {
              setDescription(event.target.value);
              if (error) setError('');
            }}
            placeholder="例如：约定今晚 7 点在图书馆南门面交，但到达后对方未出现……"
            className="min-h-[120px]"
          />
        </Field>

        <p className="text-[11px] leading-relaxed text-muted">
          申请人：你（{getRoleWord(order.role)}） · 提交后将通知对方与平台管理员，请保持沟通顺畅。
        </p>

        {error ? <Alert tone="error">{error}</Alert> : null}
      </div>
    </Modal>
  );
}

/* -------------------------------------------------------------------------- */
/* Review                                                                     */
/* -------------------------------------------------------------------------- */

export interface ReviewPayload {
  rating: number;
  content?: string;
  tags: string[];
}

const RATING_WORDS: Record<number, string> = {
  1: '很不满意',
  2: '不太满意',
  3: '一般',
  4: '比较满意',
  5: '非常满意',
};

export function ReviewModal({
  open,
  order,
  loading,
  onClose,
  onConfirm,
}: BaseModalProps & { onConfirm: (payload: ReviewPayload) => Promise<string | null> }) {
  const isBuyer = order.role === 'buyer';
  const target = isBuyer ? order.seller : order.buyer;
  const targetWord = isBuyer ? '卖家' : '买家';
  const tagOptions = isBuyer ? REVIEW_TAGS_SELLER : REVIEW_TAGS_BUYER;

  const [rating, setRating] = useState(0);
  const [hover, setHover] = useState(0);
  const [tags, setTags] = useState<string[]>([]);
  const [content, setContent] = useState('');
  const [error, setError] = useState('');
  const firstStarRef = useRef<HTMLButtonElement>(null);
  useDelayedFocus(open, firstStarRef);

  useEffect(() => {
    if (!open) return;
    setRating(0);
    setHover(0);
    setTags([]);
    setContent('');
    setError('');
  }, [open]);

  function toggleTag(tag: string) {
    setTags((prev) => (prev.includes(tag) ? prev.filter((item) => item !== tag) : [...prev, tag]));
  }

  async function submit() {
    if (rating < 1 || rating > 5) {
      setError('请先点击星星，为这次交易打 1–5 星。');
      return;
    }
    setError('');
    const message = await onConfirm({ rating, content: content.trim() || undefined, tags });
    if (message) setError(message);
    else onClose();
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={`评价${targetWord}`}
      description="你的评价会展示在对方的主页，请客观、友善地表达。"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={loading} className="min-h-[42px]">
            稍后再说
          </Button>
          <Button
            onClick={() => void submit()}
            loading={loading}
            disabled={rating === 0}
            icon={<Star size={15} />}
            className="min-h-[42px]"
          >
            提交评价
          </Button>
        </>
      }
    >
      <div className="space-y-4 py-1">
        <div className="flex items-center gap-3 rounded-2xl border border-line/80 bg-cream/55 p-3.5">
          <Avatar user={target} size="md" ring />
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <p className="text-[14px] font-semibold text-ink">{target.nickname}</p>
              <span className="text-[11px] text-muted">{targetWord}</span>
            </div>
            <p className="clamp-1 mt-1 text-[11.5px] text-muted">
              {order.listing.title} · 订单 {order.orderNo}
            </p>
          </div>
        </div>

        <div
          className="flex flex-col items-center rounded-2xl border border-line/80 bg-cream/40 px-4 py-5"
          onMouseLeave={() => setHover(0)}
        >
          <div className="flex items-center gap-1" role="group" aria-label="评分（1 至 5 星）">
            {[1, 2, 3, 4, 5].map((value) => {
              const lit = value <= (hover || rating);
              return (
                <button
                  key={value}
                  ref={value === 1 ? firstStarRef : undefined}
                  type="button"
                  aria-label={`${value} 星`}
                  aria-pressed={rating === value}
                  onMouseEnter={() => setHover(value)}
                  onFocus={() => setHover(value)}
                  onBlur={() => setHover(0)}
                  onClick={() => {
                    setRating(value);
                    if (error) setError('');
                  }}
                  className={cn(
                    'grid h-11 w-11 place-items-center rounded-full transition-transform hover:scale-110 focus-visible:ring-2 focus-visible:ring-crimson-300',
                    lit ? 'text-gold' : 'text-line-strong',
                  )}
                >
                  <Star size={30} strokeWidth={1.6} className={cn('transition-colors', lit && 'fill-gold')} aria-hidden />
                </button>
              );
            })}
          </div>
          <p className={cn('mt-1.5 text-[12.5px] font-medium', rating ? 'text-ink-soft' : 'text-muted')}>
            {rating ? `${RATING_WORDS[rating]} · ${rating} 星` : '点击星星，为这次交易打分'}
          </p>
        </div>

        <div>
          <p className="text-[12px] font-semibold text-ink-soft">
            印象标签 <span className="font-normal text-muted">（选填，可多选）</span>
          </p>
          <div className="mt-2 flex flex-wrap gap-2">
            {tagOptions.map((tag) => {
              const active = tags.includes(tag);
              return (
                <button
                  key={tag}
                  type="button"
                  aria-pressed={active}
                  onClick={() => toggleTag(tag)}
                  className={cn(
                    'inline-flex h-10 items-center gap-1 rounded-full border px-3.5 text-[12px] transition',
                    active
                      ? 'border-crimson-600 bg-crimson-50 font-medium text-crimson-700'
                      : 'border-line bg-card text-ink-soft hover:border-line-strong hover:text-ink',
                  )}
                >
                  {active ? <Check size={12} aria-hidden /> : null}
                  {tag}
                </button>
              );
            })}
          </div>
        </div>

        <Field
          label="评价内容（选填）"
          htmlFor="review-content"
          hint={`${content.length}/500 · 写下真实的交易感受，会帮助更多同学做判断。`}
        >
          <Textarea
            id="review-content"
            value={content}
            maxLength={500}
            onChange={(event) => {
              setContent(event.target.value);
              if (error) setError('');
            }}
            placeholder="例如：书保存得很好，卖家准时在图书馆南门交接，沟通也很顺畅。"
            className="min-h-[110px]"
          />
        </Field>

        {error ? <Alert tone="error">{error}</Alert> : null}
      </div>
    </Modal>
  );
}
