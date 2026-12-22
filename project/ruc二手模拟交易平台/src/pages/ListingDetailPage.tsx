import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom';
import {
  ArrowLeft,
  ArrowRight,
  ArrowUpRight,
  ChevronRight,
  Clock,
  Compass,
  Eye,
  Flag,
  HandCoins,
  Handshake,
  Heart,
  MapPin,
  MapPinned,
  MessageCircle,
  PackageOpen,
  Pencil,
  RefreshCw,
  Settings2,
  ShieldCheck,
  Sparkles,
  UserCheck,
  UserPlus,
} from 'lucide-react';
import { toast } from 'sonner';
import { LISTING_STATUS_LABELS, TRADE_METHOD_LABELS } from '@shared/constants';
import type { ListingDetailResponse } from '@shared/types';
import {
  Alert,
  Avatar,
  Button,
  ListingStatusBadge,
  Points,
  RatingStars,
  SectionHeading,
  Skeleton,
  VerifiedMark,
} from '@/components/ui';
import { ListingCard, ListingCardSkeleton } from '@/components/ListingCard';
import { api, ApiError, errorMessage } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { cn } from '@/lib/cn';
import { formatCompact, formatDate, formatPoints, termText, timeAgo } from '@/lib/format';
import { ListingGallery } from '@/components/storefront/listing-gallery';
import { PurchaseModal } from '@/components/storefront/purchase-modal';
import { OfferModal } from '@/components/storefront/offer-modal';
import { ReportModal } from '@/components/storefront/report-modal';
import { useDocumentTitle } from '@/components/storefront/use-document-title';

/* -------------------------------------------------------------------------- */
/* Loading / error / not-found views                                          */
/* -------------------------------------------------------------------------- */

function DetailSkeleton() {
  return (
    <div className="pb-20 pt-5 sm:pt-7" aria-busy="true" aria-label="商品详情加载中">
      <div className="shell">
        <div className="flex items-center gap-2">
          <Skeleton className="h-3 w-12" />
          <Skeleton className="h-3 w-3 rounded-full" />
          <Skeleton className="h-3 w-16" />
          <Skeleton className="h-3 w-3 rounded-full" />
          <Skeleton className="h-3 w-24" />
        </div>
        <div className="mt-5 grid grid-cols-1 gap-8 lg:grid-cols-[minmax(0,1.08fr)_minmax(370px,0.72fr)] lg:gap-x-10 xl:gap-x-12">
          <div className="min-w-0">
            <Skeleton className="aspect-[4/3] w-full rounded-[28px]" />
            <div className="mt-3 flex gap-2.5">
              <Skeleton className="h-16 w-20 rounded-2xl" />
              <Skeleton className="h-16 w-20 rounded-2xl" />
              <Skeleton className="h-16 w-20 rounded-2xl" />
            </div>
            <div className="mt-9 space-y-3">
              <Skeleton className="h-3 w-32" />
              <Skeleton className="h-7 w-52" />
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-11/12" />
              <Skeleton className="h-4 w-3/4" />
            </div>
            <Skeleton className="mt-8 h-44 w-full rounded-[24px]" />
          </div>
          <div className="min-w-0">
            <div className="rounded-[28px] border border-line/70 bg-card p-6">
              <div className="flex justify-between">
                <Skeleton className="h-3 w-16" />
                <Skeleton className="h-3 w-20" />
              </div>
              <Skeleton className="mt-4 h-8 w-full" />
              <Skeleton className="mt-2 h-8 w-2/3" />
              <Skeleton className="mt-4 h-4 w-3/4" />
              <Skeleton className="mt-6 h-[84px] w-full rounded-2xl" />
              <Skeleton className="mt-4 h-12 w-full rounded-full" />
              <div className="mt-2.5 grid grid-cols-3 gap-2">
                <Skeleton className="h-10 rounded-full" />
                <Skeleton className="h-10 rounded-full" />
                <Skeleton className="h-10 rounded-full" />
              </div>
              <div className="mt-6 flex items-center gap-3 border-t border-line/70 pt-5">
                <Skeleton className="h-12 w-12 rounded-full" />
                <div className="flex-1 space-y-2">
                  <Skeleton className="h-4 w-28" />
                  <Skeleton className="h-3 w-40" />
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function DetailNotFound() {
  return (
    <div className="shell flex min-h-[62vh] flex-col items-center justify-center py-16 text-center">
      <div className="grid h-16 w-16 place-items-center rounded-[22px] border border-line bg-card text-crimson-700 shadow-[0_18px_40px_-28px_rgba(58,36,20,.55)]">
        <PackageOpen size={28} strokeWidth={1.7} aria-hidden />
      </div>
      <p className="mt-6 font-serif text-[11px] font-semibold tracking-[0.22em] text-muted">404 · ITEM NOT FOUND</p>
      <h1 className="mt-2 font-serif text-[28px] font-bold tracking-tight text-ink sm:text-[32px]">这件好物，已经不在架上了。</h1>
      <p className="mt-3 max-w-md text-[13px] leading-relaxed text-muted">
        它可能已经被下架、售出，或者链接不太对。去逛逛其他好物，也许有新的刚好。
      </p>
      <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
        <Link to="/browse" className="btn btn-primary">
          <Compass size={15} /> 去逛闲置
        </Link>
        <Link to="/" className="btn btn-secondary">
          <ArrowLeft size={15} /> 回到首页
        </Link>
      </div>
    </div>
  );
}

function DetailError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="shell flex min-h-[62vh] flex-col items-center justify-center py-16 text-center">
      <div className="grid h-16 w-16 place-items-center rounded-[22px] border border-line bg-card text-crimson-700 shadow-[0_18px_40px_-28px_rgba(58,36,20,.55)]">
        <PackageOpen size={28} strokeWidth={1.7} aria-hidden />
      </div>
      <p className="mt-6 font-serif text-[11px] font-semibold tracking-[0.22em] text-muted">OOPS · 详情加载失败</p>
      <h1 className="mt-2 font-serif text-[26px] font-bold tracking-tight text-ink sm:text-[30px]">好物详情暂时没有加载出来</h1>
      <p className="mt-3 max-w-md text-[13px] leading-relaxed text-muted">{message || '网络好像开了个小差，请稍后再试。'}</p>
      <Button className="mt-6" onClick={onRetry} icon={<RefreshCw size={15} />}>
        重新加载
      </Button>
      <Link to="/browse" className="link-underline mt-4 text-[12.5px] text-ink-soft">
        或者，先回逛逛闲置
      </Link>
    </div>
  );
}

function InfoItem({ icon, label, value }: { icon: ReactNode; label: string; value: string }) {
  return (
    <div className="flex items-start gap-3">
      <span className="mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-xl bg-cream text-ink-soft">{icon}</span>
      <div className="min-w-0">
        <dt className="text-[10.5px] tracking-wide text-muted">{label}</dt>
        <dd className="mt-0.5 break-words text-[12.5px] font-medium text-ink">{value}</dd>
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Page                                                                       */
/* -------------------------------------------------------------------------- */

export default function ListingDetailPage() {
  const { id } = useParams<{ id: string }>();
  const listingId = Number(id);
  const validId = Number.isInteger(listingId) && listingId > 0;

  const { user } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  const [data, setData] = useState<ListingDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [notFound, setNotFound] = useState(false);
  const [failed, setFailed] = useState(false);
  const [error, setError] = useState('');
  const [reloadKey, setReloadKey] = useState(0);

  const [buyOpen, setBuyOpen] = useState(false);
  const [offerOpen, setOfferOpen] = useState(false);
  const [reportOpen, setReportOpen] = useState(false);
  const [chatLoading, setChatLoading] = useState(false);
  const [favLoading, setFavLoading] = useState(false);
  const [followLoading, setFollowLoading] = useState(false);

  useDocumentTitle(data ? data.listing.title : '好物详情');

  useEffect(() => {
    let alive = true;
    if (!validId) {
      setLoading(false);
      setNotFound(true);
      setData(null);
      return;
    }
    setLoading(true);
    setNotFound(false);
    setFailed(false);
    setError('');
    setData(null);
    setBuyOpen(false);
    setOfferOpen(false);
    setReportOpen(false);
    api<ListingDetailResponse>(`/listings/${listingId}`)
      .then((res) => {
        if (alive) setData(res);
      })
      .catch((err) => {
        if (!alive) return;
        if (err instanceof ApiError && err.status === 404) {
          setNotFound(true);
        } else {
          setFailed(true);
          setError(errorMessage(err));
        }
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [listingId, validId, reloadKey]);

  function requireLogin(action: string): boolean {
    if (user) return true;
    toast(`登录后即可${action}`);
    navigate(`/login?redirect=${encodeURIComponent(location.pathname + location.search)}`);
    return false;
  }

  if (loading) return <DetailSkeleton />;
  if (notFound) return <DetailNotFound />;
  if (failed || !data) return <DetailError message={error} onRetry={() => setReloadKey((k) => k + 1)} />;

  const { listing, related } = data;
  const seller = listing.seller;
  const isSeller = listing.isSeller;
  const isActive = listing.status === 'active';
  const isFavorite = listing.isFavorite;
  const canBuy = isActive && !isSeller;
  const canOffer = isActive && !isSeller;
  const canChat = !isSeller && (isActive || listing.status === 'reserved');
  const canFavorite = isActive && !isSeller;
  const tradeLabel = TRADE_METHOD_LABELS[listing.tradeMethod] ?? listing.tradeMethod;

  function statusMessage(): string {
    switch (listing.status) {
      case 'reserved':
        return '这件好物正在交易中，暂时无法兑换。可以先收藏，或看看相关推荐。';
      case 'sold':
        return '这件好物已经找到新主人啦。去逛逛其他同类好物吧。';
      case 'off_shelf':
        return '这件好物已下架，暂时无法兑换。';
      case 'pending':
        return '这件好物还在审核中，通过后才会公开展示。';
      case 'draft':
        return '这件好物还是草稿，发布并审核通过后才会出现在集市里。';
      case 'rejected':
        return '这件好物未通过审核，可在「我的发布」查看原因并修改。';
      default:
        return '';
    }
  }

  function openBuy() {
    if (isSeller) {
      navigate('/me/listings');
      return;
    }
    if (!isActive) return;
    if (!requireLogin('兑换这件好物')) return;
    setBuyOpen(true);
  }

  function openOffer() {
    if (!canOffer) return;
    if (!requireLogin('向卖家出价')) return;
    setOfferOpen(true);
  }

  function openReport() {
    if (!requireLogin('举报违规商品')) return;
    setReportOpen(true);
  }

  async function handleChat() {
    if (!canChat || chatLoading) return;
    if (!requireLogin('和卖家聊一聊')) return;
    setChatLoading(true);
    try {
      const res = await api<{ conversation: { id: number } }>('/conversations', {
        method: 'POST',
        body: { listingId: listing.id },
      });
      if (res?.conversation?.id) navigate(`/messages/${res.conversation.id}`);
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setChatLoading(false);
    }
  }

  async function handleFavorite() {
    if (!canFavorite || favLoading) return;
    if (!requireLogin('收藏喜欢的好物')) return;
    setFavLoading(true);
    try {
      const res = await api<{ isFavorite: boolean; favoriteCount: number }>(`/listings/${listing.id}/favorite`, {
        method: 'POST',
      });
      setData((prev) =>
        prev
          ? {
              ...prev,
              listing: { ...prev.listing, isFavorite: res.isFavorite, favoriteCount: res.favoriteCount },
            }
          : prev,
      );
      toast.success(res.isFavorite ? '已收藏，可在「我的收藏」找到它' : '已取消收藏');
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setFavLoading(false);
    }
  }

  async function handleFollow() {
    if (isSeller || followLoading) return;
    if (!requireLogin('关注这位卖家')) return;
    setFollowLoading(true);
    try {
      const res = await api<{ following: boolean; followerCount: number }>(`/users/${seller.id}/follow`, {
        method: 'POST',
      });
      setData((prev) =>
        prev
          ? {
              ...prev,
              listing: {
                ...prev.listing,
                isFollowingSeller: res.following,
                seller: { ...prev.listing.seller, followerCount: res.followerCount },
              },
            }
          : prev,
      );
      toast.success(res.following ? '已关注卖家，不错过 TA 的新好物' : '已取消关注');
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setFollowLoading(false);
    }
  }

  function handleRelatedFavorite(itemId: number, next: { isFavorite: boolean; favoriteCount: number }) {
    setData((prev) =>
      prev
        ? {
            ...prev,
            related: prev.related.map((item) => (item.id === itemId ? { ...item, ...next } : item)),
          }
        : prev,
    );
  }

  const primaryLabel = isActive
    ? '立即兑换'
    : listing.status === 'reserved'
      ? '交易中，暂不可兑换'
      : listing.status === 'sold'
        ? '已售出'
        : '暂不可兑换';

  return (
    <>
      <div className="pb-32 pt-5 sm:pt-7 md:pb-28 lg:pb-16">
        <div className="shell">
          {/* breadcrumb */}
          <nav aria-label="面包屑" className="flex flex-wrap items-center gap-1.5 text-[11.5px] text-muted">
            <Link to="/" className="rounded transition hover:text-crimson-700">
              首页
            </Link>
            <ChevronRight size={12} className="text-line-strong" aria-hidden />
            <Link to="/browse" className="rounded transition hover:text-crimson-700">
              逛闲置
            </Link>
            <ChevronRight size={12} className="text-line-strong" aria-hidden />
            <Link
              to={`/browse?category=${encodeURIComponent(listing.category.slug)}`}
              className="rounded transition hover:text-crimson-700"
            >
              {listing.category.name}
            </Link>
            <ChevronRight size={12} className="hidden text-line-strong sm:block" aria-hidden />
            <span className="hidden max-w-[260px] truncate text-ink-soft sm:inline">{listing.title}</span>
          </nav>

          <div className="mt-5 grid grid-cols-1 gap-8 lg:grid-cols-[minmax(0,1.08fr)_minmax(370px,0.72fr)] lg:grid-rows-[auto_1fr] lg:gap-x-10 xl:gap-x-12">
            {/* ------------------------------ gallery ----------------------------- */}
            <div className="min-w-0">
              <ListingGallery
                key={listing.id}
                images={listing.images ?? []}
                title={listing.title}
                condition={listing.condition}
              />
            </div>

            {/* --------------------------- purchase card -------------------------- */}
            <aside className="min-w-0 lg:sticky lg:top-[86px] lg:col-start-2 lg:row-span-2 lg:row-start-1 lg:self-start">
              <article className="rounded-[26px] border border-line bg-card p-5 shadow-[0_30px_64px_-48px_rgba(62,39,23,.6)] sm:p-6">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <Link
                    to={`/browse?category=${encodeURIComponent(listing.category.slug)}`}
                    className="inline-flex items-center gap-1.5 text-[11px] font-semibold tracking-wide text-crimson-700 transition hover:text-crimson-800"
                  >
                    {listing.category.name}
                  </Link>
                  <div className="flex flex-wrap items-center gap-2">
                    {!isActive ? <ListingStatusBadge status={listing.status} /> : null}
                    {isActive && listing.negotiable ? (
                      <span className="inline-flex items-center gap-1 rounded-full bg-crimson-50 px-2.5 py-1 text-[10px] font-medium leading-none text-crimson-700">
                        <HandCoins size={11} aria-hidden /> 可小刀
                      </span>
                    ) : null}
                    <span className="text-[10.5px] text-muted">{timeAgo(listing.publishedAt || listing.createdAt)}发布</span>
                  </div>
                </div>

                <h1 className="text-balance mt-2.5 font-serif text-[26px] font-bold leading-[1.32] tracking-tight text-ink sm:text-[30px]">
                  {listing.title}
                </h1>

                <div className="mt-3 flex flex-wrap items-center gap-x-2.5 gap-y-1.5 text-[11.5px] text-muted">
                  <span className="inline-flex items-center gap-1">
                    <Sparkles size={12} className="text-gold" aria-hidden />
                    {listing.condition}
                  </span>
                  <span className="h-2.5 w-px bg-line-strong" aria-hidden />
                  <span className="inline-flex items-center gap-1">
                    <MapPin size={12} aria-hidden />
                    {listing.campus}
                  </span>
                  <span className="h-2.5 w-px bg-line-strong" aria-hidden />
                  <span className="inline-flex items-center gap-1">
                    <Eye size={12} aria-hidden />
                    {formatCompact(listing.viewCount)} 浏览
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <Heart size={12} aria-hidden />
                    {formatCompact(listing.favoriteCount)} 收藏
                  </span>
                  {listing.offersCount > 0 ? (
                    <>
                      <span className="h-2.5 w-px bg-line-strong" aria-hidden />
                      <span>已有 {listing.offersCount} 人出价</span>
                    </>
                  ) : null}
                </div>

                <div className="mt-4 flex flex-wrap items-end justify-between gap-3 rounded-[20px] border border-line/70 bg-cream/60 px-4 py-3.5">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                      <Points value={listing.pricePoints} size="lg" />
                      {typeof listing.originalPrice === 'number' && listing.originalPrice > 0 ? (
                        <span className="text-[11.5px] text-muted">
                          原价 <span className="line-through">¥{formatPoints(listing.originalPrice)}</span>
                        </span>
                      ) : null}
                    </div>
                    <p className="mt-1.5 text-[10.5px] text-muted">
                      积分不可充值提现，仅用于站内流转{listing.negotiable ? ' · 接受小刀' : ' · 不议价'}
                    </p>
                  </div>
                  {user && !isSeller ? (
                    <div className="shrink-0 text-right">
                      <p className="text-[10.5px] text-muted">我的可用积分</p>
                      <p className="mt-0.5 font-serif text-[16px] font-bold tabular-nums text-ink">
                        {formatPoints(user.points.available)}
                      </p>
                    </div>
                  ) : null}
                </div>

                {isSeller ? (
                  <Alert tone="info" className="mt-3">
                    <p>
                      这是你发布的商品
                      {isActive ? '，当前正在在售。' : `，当前状态为「${LISTING_STATUS_LABELS[listing.status]}」。`}
                    </p>
                    {!isActive ? <p className="mt-1">{statusMessage()}</p> : null}
                  </Alert>
                ) : !isActive ? (
                  <Alert tone={listing.status === 'reserved' ? 'warning' : 'info'} className="mt-3">
                    {statusMessage()}
                  </Alert>
                ) : user && user.points.available < listing.pricePoints ? (
                  <Alert tone="warning" className="mt-3">
                    还差 {formatPoints(listing.pricePoints - user.points.available)} 积分。每日签到或发布闲置都能攒积分，
                    <Link to="/me/points" className="font-semibold underline underline-offset-2">
                      去赚积分
                    </Link>
                    。
                  </Alert>
                ) : null}

                {/* actions */}
                <div className="mt-4 space-y-2.5">
                  {isSeller ? (
                    <>
                      <Link to="/me/listings" className="btn btn-primary btn-lg w-full">
                        <Settings2 size={17} /> 管理我的商品
                      </Link>
                      {['draft', 'rejected', 'off_shelf', 'active'].includes(listing.status) ? (
                        <Link to={`/publish/${listing.id}/edit`} className="btn btn-secondary w-full">
                          <Pencil size={15} /> 编辑这件好物
                        </Link>
                      ) : null}
                    </>
                  ) : (
                    <>
                      <Button
                        size="lg"
                        className="w-full"
                        onClick={openBuy}
                        disabled={!canBuy}
                        icon={<Handshake size={17} />}
                      >
                        {primaryLabel}
                      </Button>
                      <div className="grid grid-cols-3 gap-2">
                        <Button
                          variant="secondary"
                          onClick={() => void handleChat()}
                          disabled={!canChat}
                          loading={chatLoading}
                          icon={<MessageCircle size={15} />}
                          className="w-full"
                          title={!canChat ? '当前状态暂时无法发起新对话' : undefined}
                        >
                          聊一聊
                        </Button>
                        <Button
                          variant="secondary"
                          onClick={openOffer}
                          disabled={!canOffer}
                          icon={<HandCoins size={15} />}
                          className="w-full"
                        >
                          出价
                        </Button>
                        <Button
                          variant={isFavorite ? 'soft' : 'secondary'}
                          onClick={() => void handleFavorite()}
                          disabled={!canFavorite}
                          loading={favLoading}
                          className="w-full"
                          aria-pressed={isFavorite}
                          aria-label={isFavorite ? '取消收藏' : '收藏这件好物'}
                        >
                          {favLoading ? null : (
                            <Heart
                              size={15}
                              className={cn(isFavorite && 'fill-crimson-600 text-crimson-600')}
                              aria-hidden
                            />
                          )}
                          {isFavorite ? '已收藏' : '收藏'}
                        </Button>
                      </div>
                      <div className="flex items-center justify-between gap-2 pt-0.5">
                        <span className="inline-flex items-center gap-1.5 text-[10.5px] text-muted">
                          <ShieldCheck size={13} className="text-sage" aria-hidden /> 确认收货前，积分由平台托管
                        </span>
                        <button
                          type="button"
                          onClick={openReport}
                          className="inline-flex items-center gap-1 rounded-full px-2 py-1 text-[10.5px] text-muted transition hover:bg-crimson-50 hover:text-crimson-700"
                        >
                          <Flag size={11} aria-hidden /> 举报商品
                        </button>
                      </div>
                    </>
                  )}
                </div>

                {/* seller */}
                <div className="mt-5 border-t border-line/70 pt-5">
                  <div className="flex items-start gap-3">
                    <Link
                      to={`/user/${seller.id}`}
                      className="shrink-0 rounded-full transition hover:opacity-90"
                      aria-label={`查看 ${seller.nickname} 的主页`}
                    >
                      <Avatar user={seller} size="lg" />
                    </Link>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-x-1.5 gap-y-1">
                        <Link
                          to={`/user/${seller.id}`}
                          className="max-w-full truncate font-serif text-[16px] font-bold text-ink transition hover:text-crimson-700"
                        >
                          {seller.nickname}
                        </Link>
                        {seller.verified ? <VerifiedMark showLabel /> : null}
                      </div>
                      <p className="mt-1 truncate text-[11px] text-muted">
                        {seller.school} · {termText(seller.degree, seller.grade)}
                      </p>
                      <div className="mt-1.5 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[10.5px] text-muted">
                        {seller.ratingCount > 0 ? (
                          <RatingStars rating={seller.ratingAvg} count={seller.ratingCount} size={11} />
                        ) : (
                          <span>暂无评价</span>
                        )}
                        <span>成交 {seller.completedDeals} 单</span>
                        {seller.followerCount > 0 ? <span>{seller.followerCount} 人关注</span> : null}
                      </div>
                    </div>
                  </div>
                  <div className="mt-3.5 flex items-center gap-2">
                    {!isSeller ? (
                      <Button
                        variant={listing.isFollowingSeller ? 'secondary' : 'outline'}
                        size="sm"
                        className="flex-1"
                        onClick={() => void handleFollow()}
                        loading={followLoading}
                        icon={listing.isFollowingSeller ? <UserCheck size={14} /> : <UserPlus size={14} />}
                      >
                        {listing.isFollowingSeller ? '已关注' : '关注卖家'}
                      </Button>
                    ) : null}
                    <Link
                      to={`/user/${seller.id}`}
                      className={cn('btn btn-ghost btn-sm', !isSeller ? 'flex-1' : 'w-full')}
                    >
                      查看卖家主页 <ArrowUpRight size={13} />
                    </Link>
                  </div>
                </div>
              </article>
            </aside>

            {/* ------------------------------ details ----------------------------- */}
            <div className="min-w-0 lg:col-start-1 lg:row-start-2">
              <section>
                <div className="flex items-center gap-3">
                  <span className="eyebrow">DETAILS · 好物详情</span>
                  <span className="h-px flex-1 bg-line/70" aria-hidden />
                  <span className="font-serif text-[11px] italic text-muted/60">
                    No. {String(listing.id).padStart(4, '0')}
                  </span>
                </div>
                <h2 className="mt-3 font-serif text-[24px] font-bold tracking-tight text-ink sm:text-[26px]">关于这件好物</h2>
                <div className="prose-cn mt-4 whitespace-pre-line text-[14px] leading-[1.95]">{listing.description}</div>
                {listing.tags?.length ? (
                  <div className="mt-5 flex flex-wrap items-center gap-2">
                    <span className="text-[11px] text-muted">标签</span>
                    {listing.tags.map((tag) => (
                      <Link
                        key={tag}
                        to={`/browse?tag=${encodeURIComponent(tag)}`}
                        className="chip bg-cream/60 hover:border-crimson-200 hover:bg-crimson-50 hover:text-crimson-700"
                      >
                        #{tag}
                      </Link>
                    ))}
                  </div>
                ) : null}
              </section>

              <section className="mt-8 overflow-hidden rounded-[24px] border border-line/80 bg-card/85">
                <div className="flex items-center justify-between gap-3 border-b border-line/70 px-5 py-4">
                  <h2 className="font-serif text-[18px] font-bold text-ink">交易信息</h2>
                  <span className="text-[9.5px] font-semibold uppercase tracking-[0.2em] text-muted">EXCHANGE INFO</span>
                </div>
                <dl className="grid grid-cols-1 gap-x-6 gap-y-4 px-5 py-5 sm:grid-cols-2">
                  <InfoItem icon={<Handshake size={15} aria-hidden />} label="交易方式" value={tradeLabel} />
                  <InfoItem
                    icon={<MapPinned size={15} aria-hidden />}
                    label="面交地点"
                    value={listing.pickupLocation || '与卖家另行约定'}
                  />
                  <InfoItem icon={<MapPin size={15} aria-hidden />} label="所在校区" value={listing.campus} />
                  <InfoItem icon={<Sparkles size={15} aria-hidden />} label="商品成色" value={listing.condition} />
                  <InfoItem
                    icon={<Clock size={15} aria-hidden />}
                    label="发布时间"
                    value={formatDate(listing.publishedAt || listing.createdAt, 'YYYY年M月D日 HH:mm')}
                  />
                  <InfoItem
                    icon={<RefreshCw size={15} aria-hidden />}
                    label="最近更新"
                    value={formatDate(listing.updatedAt, 'YYYY年M月D日 HH:mm')}
                  />
                </dl>
              </section>

              <section className="mt-6 rounded-[24px] border border-gold-soft/80 bg-gold-soft/25 p-5">
                <div className="flex items-start gap-3">
                  <span className="grid h-10 w-10 shrink-0 place-items-center rounded-2xl bg-card text-[#8a682f] shadow-[0_10px_22px_-18px_rgba(62,39,23,.55)]">
                    <ShieldCheck size={18} aria-hidden />
                  </span>
                  <div>
                    <h2 className="font-serif text-[16px] font-bold text-ink">面交安全提示</h2>
                    <p className="mt-1.5 text-[12px] leading-[1.85] text-ink-soft/80">
                      建议约在校内公共区域面交，如图书馆南门、明德楼大厅；当面验货后再确认收货。不要脱离平台转账，也不要点击陌生链接。
                    </p>
                    <Link
                      to="/rules#safety"
                      className="link-underline mt-2 inline-flex items-center gap-1 text-[11.5px] font-medium text-ink-soft"
                    >
                      查看完整安全指南 <ArrowUpRight size={12} />
                    </Link>
                  </div>
                </div>
              </section>
            </div>
          </div>

          {/* related */}
          {related.length > 0 ? (
            <section className="mt-14 sm:mt-20">
              <SectionHeading
                eyebrow="YOU MAY ALSO LIKE · 相关推荐"
                title="同类好物，也值得看看"
                description={`来自「${listing.category.name}」的更多在售好物`}
                action={
                  <Link
                    to={`/browse?category=${encodeURIComponent(listing.category.slug)}`}
                    className="btn btn-secondary btn-sm"
                  >
                    查看全部 <ArrowRight size={14} />
                  </Link>
                }
              />
              <div className="mt-6 grid grid-cols-2 gap-x-4 gap-y-8 sm:gap-x-5 sm:gap-y-10 md:grid-cols-4">
                {related.slice(0, 4).map((item, i) => (
                  <div key={item.id} className={cn('animate-rise', `stagger-${Math.min(i + 1, 5)}`)}>
                    <ListingCard
                      listing={item}
                      onFavoriteChange={(next) => handleRelatedFavorite(item.id, next)}
                    />
                  </div>
                ))}
              </div>
            </section>
          ) : null}
        </div>
      </div>

      {/* mobile / tablet bottom action bar */}
      <div
        className="fixed inset-x-0 bottom-[66px] z-30 border-t border-line/80 bg-cream/95 px-4 py-2.5 backdrop-blur-xl md:bottom-0 lg:hidden"
        style={{ paddingBottom: 'max(0.625rem, env(safe-area-inset-bottom))' }}
      >
        <div className="mx-auto flex max-w-2xl items-center gap-2.5">
          <div className="min-w-0 flex-1">
            {isActive ? <Points value={listing.pricePoints} size="md" /> : <ListingStatusBadge status={listing.status} />}
            <p className="mt-1 truncate text-[10px] text-muted">{listing.title}</p>
          </div>
          {isSeller ? (
            <Link to="/me/listings" className="btn btn-primary h-11 shrink-0 px-5">
              <Settings2 size={16} /> 管理我的商品
            </Link>
          ) : (
            <>
              {canFavorite || isFavorite ? (
                <Button
                  variant="secondary"
                  size="icon"
                  onClick={() => void handleFavorite()}
                  disabled={!canFavorite}
                  loading={favLoading}
                  aria-label={isFavorite ? '取消收藏' : '收藏这件好物'}
                  className="h-11 w-11"
                >
                  {favLoading ? null : (
                    <Heart size={18} className={cn(isFavorite && 'fill-crimson-600 text-crimson-600')} aria-hidden />
                  )}
                </Button>
              ) : null}
              <Button
                className="h-11 min-w-0 flex-1 px-5"
                onClick={openBuy}
                disabled={!isActive}
                icon={<Handshake size={17} />}
              >
                {primaryLabel}
              </Button>
            </>
          )}
        </div>
      </div>

      <PurchaseModal
        open={buyOpen}
        listing={listing}
        onClose={() => setBuyOpen(false)}
        onListingStale={() => setReloadKey((k) => k + 1)}
      />
      <OfferModal
        open={offerOpen}
        listing={listing}
        onClose={() => setOfferOpen(false)}
        onSubmitted={(count) =>
          setData((prev) => (prev ? { ...prev, listing: { ...prev.listing, offersCount: count } } : prev))
        }
      />
      <ReportModal
        open={reportOpen}
        onClose={() => setReportOpen(false)}
        targetType="listing"
        targetId={listing.id}
        targetName={listing.title}
      />
    </>
  );
}
