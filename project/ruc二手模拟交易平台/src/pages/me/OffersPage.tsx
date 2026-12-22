import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import {
  ArrowRight,
  Check,
  Inbox,
  MessageSquareText,
  Send,
  Undo2,
  X,
} from 'lucide-react';
import type { Offer, OrderDetail } from '@shared/types';
import type { OfferStatus } from '@shared/constants';
import { OFFER_STATUSES, OFFER_STATUS_LABELS } from '@shared/constants';
import {
  Avatar,
  Button,
  EmptyState,
  OfferStatusBadge,
  Points,
  Tabs,
  VerifiedMark,
} from '@/components/ui';
import { toast } from 'sonner';
import { api, errorMessage } from '@/lib/api';
import { cn } from '@/lib/cn';
import { formatDateTime, formatPoints, timeAgo } from '@/lib/format';
import {
  FilterChips,
  RefreshButton,
  SafeImage,
  TradeErrorState,
  TradePageHeading,
} from '@/components/trade/shared';
import {
  AcceptOfferModal,
  RejectOfferModal,
  WithdrawOfferModal,
} from '@/components/trade/OfferModals';

interface OfferListResponse {
  items: Offer[];
  counts: Record<string, number> & { all: number };
}

type OfferBox = 'received' | 'sent';
type OfferActionKind = 'accept' | 'reject' | 'withdraw';
type OfferAction = { kind: OfferActionKind; offer: Offer };

const BOX_TABS = [
  { value: 'received', label: '收到的报价', icon: <Inbox size={15} /> },
  { value: 'sent', label: '我发出的', icon: <Send size={15} /> },
];

function readStatus(raw: string | null): OfferStatus | 'all' {
  if (raw && (OFFER_STATUSES as readonly string[]).includes(raw)) return raw as OfferStatus;
  return 'all';
}

/* -------------------------------------------------------------------------- */
/* Offer card                                                                 */
/* -------------------------------------------------------------------------- */

function OfferCard({
  offer,
  box,
  index,
  onAction,
}: {
  offer: Offer;
  box: OfferBox;
  index: number;
  onAction: (kind: OfferActionKind, offer: Offer) => void;
}) {
  const isReceived = box === 'received';
  const person = isReceived ? offer.buyer : offer.seller;
  const price = offer.listing.pricePoints;
  const diff = price - offer.amount;
  const ratio = price > 0 ? Math.round((offer.amount / price) * 100) : 100;
  const discountText =
    diff > 0
      ? `低于标价 ${formatPoints(diff)} 积分 · 约为标价的 ${ratio}%`
      : diff === 0
        ? '按标价出价'
        : `高于标价 ${formatPoints(-diff)} 积分`;
  const pending = offer.status === 'pending';
  const accepted = offer.status === 'accepted';
  const orderHref = offer.orderId ? `/me/orders/${offer.orderId}` : null;
  const listingHref = `/item/${offer.listing.id}`;

  return (
    <article
      className="card group relative animate-rise p-4 transition-all duration-300 hover:-translate-y-0.5 hover:border-line-strong hover:shadow-[0_28px_54px_-36px_rgba(62,39,23,.52)] sm:p-5"
      style={{ animationDelay: `${Math.min(index, 5) * 60}ms` }}
    >
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-b border-line/60 pb-3">
        <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-muted">
          <span className="inline-flex items-center gap-1.5 font-medium tracking-wide text-ink-soft">
            <span className="h-1.5 w-1.5 rounded-full bg-gold" aria-hidden />
            报价 #{offer.id}
          </span>
          <span className="hidden h-3 w-px bg-line sm:block" aria-hidden />
          <span>
            {isReceived ? '买家向你出价' : '你向卖家出价'} · {formatDateTime(offer.createdAt)}
          </span>
        </div>
        <OfferStatusBadge status={offer.status} />
      </div>

      <div className="mt-4 grid gap-4 sm:grid-cols-[minmax(0,1fr)_190px]">
        <div className="flex min-w-0 gap-3.5">
          <Link
            to={listingHref}
            aria-label={`查看商品：${offer.listing.title}`}
            className="relative block h-[86px] w-[86px] shrink-0 overflow-hidden rounded-[18px] bg-[#e9e1d4] sm:h-[104px] sm:w-[112px]"
          >
            <SafeImage
              src={offer.listing.images[0]}
              alt={offer.listing.title}
              className="h-full w-full object-cover transition-transform duration-700 group-hover:scale-[1.04]"
            />
          </Link>

          <div className="flex min-w-0 flex-1 flex-col">
            <Link to={listingHref} className="block">
              <h3 className="clamp-2 font-serif text-[16px] font-bold leading-[1.5] tracking-[0.005em] text-ink transition-colors group-hover:text-crimson-700 sm:text-[17.5px]">
                {offer.listing.title}
              </h3>
            </Link>
            <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-muted">
              <span className="font-medium text-crimson-700/80">{offer.listing.category.name}</span>
              <span className="h-2.5 w-px bg-line-strong" aria-hidden />
              <span>{offer.listing.campus}</span>
              <span className="h-2.5 w-px bg-line-strong" aria-hidden />
              <span>
                标价 <span className="font-medium tabular-nums text-ink-soft">{formatPoints(price)}</span> 积分
              </span>
            </div>

            <div className="mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-[11.5px] text-muted">
              <Link
                to={`/user/${person.id}`}
                className="inline-flex min-w-0 items-center gap-1.5 text-ink-soft transition hover:text-crimson-700"
              >
                <Avatar user={person} size={20} />
                <span className="truncate">
                  {isReceived ? '买家' : '卖家'} · {person.nickname}
                </span>
                {person.verified ? <VerifiedMark /> : null}
              </Link>
              <span title={formatDateTime(offer.createdAt)}>{timeAgo(offer.createdAt)}</span>
            </div>

            {offer.message ? (
              <div className="mt-3 flex items-start gap-2 rounded-2xl rounded-tl-md border border-line/70 bg-cream/60 px-3 py-2.5">
                <MessageSquareText size={13} className="mt-0.5 shrink-0 text-crimson-600/70" aria-hidden />
                <p className="whitespace-pre-wrap break-words text-[12.5px] leading-relaxed text-ink-soft">
                  {offer.message}
                </p>
              </div>
            ) : (
              <p className="mt-3 text-[11.5px] italic text-muted">
                {isReceived ? '买家没有留言，只留下了报价。' : '你没有留言。'}
              </p>
            )}
          </div>
        </div>

        <div className="flex flex-col justify-between gap-3 rounded-[18px] border border-line/70 bg-cream/55 p-3.5">
          <div>
            <p className="eyebrow no-rule text-[10px]">OFFER · 出价</p>
            <div className="mt-1.5">
              <Points value={offer.amount} size="lg" />
            </div>
            <p className="mt-1.5 text-[10.5px] leading-relaxed text-muted">{discountText}</p>
          </div>

          <div className="flex flex-wrap items-center gap-2 sm:flex-col sm:items-stretch">
            {isReceived && pending ? (
              <>
                <Button
                  className="min-h-[42px] w-full"
                  icon={<Check size={15} />}
                  onClick={() => onAction('accept', offer)}
                >
                  接受报价
                </Button>
                <Button
                  variant="secondary"
                  className="min-h-[40px] w-full"
                  icon={<X size={14} />}
                  onClick={() => onAction('reject', offer)}
                >
                  拒绝
                </Button>
              </>
            ) : null}

            {!isReceived && pending ? (
              <>
                <Button
                  variant="outline"
                  className="min-h-[42px] w-full"
                  icon={<Undo2 size={15} />}
                  onClick={() => onAction('withdraw', offer)}
                >
                  撤回报价
                </Button>
                <Link to={listingHref} className="btn btn-ghost min-h-[40px] w-full justify-center text-[12px]">
                  查看商品
                </Link>
              </>
            ) : null}

            {isReceived && accepted && orderHref ? (
              <Link to={orderHref} className="btn btn-primary min-h-[42px] w-full justify-center">
                查看订单
                <ArrowRight size={14} aria-hidden />
              </Link>
            ) : null}

            {!isReceived && accepted && orderHref ? (
              <>
                <Link to={`${orderHref}?action=pay`} className="btn btn-primary min-h-[42px] w-full justify-center">
                  去支付
                  <ArrowRight size={14} aria-hidden />
                </Link>
                <Link to={orderHref} className="btn btn-secondary min-h-[40px] w-full justify-center text-[12px]">
                  查看订单
                </Link>
              </>
            ) : null}

            {accepted && !orderHref ? (
              <Link to="/me/orders" className="btn btn-secondary min-h-[42px] w-full justify-center">
                前往我的订单
              </Link>
            ) : null}

            {!pending && !accepted ? (
              <>
                {!isReceived && offer.listing.status === 'active' ? (
                  <Link to={listingHref} className="btn btn-secondary min-h-[42px] w-full justify-center">
                    再次出价
                  </Link>
                ) : (
                  <Link to={listingHref} className="btn btn-secondary min-h-[42px] w-full justify-center">
                    查看商品
                  </Link>
                )}
                {isReceived ? (
                  <Link to="/me/listings" className="btn btn-ghost min-h-[40px] w-full justify-center text-[12px]">
                    查看我的发布
                  </Link>
                ) : null}
              </>
            ) : null}
          </div>

          {pending && isReceived ? (
            <p className="text-[10.5px] leading-relaxed text-muted">
              接受后生成待支付订单，买家需在 15 分钟内支付。
            </p>
          ) : null}
          {pending && !isReceived ? (
            <p className="text-[10.5px] leading-relaxed text-muted">等待卖家回复，也可以先撤回报价。</p>
          ) : null}
          {accepted ? (
            <p className="inline-flex items-start gap-1 text-[10.5px] leading-relaxed text-sage">
              <Check size={12} className="mt-0.5 shrink-0" aria-hidden />
              报价已接受，订单已生成
            </p>
          ) : null}
        </div>
      </div>
    </article>
  );
}

function OfferCardSkeleton() {
  return (
    <div className="card p-4 sm:p-5" aria-hidden>
      <div className="flex items-center justify-between gap-3 border-b border-line/60 pb-3">
        <div className="skeleton h-3.5 w-44" />
        <div className="skeleton h-5 w-16 rounded-full" />
      </div>
      <div className="mt-4 grid gap-4 sm:grid-cols-[minmax(0,1fr)_190px]">
        <div className="flex gap-3.5">
          <div className="skeleton h-[86px] w-[86px] shrink-0 rounded-[18px] sm:h-[104px] sm:w-[112px]" />
          <div className="flex-1 space-y-2.5">
            <div className="skeleton h-5 w-4/5" />
            <div className="skeleton h-3 w-2/5" />
            <div className="skeleton h-3 w-3/5" />
            <div className="skeleton h-10 w-full rounded-2xl" />
          </div>
        </div>
        <div className="skeleton h-[150px] w-full rounded-[18px]" />
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Page                                                                       */
/* -------------------------------------------------------------------------- */

export default function OffersPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const box: OfferBox = searchParams.get('box') === 'sent' ? 'sent' : 'received';
  const status = readStatus(searchParams.get('status'));

  const [items, setItems] = useState<Offer[]>([]);
  const [counts, setCounts] = useState<OfferListResponse['counts'] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [action, setAction] = useState<OfferAction | null>(null);
  const [busy, setBusy] = useState(false);
  const seqRef = useRef(0);

  const load = useCallback(
    async (silent = false) => {
      const seq = ++seqRef.current;
      if (!silent) {
        setLoading(true);
        setError(null);
      }
      try {
        const data = await api<OfferListResponse>('/me/offers', {
          query: { box, status: status === 'all' ? undefined : status },
        });
        if (seq !== seqRef.current) return;
        setItems(data.items);
        setCounts(data.counts);
        setError(null);
      } catch (err) {
        if (seq !== seqRef.current) return;
        if (!silent) {
          setItems([]);
          setError(errorMessage(err));
        }
      } finally {
        if (seq === seqRef.current) setLoading(false);
      }
    },
    [box, status],
  );

  useEffect(() => {
    void load();
  }, [load]);

  const patchQuery = useCallback(
    (patch: { box?: OfferBox; status?: OfferStatus | 'all' }) => {
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          if (patch.box) {
            if (patch.box === 'received') next.delete('box');
            else next.set('box', patch.box);
            if (!('status' in patch)) next.delete('status');
          }
          if ('status' in patch) {
            if (!patch.status || patch.status === 'all') next.delete('status');
            else next.set('status', patch.status);
          }
          return next;
        },
        { replace: true },
      );
    },
    [setSearchParams],
  );

  function handleBoxChange(next: string) {
    const nextBox: OfferBox = next === 'sent' ? 'sent' : 'received';
    if (nextBox === box) return;
    setCounts(null);
    setItems([]);
    setError(null);
    patchQuery({ box: nextBox, status: 'all' });
  }

  function handleStatusChange(next: string) {
    patchQuery({ status: next as OfferStatus | 'all' });
  }

  const statusChips = useMemo(
    () => [
      { value: 'all', label: '全部', count: counts?.all },
      ...OFFER_STATUSES.map((value) => ({
        value,
        label: OFFER_STATUS_LABELS[value],
        count: counts?.[value],
      })),
    ],
    [counts],
  );

  function openAction(kind: OfferActionKind, offer: Offer) {
    if (busy) return;
    setAction({ kind, offer });
  }

  function closeAction() {
    if (busy) return;
    setAction(null);
  }

  async function acceptOffer(): Promise<string | null> {
    if (!action || action.kind !== 'accept') return '这条报价已被处理，请刷新列表。';
    if (busy) return '操作正在进行，请稍候片刻。';
    setBusy(true);
    try {
      const data = await api<{ order: OrderDetail }>(`/offers/${action.offer.id}/accept`, { method: 'POST' });
      toast.success('已接受报价，已生成待支付订单');
      setAction(null);
      navigate(`/me/orders/${data.order.id}`);
      return null;
    } catch (err) {
      const message = errorMessage(err);
      toast.error(message);
      void load(true);
      return message;
    } finally {
      setBusy(false);
    }
  }

  async function rejectOffer(): Promise<string | null> {
    if (!action || action.kind !== 'reject') return '这条报价已被处理，请刷新列表。';
    if (busy) return '操作正在进行，请稍候片刻。';
    setBusy(true);
    try {
      await api<{ offer: Offer }>(`/offers/${action.offer.id}/reject`, { method: 'POST' });
      toast.success('已拒绝该报价，买家会收到通知');
      setAction(null);
      void load(true);
      return null;
    } catch (err) {
      const message = errorMessage(err);
      toast.error(message);
      void load(true);
      return message;
    } finally {
      setBusy(false);
    }
  }

  async function withdrawOffer(): Promise<string | null> {
    if (!action || action.kind !== 'withdraw') return '这条报价已被处理，请刷新列表。';
    if (busy) return '操作正在进行，请稍候片刻。';
    setBusy(true);
    try {
      await api<{ offer: Offer }>(`/offers/${action.offer.id}/withdraw`, { method: 'POST' });
      toast.success('报价已撤回');
      setAction(null);
      void load(true);
      return null;
    } catch (err) {
      const message = errorMessage(err);
      toast.error(message);
      void load(true);
      return message;
    } finally {
      setBusy(false);
    }
  }

  const statsAside = (
    <aside className="flex items-stretch gap-2" aria-label="报价概览">
      <div className="min-w-[84px] rounded-2xl border border-line/80 bg-card/75 px-4 py-2.5 text-center">
        <p className="text-[10px] font-medium tracking-[0.12em] text-muted">待回复</p>
        <p className="mt-1 font-serif text-[21px] font-bold leading-none tabular-nums text-[#8b672f]">
          {counts ? counts.pending : '—'}
        </p>
      </div>
      <div className="min-w-[84px] rounded-2xl border border-line/80 bg-card/75 px-4 py-2.5 text-center">
        <p className="text-[10px] font-medium tracking-[0.12em] text-muted">已接受</p>
        <p className="mt-1 font-serif text-[21px] font-bold leading-none tabular-nums text-sage">
          {counts ? counts.accepted : '—'}
        </p>
      </div>
    </aside>
  );

  return (
    <div className="space-y-6 pb-6">
      <TradePageHeading
        eyebrow="OFFERS · 报价"
        title="诚意出价，皆有回音"
        description="收到的报价与发出的心意都在这里。接受报价后会生成一笔待支付订单，买家需在 15 分钟内完成支付，平台服务费为成交积分的 2%（由卖家承担）。"
        aside={statsAside}
      />

      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Tabs items={BOX_TABS} value={box} onChange={handleBoxChange} />
          <div className="flex items-center gap-2">
            <span className="hidden text-[11px] text-muted md:inline">按最新报价排序</span>
            <RefreshButton onClick={() => void load()} loading={loading} label="刷新报价" />
          </div>
        </div>
        <FilterChips
          items={statusChips}
          value={status}
          onChange={handleStatusChange}
          label="按报价状态筛选"
          className="pt-0.5"
        />
      </div>

      {loading ? (
        <div className="space-y-4" aria-busy="true" aria-label="正在加载报价">
          <OfferCardSkeleton />
          <OfferCardSkeleton />
          <OfferCardSkeleton />
        </div>
      ) : error ? (
        <TradeErrorState title="报价暂时没有加载出来" description={error} onRetry={() => void load()} />
      ) : items.length === 0 ? (
        status !== 'all' ? (
          <EmptyState
            icon={<Inbox size={22} />}
            title="这个状态下没有报价"
            description="换个筛选条件看看，或者回到全部报价，继续等待对方的回复。"
            action={
              <Button variant="secondary" onClick={() => handleStatusChange('all')}>
                查看全部报价
              </Button>
            }
          />
        ) : box === 'received' ? (
          <EmptyState
            icon={<Inbox size={22} />}
            title="还没有收到报价"
            description="买家可以在商品详情页向你出价，收到报价时会有站内通知提醒你。也可以在「我的发布」里看看好物的标价是否合适。"
            action={
              <Link to="/me/listings" className="btn btn-primary min-h-[44px]">
                查看我的发布
              </Link>
            }
          />
        ) : (
          <EmptyState
            icon={<Send size={22} />}
            title="你还没有发出过报价"
            description="遇到心动的好物，可以在商品详情页出一个合适的价格。卖家接受后，就能生成待支付订单。"
            action={
              <Link to="/browse" className="btn btn-primary min-h-[44px]">
                去逛闲置
              </Link>
            }
          />
        )
      ) : (
        <div className="space-y-4">
          {items.map((offer, index) => (
            <OfferCard key={offer.id} offer={offer} box={box} index={index} onAction={openAction} />
          ))}
          <p className="pt-2 text-center text-[11px] leading-relaxed text-muted">
            报价以「等待回复」为准 · 接受后买家需在 15 分钟内支付 · 超时未支付订单会自动取消
          </p>
        </div>
      )}

      <AcceptOfferModal
        open={action?.kind === 'accept'}
        offer={action?.offer ?? null}
        loading={busy}
        onClose={closeAction}
        onConfirm={acceptOffer}
      />
      <RejectOfferModal
        open={action?.kind === 'reject'}
        offer={action?.offer ?? null}
        loading={busy}
        onClose={closeAction}
        onConfirm={rejectOffer}
      />
      <WithdrawOfferModal
        open={action?.kind === 'withdraw'}
        offer={action?.offer ?? null}
        loading={busy}
        onClose={closeAction}
        onConfirm={withdrawOffer}
      />
    </div>
  );
}
