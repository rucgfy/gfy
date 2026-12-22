import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import {
  ArrowRight,
  ArrowUpRight,
  BadgeCheck,
  CheckCircle2,
  ChevronRight,
  CircleAlert,
  ClipboardList,
  Coins,
  Handshake,
  Heart,
  MessageCircle,
  Package,
  Plus,
  ReceiptText,
  RefreshCw,
  ShieldCheck,
} from 'lucide-react';
import type { OrderStatus } from '@shared/constants';
import type { Listing, MyListingsResponse, Offer, OrderListResponse, OrderSummary } from '@shared/types';
import { fallbackToPlaceholder, greetingForNow } from '@/components/account/utils';
import {
  Alert,
  ListingStatusBadge,
  OrderStatusBadge,
  PointCoin,
  Points,
  Skeleton,
  VerifiedMark,
} from '@/components/ui';
import { api } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { cn } from '@/lib/cn';
import { formatDateTime, formatPoints, timeAgo } from '@/lib/format';

interface OfferListResponse {
  items: Offer[];
  counts: Record<string, number> & { all: number };
}

interface FavoritesListResponse {
  items: Listing[];
}

interface OverviewData {
  listings: MyListingsResponse | null;
  buyerOrders: OrderListResponse | null;
  sellerOrders: OrderListResponse | null;
  offers: OfferListResponse | null;
  favorites: FavoritesListResponse | null;
}

const EMPTY_DATA: OverviewData = {
  listings: null,
  buyerOrders: null,
  sellerOrders: null,
  offers: null,
  favorites: null,
};

const ORDER_IN_PROGRESS: readonly OrderStatus[] = [
  'pending_payment',
  'pending_handover',
  'pending_confirm',
  'disputed',
] as const;

const EDITABLE_STATUSES = ['draft', 'rejected', 'off_shelf', 'active'] as const;

const FLOW_STEPS = [
  {
    step: '01',
    icon: Plus,
    title: '发布好物',
    text: '拍一张清爽的首图，写清成色与面交点，提交审核。',
  },
  {
    step: '02',
    icon: MessageCircle,
    title: '沟通与报价',
    text: '在消息里聊细节，或等一个合适的报价，再决定是否成交。',
  },
  {
    step: '03',
    icon: Handshake,
    title: '支付与交接',
    text: '积分先由平台托管，约在校园公共区域，当面核对交接码。',
  },
  {
    step: '04',
    icon: CheckCircle2,
    title: '确认与评价',
    text: '确认收货后积分结算给卖家，再为彼此留下一句真实评价。',
  },
];

interface RecentOrderItem {
  order: OrderSummary;
  viewRole: 'buyer' | 'seller';
}

function sumCounts(counts: Record<string, number> | undefined): number {
  if (!counts) return 0;
  return ORDER_IN_PROGRESS.reduce((sum, status) => sum + (counts[status] ?? 0), 0);
}

function PanelHeader({
  icon,
  title,
  sub,
  to,
  linkLabel,
}: {
  icon: ReactNode;
  title: string;
  sub?: string;
  to: string;
  linkLabel: string;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div className="flex items-center gap-2.5">
        <span className="grid h-8 w-8 shrink-0 place-items-center rounded-[11px] border border-line/70 bg-cream text-crimson-700">
          {icon}
        </span>
        <div>
          <h3 className="font-serif text-[18px] font-bold leading-none text-ink">{title}</h3>
          {sub ? <p className="mt-1.5 text-[10.5px] text-muted">{sub}</p> : null}
        </div>
      </div>
      <Link
        to={to}
        className="group inline-flex min-h-8 items-center gap-1 rounded-full px-2 text-[11.5px] font-semibold text-crimson-700 transition hover:bg-crimson-50"
        style={{ color: '#7e1523' }}
      >
        {linkLabel}
        <ArrowRight size={12} className="transition group-hover:translate-x-0.5" aria-hidden />
      </Link>
    </div>
  );
}

function InlineRetry({ text, onRetry, retrying }: { text: string; onRetry: () => void; retrying: boolean }) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-2 rounded-2xl border border-dashed border-line bg-cream/35 px-4 py-8 text-center">
      <CircleAlert size={18} className="text-gold" aria-hidden />
      <p className="text-[12px] text-muted">{text}</p>
      <button
        type="button"
        onClick={onRetry}
        disabled={retrying}
        className="inline-flex min-h-9 items-center gap-1.5 rounded-full border border-line-strong bg-card px-3 py-1.5 text-[11.5px] font-medium text-ink-soft transition hover:bg-white disabled:opacity-60"
      >
        <RefreshCw size={12} className={retrying ? 'animate-spin' : ''} aria-hidden /> 重新加载
      </button>
    </div>
  );
}

function MiniEmpty({ icon, title, text, action }: { icon: ReactNode; title: string; text: string; action: ReactNode }) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center rounded-2xl border border-dashed border-line bg-cream/35 px-4 py-7 text-center">
      <span className="grid h-10 w-10 place-items-center rounded-[13px] border border-line/70 bg-card text-crimson-700">
        {icon}
      </span>
      <p className="mt-3 font-serif text-[15px] font-bold text-ink">{title}</p>
      <p className="mt-1 max-w-[240px] text-[11.5px] leading-relaxed text-muted">{text}</p>
      <div className="mt-3">{action}</div>
    </div>
  );
}

function StatTile({
  to,
  icon,
  label,
  value,
  sub,
  tone,
}: {
  to: string;
  icon: ReactNode;
  label: string;
  value: number | null;
  sub: ReactNode;
  tone: string;
}) {
  return (
    <Link
      to={to}
      className="group relative flex min-h-[134px] flex-col justify-between overflow-hidden rounded-[22px] border border-line bg-card/85 p-4 transition duration-300 hover:-translate-y-0.5 hover:border-line-strong hover:bg-card hover:shadow-[0_20px_36px_-30px_rgba(62,39,23,.5)]"
    >
      <div className="flex items-center justify-between gap-2">
        <span className={cn('grid h-8 w-8 place-items-center rounded-[11px] border border-line/60', tone)}>{icon}</span>
        <ArrowUpRight
          size={14}
          className="text-muted/50 transition group-hover:-translate-y-0.5 group-hover:translate-x-0.5 group-hover:text-crimson-700"
          aria-hidden
        />
      </div>
      <div className="mt-3">
        <p className="text-[11px] font-medium tracking-wide text-muted">{label}</p>
        <p className="mt-1 font-serif text-[28px] font-bold leading-none tracking-tight text-ink tabular-nums">
          {value === null ? <span className="text-muted/55">—</span> : formatPoints(value)}
        </p>
        <div className="mt-1.5 min-h-[16px] text-[10.5px] leading-relaxed text-muted">{sub}</div>
      </div>
    </Link>
  );
}

function OverviewSkeleton() {
  return (
    <div aria-hidden className="animate-fade-in">
      <div className="mt-5 grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Skeleton className="col-span-2 h-[152px] rounded-[24px]" />
        {[0, 1, 2, 3].map((index) => (
          <Skeleton key={index} className="h-[134px] rounded-[22px]" />
        ))}
      </div>
      <div className="mt-5 grid gap-5 lg:grid-cols-[1.12fr_0.88fr]">
        <Skeleton className="h-[330px] rounded-[24px]" />
        <Skeleton className="h-[330px] rounded-[24px]" />
      </div>
      <Skeleton className="mt-5 h-[220px] rounded-[26px]" />
    </div>
  );
}

export default function MeHomePage() {
  const { user } = useAuth();
  const [data, setData] = useState<OverviewData>(EMPTY_DATA);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    (async () => {
      const results = await Promise.allSettled([
        api<MyListingsResponse>('/me/listings'),
        api<OrderListResponse>('/orders', { query: { role: 'buyer' } }),
        api<OrderListResponse>('/orders', { query: { role: 'seller' } }),
        api<OfferListResponse>('/me/offers', { query: { box: 'received' } }),
        api<FavoritesListResponse>('/me/favorites'),
      ] as const);
      if (!alive) return;
      const pick = <T,>(result: PromiseSettledResult<T>): T | null =>
        result.status === 'fulfilled' ? result.value : null;
      setData({
        listings: pick(results[0]),
        buyerOrders: pick(results[1]),
        sellerOrders: pick(results[2]),
        offers: pick(results[3]),
        favorites: pick(results[4]),
      });
      setFailed(results.some((result) => result.status === 'rejected'));
      setLoading(false);
    })();
    return () => {
      alive = false;
    };
  }, [tick]);

  const recentOrders = useMemo<RecentOrderItem[]>(() => {
    const items: RecentOrderItem[] = [];
    for (const order of data.buyerOrders?.items ?? []) items.push({ order, viewRole: 'buyer' });
    for (const order of data.sellerOrders?.items ?? []) items.push({ order, viewRole: 'seller' });
    items.sort((a, b) => new Date(b.order.createdAt).getTime() - new Date(a.order.createdAt).getTime());
    return items.slice(0, 3);
  }, [data.buyerOrders, data.sellerOrders]);

  const latestListings = useMemo(() => (data.listings?.items ?? []).slice(0, 2), [data.listings]);

  if (!user) return null;

  const greeting = greetingForNow();
  const retry = () => setTick((value) => value + 1);
  const hasAnyData = Boolean(
    data.listings || data.buyerOrders || data.sellerOrders || data.offers || data.favorites,
  );
  const initialLoading = loading && !hasAnyData;

  const listingsCounts = data.listings?.counts;
  const activeCount = listingsCounts ? listingsCounts.active ?? 0 : null;
  const pendingCount = listingsCounts ? listingsCounts.pending ?? 0 : null;
  const draftCount = listingsCounts ? listingsCounts.draft ?? 0 : null;

  const ordersLoaded = data.buyerOrders !== null || data.sellerOrders !== null;
  const buyerActive = sumCounts(data.buyerOrders?.counts);
  const sellerActive = sumCounts(data.sellerOrders?.counts);
  const inProgressOrders = ordersLoaded ? buyerActive + sellerActive : null;

  const pendingOffers = data.offers ? data.offers.counts?.pending ?? 0 : null;
  const favoriteCount = data.favorites ? data.favorites.items.length : null;

  return (
    <div className="space-y-4 sm:space-y-5">
      {/* Greeting + quick actions */}
      <section className="relative overflow-hidden rounded-[28px] border border-line bg-gradient-to-br from-[#fbf7ef] via-[#f7f0e4] to-[#efe5d5] p-5 sm:p-7">
        <div className="pointer-events-none absolute -right-10 -top-16 h-56 w-56 rounded-full border border-crimson-200/60" />
        <div className="pointer-events-none absolute -right-2 -top-8 h-40 w-40 rounded-full border border-crimson-200/45" />
        <div className="pointer-events-none absolute -bottom-10 right-20 hidden h-36 w-36 rotate-[-9deg] flex-col items-center justify-center gap-0.5 rounded-[20px] border-2 border-crimson-600/15 text-crimson-700/30 sm:flex">
          <span className="font-serif text-[18px] font-bold tracking-[0.12em]">实事求是</span>
          <span className="h-px w-20 bg-crimson-600/15" />
          <span className="font-serif text-[11px] font-bold tracking-[0.3em]">物尽其用</span>
        </div>

        <div className="relative flex flex-wrap items-end justify-between gap-x-6 gap-y-4">
          <div className="min-w-0">
            <p className="eyebrow text-[10px]">MY SHIJI · 今日概览</p>
            <h2 className="mt-3 font-serif text-[27px] font-bold leading-tight tracking-tight text-ink sm:text-[32px]">
              {greeting}，{user.nickname}。
            </h2>
            <div className="mt-2.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11.5px] text-ink-soft/75">
              {user.verified ? (
                <VerifiedMark showLabel />
              ) : (
                <span className="inline-flex items-center gap-1 text-muted">
                  <BadgeCheck size={13} aria-hidden /> 待完成校园认证
                </span>
              )}
              <span className="text-line-strong">/</span>
              <span>{user.school}</span>
              <span className="text-line-strong">/</span>
              <span>
                {user.degree} · {user.grade}
              </span>
            </div>
            <p className="mt-3 max-w-lg text-[12.5px] leading-[1.85] text-ink-soft/75">
              这是你的拾集一角。看看今天有哪些好物与约定，正在等你。
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Link to="/publish" className="btn btn-primary min-h-10">
              <Plus size={15} aria-hidden /> 发布闲置
            </Link>
            <Link to="/me/points" className="btn btn-secondary min-h-10">
              <Coins size={15} className="text-gold" aria-hidden /> 签到赚积分
            </Link>
          </div>
        </div>
      </section>

      {user.role === 'admin' ? (
        <Link
          to="/admin"
          className="flex items-center justify-between gap-3 rounded-[20px] border border-crimson-100 bg-crimson-50/70 px-4 py-3 transition hover:border-crimson-200 hover:bg-crimson-100/70"
        >
          <div className="flex min-w-0 items-center gap-3">
            <span className="grid h-10 w-10 shrink-0 place-items-center rounded-[13px] bg-crimson-100 text-crimson-700">
              <ShieldCheck size={18} aria-hidden />
            </span>
            <div className="min-w-0">
              <p className="font-serif text-[15px] font-bold text-crimson-800">管理后台</p>
              <p className="truncate text-[11.5px] text-crimson-700/75">审核新发布、处理纠纷与查看运营数据。</p>
            </div>
          </div>
          <ArrowRight size={16} className="shrink-0 text-crimson-700" aria-hidden />
        </Link>
      ) : null}

      {failed && !initialLoading ? (
        <Alert tone="warning" className="animate-fade-in">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>部分概览数据暂时没能加载出来，已为你展示可用的内容。</span>
            <button
              type="button"
              onClick={retry}
              disabled={loading}
              className="inline-flex min-h-8 items-center gap-1 rounded-full border border-[#e4d2ad] bg-white/60 px-2.5 py-1 text-[11.5px] font-semibold text-[#735426] transition hover:bg-white disabled:opacity-60"
            >
              <RefreshCw size={12} className={loading ? 'animate-spin' : ''} aria-hidden /> 重新加载
            </button>
          </div>
        </Alert>
      ) : null}

      {initialLoading ? (
        <OverviewSkeleton />
      ) : (
        <>
          {/* Data cards */}
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
            <Link
              to="/me/points"
              className="group relative col-span-2 overflow-hidden rounded-[24px] border border-gold-soft bg-gradient-to-br from-[#fbf5ea] via-[#f8efe0] to-[#f1e3cc] p-5 transition duration-300 hover:-translate-y-0.5 hover:shadow-[0_24px_44px_-30px_rgba(120,82,35,.55)]"
            >
              <span
                aria-hidden
                className="pointer-events-none absolute -bottom-7 -right-3 select-none font-serif text-[120px] font-bold leading-none text-[#ae8547]/10"
              >
                积
              </span>
              <div className="relative flex h-full flex-col justify-between gap-4">
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-2 text-[11.5px] font-semibold tracking-wide text-[#6e5125]">
                    <span className="grid h-7 w-7 place-items-center rounded-[10px] border border-gold-soft bg-white/70">
                      <PointCoin className="text-[14px]" />
                    </span>
                    可用积分
                  </span>
                  <ArrowUpRight
                    size={15}
                    className="text-[#a98a5b] transition group-hover:-translate-y-0.5 group-hover:translate-x-0.5"
                    aria-hidden
                  />
                </div>
                <div>
                  <p className="flex flex-wrap items-baseline gap-x-1.5">
                    <span className="font-serif text-[38px] font-bold leading-none tracking-tight tabular-nums text-[#6e5125] sm:text-[42px]">
                      {formatPoints(user.points.available)}
                    </span>
                    <span className="text-[12px] font-medium text-[#8a6b3d]">积分</span>
                  </p>
                  <p className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-[#8a6b3d]">
                    <span>
                      冻结中{' '}
                      <span className="font-semibold tabular-nums text-[#6e5125]">
                        {formatPoints(user.points.frozen)}
                      </span>{' '}
                      积分
                    </span>
                    <span className="h-2.5 w-px bg-[#c9ae83]" />
                    <span>可用于兑换在售好物</span>
                  </p>
                </div>
              </div>
            </Link>

            <StatTile
              to="/me/listings"
              icon={<Package size={15} aria-hidden />}
              label="在售好物"
              value={activeCount}
              tone="bg-sage-soft text-sage"
              sub={
                listingsCounts ? (
                  <>
                    审核中 {pendingCount ?? '—'} · 草稿 {draftCount ?? '—'}
                  </>
                ) : (
                  '数据暂未加载'
                )
              }
            />
            <StatTile
              to="/me/orders"
              icon={<ClipboardList size={15} aria-hidden />}
              label="进行中订单"
              value={inProgressOrders}
              tone="bg-sky-soft text-sky"
              sub={ordersLoaded ? `我买到的 ${buyerActive} · 我卖出的 ${sellerActive}` : '数据暂未加载'}
            />
            <StatTile
              to="/me/offers"
              icon={<Handshake size={15} aria-hidden />}
              label="待处理报价"
              value={pendingOffers}
              tone="bg-gold-soft text-[#80602e]"
              sub={
                pendingOffers === null
                  ? '数据暂未加载'
                  : pendingOffers > 0
                    ? '收到的报价，等待你的回复'
                    : '暂无待回复的报价'
              }
            />
            <StatTile
              to="/me/favorites"
              icon={<Heart size={15} aria-hidden />}
              label="我的收藏"
              value={favoriteCount}
              tone="bg-crimson-50 text-crimson-700"
              sub={
                favoriteCount === null
                  ? '数据暂未加载'
                  : favoriteCount > 0
                    ? '把心动的先放在这里'
                    : '还没有收藏的好物'
              }
            />
          </div>

          {/* Recent orders + latest listings */}
          <div className="grid grid-cols-1 gap-4 sm:gap-5 lg:grid-cols-[1.12fr_0.88fr]">
            <section className="card flex min-w-0 flex-col p-5 sm:p-6">
              <PanelHeader
                icon={<ReceiptText size={15} aria-hidden />}
                title="最近订单"
                sub="最近的流转进度"
                to="/me/orders"
                linkLabel="全部订单"
              />
              <div className="mt-3 flex flex-1 flex-col">
                {!ordersLoaded ? (
                  <InlineRetry text="订单暂时没能加载出来" onRetry={retry} retrying={loading} />
                ) : recentOrders.length === 0 ? (
                  <MiniEmpty
                    icon={<ReceiptText size={19} aria-hidden />}
                    title="还没有订单"
                    text="去逛逛，把喜欢的好物带回来。"
                    action={
                      <Link to="/browse" className="btn btn-soft btn-sm">
                        去逛逛
                      </Link>
                    }
                  />
                ) : (
                  <ul className="flex flex-1 flex-col divide-y divide-line/60">
                    {recentOrders.map(({ order, viewRole }) => (
                      <li key={`${viewRole}-${order.id}`}>
                        <Link
                          to={`/me/orders/${order.id}`}
                          className="group flex items-center gap-3 rounded-[16px] py-3 transition hover:bg-cream/40"
                        >
                          <img
                            src={order.listing.images[0] || '/images/placeholder.svg'}
                            alt={order.listing.title}
                            loading="lazy"
                            onError={fallbackToPlaceholder}
                            className="h-[56px] w-[56px] shrink-0 rounded-[14px] object-cover"
                          />
                          <div className="min-w-0 flex-1">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span
                                className={cn(
                                  'rounded-full px-1.5 py-0.5 text-[9.5px] font-semibold leading-none',
                                  viewRole === 'buyer' ? 'bg-sky-soft text-sky' : 'bg-sage-soft text-sage',
                                )}
                              >
                                {viewRole === 'buyer' ? '我买到的' : '我卖出的'}
                              </span>
                              <OrderStatusBadge status={order.status} />
                            </div>
                            <p className="mt-1.5 truncate text-[13px] font-medium text-ink transition group-hover:text-crimson-700">
                              {order.listing.title}
                            </p>
                            <p className="mt-1 truncate text-[10.5px] text-muted">
                              {formatDateTime(order.createdAt)} · {order.orderNo}
                            </p>
                          </div>
                          <div className="shrink-0 text-right">
                            <Points value={order.amountPoints} size="sm" />
                            <p className="mt-1.5 inline-flex items-center gap-0.5 text-[10.5px] text-muted">
                              查看 <ChevronRight size={11} aria-hidden />
                            </p>
                          </div>
                        </Link>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </section>

            <section className="card flex min-w-0 flex-col p-5 sm:p-6">
              <PanelHeader
                icon={<Package size={15} aria-hidden />}
                title="我的最新发布"
                sub="最近更新的好物与审核进度"
                to="/me/listings"
                linkLabel="我的发布"
              />
              <div className="mt-3 flex flex-1 flex-col">
                {!data.listings ? (
                  <InlineRetry text="发布记录暂时没能加载出来" onRetry={retry} retrying={loading} />
                ) : latestListings.length === 0 ? (
                  <MiniEmpty
                    icon={<Package size={19} aria-hidden />}
                    title="还没有发布过闲置"
                    text="把用不上的好物交给下一位同学。"
                    action={
                      <Link to="/publish" className="btn btn-primary btn-sm">
                        <Plus size={13} aria-hidden /> 发布第一件闲置
                      </Link>
                    }
                  />
                ) : (
                  <ul className="flex flex-1 flex-col divide-y divide-line/60">
                    {latestListings.map((listing) => {
                      const editable = (EDITABLE_STATUSES as readonly string[]).includes(listing.status);
                      return (
                        <li key={listing.id} className="py-3 first:pt-1 last:pb-0">
                          <div className="flex gap-3">
                            <Link to={`/item/${listing.id}`} className="shrink-0" aria-label={listing.title}>
                              <img
                                src={listing.images[0] || '/images/placeholder.svg'}
                                alt={listing.title}
                                loading="lazy"
                                onError={fallbackToPlaceholder}
                                className="h-[60px] w-[60px] rounded-[14px] object-cover"
                              />
                            </Link>
                            <div className="min-w-0 flex-1">
                              <div className="flex flex-wrap items-center gap-1.5">
                                <ListingStatusBadge status={listing.status} />
                                <span className="text-[10px] text-muted">更新于 {timeAgo(listing.updatedAt)}</span>
                              </div>
                              <Link to={`/item/${listing.id}`} className="mt-1 block">
                                <p className="clamp-1 text-[13px] font-medium text-ink transition hover:text-crimson-700">
                                  {listing.title}
                                </p>
                              </Link>
                              <div className="mt-1.5 flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
                                <Points value={listing.pricePoints} size="sm" />
                                <div className="flex items-center gap-2 text-[11px] font-medium">
                                  {editable ? (
                                    <Link
                                      to={`/publish/${listing.id}/edit`}
                                      className="text-crimson-700 hover:underline"
                                      style={{ color: '#7e1523' }}
                                    >
                                      编辑
                                    </Link>
                                  ) : (
                                    <Link
                                      to={`/item/${listing.id}`}
                                      className="text-ink-soft hover:text-crimson-700 hover:underline"
                                      style={{ color: '#51473d' }}
                                    >
                                      查看
                                    </Link>
                                  )}
                                  <Link
                                    to="/me/listings"
                                    className="text-ink-soft hover:text-crimson-700 hover:underline"
                                    style={{ color: '#51473d' }}
                                  >
                                    管理
                                  </Link>
                                </div>
                              </div>
                            </div>
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            </section>
          </div>
        </>
      )}

      {/* Editorial flow guide */}
      <section className="relative mt-5 overflow-hidden rounded-[26px] bg-[#221a15] px-5 py-6 text-cream sm:px-7 sm:py-7">
        <div
          className="pointer-events-none absolute inset-0 opacity-80"
          style={{
            background:
              'radial-gradient(560px 260px at 92% 0%, rgba(155,28,44,.42), transparent 70%), radial-gradient(420px 240px at 2% 100%, rgba(174,133,71,.18), transparent 72%)',
          }}
        />
        <span
          aria-hidden
          className="pointer-events-none absolute -bottom-9 right-3 select-none font-serif text-[150px] font-bold leading-none tracking-tighter text-cream/[0.035]"
        >
          拾集
        </span>
        <div className="relative flex flex-wrap items-end justify-between gap-3">
          <div>
            <p className="eyebrow text-cream/50" style={{ color: 'rgba(251,248,242,.5)' }}>
              FIRST CIRCULATION · 流转指南
            </p>
            <h2 className="mt-2 font-serif text-[21px] font-bold text-cream sm:text-[25px]">
              第一次在拾集流转？跟着这四步走。
            </h2>
          </div>
          <Link
            to="/rules"
            className="inline-flex min-h-8 items-center gap-1 rounded-full text-[11.5px] font-medium text-cream/70 transition hover:text-cream"
          >
            查看完整规则 <ArrowRight size={13} aria-hidden />
          </Link>
        </div>
        <div className="relative mt-5 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
          {FLOW_STEPS.map((item) => (
            <div key={item.step} className="border-t border-cream/12 pt-3.5">
              <div className="flex items-center justify-between">
                <span className="font-serif text-[11px] tracking-[0.2em] text-[#d9b977]/80">{item.step}</span>
                <item.icon size={17} className="text-[#e3c48b]" aria-hidden />
              </div>
              <h3 className="mt-2.5 font-serif text-[15px] font-bold text-cream">{item.title}</h3>
              <p className="mt-1.5 text-[11.5px] leading-[1.8] text-cream/50">{item.text}</p>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
