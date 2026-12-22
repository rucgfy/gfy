import { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import {
  ArrowLeft,
  ArrowRight,
  CalendarDays,
  ChevronRight,
  CircleAlert,
  Flag,
  MapPin,
  MessageSquareQuote,
  Package,
  PackageOpen,
  Pencil,
  Plus,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  UserCheck,
  UserPlus,
  UserRoundX,
} from 'lucide-react';
import { toast } from 'sonner';
import type { Review, UserProfileResponse } from '@shared/types';
import {
  Avatar,
  Badge,
  Button,
  EmptyState,
  RatingStars,
  Skeleton,
  Tabs,
  VerifiedMark,
} from '@/components/ui';
import { ListingCard, ListingCardSkeleton } from '@/components/ListingCard';
import { api, ApiError, errorMessage } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { cn } from '@/lib/cn';
import { formatDate, termText } from '@/lib/format';
import { ReportModal } from '@/components/storefront/report-modal';
import { useDocumentTitle } from '@/components/storefront/use-document-title';

/* -------------------------------------------------------------------------- */
/* Review card                                                                */
/* -------------------------------------------------------------------------- */

function ReviewCard({ review }: { review: Review }) {
  const reviewer = review.reviewer;
  const roleLabel = review.role === 'buyer_to_seller' ? '来自买家' : '来自卖家';

  return (
    <article className="rounded-[22px] border border-line/80 bg-card p-5 transition-shadow duration-300 hover:shadow-[0_24px_48px_-38px_rgba(62,39,23,.55)] sm:p-6">
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 items-center gap-3">
          {reviewer ? (
            <Link
              to={`/user/${reviewer.id}`}
              className="shrink-0 rounded-full transition hover:opacity-90"
              aria-label={`查看 ${reviewer.nickname} 的主页`}
            >
              <Avatar user={reviewer} size="md" />
            </Link>
          ) : (
            <Avatar user={null} size="md" />
          )}
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-1.5">
              {reviewer ? (
                <Link
                  to={`/user/${reviewer.id}`}
                  className="truncate font-serif text-[15px] font-bold text-ink transition hover:text-crimson-700"
                >
                  {reviewer.nickname}
                </Link>
              ) : (
                <span className="font-serif text-[15px] font-bold text-ink">一位同学</span>
              )}
              {reviewer?.verified ? <VerifiedMark /> : null}
              <Badge tone="neutral">{roleLabel}</Badge>
            </div>
            <p className="mt-1 truncate text-[11px] text-muted">
              {reviewer?.school ? `${reviewer.school} · ` : ''}
              {reviewer ? termText(reviewer.degree, reviewer.grade) : '拾集同学'}
            </p>
          </div>
        </div>
        <div className="flex shrink-0 flex-col items-end gap-1.5">
          <RatingStars rating={review.rating} showValue={false} size={13} />
          <span className="text-[10.5px] text-muted">{formatDate(review.createdAt, 'YYYY年M月D日')}</span>
        </div>
      </div>

      {review.content ? (
        <p className="mt-4 whitespace-pre-line text-[13.5px] leading-[1.95] text-ink-soft">{review.content}</p>
      ) : (
        <p className="mt-4 text-[12.5px] italic leading-relaxed text-muted">
          这位同学没有留下文字，只留下了 {review.rating} 星评价。
        </p>
      )}

      {review.tags?.length ? (
        <div className="mt-3.5 flex flex-wrap gap-1.5">
          {review.tags.map((tag) => (
            <span key={tag} className="rounded-full bg-cream px-2.5 py-1 text-[11px] text-ink-soft">
              “{tag}”
            </span>
          ))}
        </div>
      ) : null}

      {review.listingTitle ? (
        <div className="mt-4 flex items-center gap-2 border-t border-line/60 pt-3 text-[11px] text-muted">
          <Package size={12} className="shrink-0" aria-hidden />
          <span className="shrink-0">交易商品</span>
          <span className="truncate text-ink-soft">{review.listingTitle}</span>
        </div>
      ) : null}
    </article>
  );
}

/* -------------------------------------------------------------------------- */
/* Loading / error views                                                      */
/* -------------------------------------------------------------------------- */

function ProfileSkeleton() {
  return (
    <div className="pb-16 pt-5 sm:pt-7" aria-busy="true" aria-label="同学主页加载中">
      <div className="shell">
        <div className="flex items-center gap-2">
          <Skeleton className="h-3 w-12" />
          <Skeleton className="h-3 w-3 rounded-full" />
          <Skeleton className="h-3 w-20" />
        </div>
        <div className="mt-5 overflow-hidden rounded-[30px] border border-line/70 bg-card">
          <Skeleton className="h-[150px] w-full rounded-none sm:h-[210px]" />
          <div className="px-5 pb-7 sm:px-9">
            <div className="-mt-12 flex items-end gap-4 sm:-mt-14">
              <Skeleton className="h-[112px] w-[112px] shrink-0 rounded-full border-[5px] border-card" />
              <div className="flex-1 space-y-2.5 pb-2">
                <Skeleton className="h-7 w-44" />
                <Skeleton className="h-4 w-64" />
              </div>
            </div>
            <Skeleton className="mt-5 h-4 w-full max-w-xl" />
            <Skeleton className="mt-2 h-4 w-2/3 max-w-md" />
            <Skeleton className="mt-6 h-[104px] w-full rounded-[22px]" />
          </div>
        </div>
        <div className="mt-8 flex items-center justify-between">
          <Skeleton className="h-10 w-64 rounded-full" />
          <Skeleton className="h-4 w-40" />
        </div>
        <div className="mt-6 grid grid-cols-2 gap-x-5 gap-y-9 md:grid-cols-3 xl:grid-cols-4">
          {Array.from({ length: 4 }).map((_, i) => (
            <ListingCardSkeleton key={i} />
          ))}
        </div>
      </div>
    </div>
  );
}

function ProfileNotFound() {
  return (
    <div className="shell flex min-h-[62vh] flex-col items-center justify-center py-16 text-center">
      <div className="grid h-16 w-16 place-items-center rounded-[22px] border border-line bg-card text-crimson-700 shadow-[0_18px_40px_-28px_rgba(58,36,20,.55)]">
        <UserRoundX size={28} strokeWidth={1.7} aria-hidden />
      </div>
      <p className="mt-6 font-serif text-[11px] font-semibold tracking-[0.22em] text-muted">404 · MEMBER NOT FOUND</p>
      <h1 className="mt-2 font-serif text-[28px] font-bold tracking-tight text-ink sm:text-[32px]">没有找到这位同学。</h1>
      <p className="mt-3 max-w-md text-[13px] leading-relaxed text-muted">
        链接可能不太对，或者这位同学已经不在拾集了。去逛逛其他好物吧。
      </p>
      <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
        <Link to="/browse" className="btn btn-primary">
          去逛闲置 <ArrowRight size={15} />
        </Link>
        <Link to="/" className="btn btn-secondary">
          <ArrowLeft size={15} /> 回到首页
        </Link>
      </div>
    </div>
  );
}

function ProfileError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="shell flex min-h-[62vh] flex-col items-center justify-center py-16 text-center">
      <div className="grid h-16 w-16 place-items-center rounded-[22px] border border-line bg-card text-crimson-700 shadow-[0_18px_40px_-28px_rgba(58,36,20,.55)]">
        <CircleAlert size={28} strokeWidth={1.7} aria-hidden />
      </div>
      <p className="mt-6 font-serif text-[11px] font-semibold tracking-[0.22em] text-muted">OOPS · 主页加载失败</p>
      <h1 className="mt-2 font-serif text-[26px] font-bold tracking-tight text-ink sm:text-[30px]">这位同学的主页暂时没有加载出来</h1>
      <p className="mt-3 max-w-md text-[13px] leading-relaxed text-muted">{message || '网络好像开了个小差，请稍后再试。'}</p>
      <Button className="mt-6" onClick={onRetry} icon={<RefreshCw size={15} />}>
        重新加载
      </Button>
      <Link to="/browse" className="link-underline mt-4 text-[12.5px] text-ink-soft">
        或者，先去逛逛闲置
      </Link>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Page                                                                       */
/* -------------------------------------------------------------------------- */

export default function UserProfilePage() {
  const { id } = useParams<{ id: string }>();
  const userId = Number(id);
  const validId = Number.isInteger(userId) && userId > 0;
  const { user } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();
  const tab: 'listings' | 'reviews' = searchParams.get('tab') === 'reviews' ? 'reviews' : 'listings';

  const [data, setData] = useState<UserProfileResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [notFound, setNotFound] = useState(false);
  const [failed, setFailed] = useState(false);
  const [error, setError] = useState('');
  const [reloadKey, setReloadKey] = useState(0);
  const [followLoading, setFollowLoading] = useState(false);
  const [reportOpen, setReportOpen] = useState(false);

  useDocumentTitle(data ? `${data.user.nickname} 的主页` : '同学主页');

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
    setReportOpen(false);
    api<UserProfileResponse>(`/users/${userId}`)
      .then((res) => {
        if (alive) setData(res);
      })
      .catch((err) => {
        if (!alive) return;
        if (err instanceof ApiError && err.status === 404) setNotFound(true);
        else {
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
  }, [userId, validId, reloadKey]);

  if (loading) return <ProfileSkeleton />;
  if (notFound) return <ProfileNotFound />;
  if (failed || !data) return <ProfileError message={error} onRetry={() => setReloadKey((k) => k + 1)} />;

  const person = data.user;
  const { listings, reviews, stats } = data;
  const totalDeals = (stats.completedAsSeller ?? 0) + (stats.completedAsBuyer ?? 0);
  const ratingBuckets = [5, 4, 3, 2, 1].map((star) => ({
    star,
    count: reviews.filter((review) => review.rating === star).length,
  }));
  const reviewBase = reviews.length || 1;
  const redirectParam = encodeURIComponent(location.pathname + location.search);

  function setTab(value: string) {
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (value === 'reviews') next.set('tab', 'reviews');
        else next.delete('tab');
        return next;
      },
      { replace: true },
    );
  }

  async function handleFollow() {
    if (followLoading) return;
    if (!user) {
      toast('登录后即可关注这位同学');
      navigate(`/login?redirect=${redirectParam}`);
      return;
    }
    setFollowLoading(true);
    try {
      const res = await api<{ following: boolean; followerCount: number }>(`/users/${person.id}/follow`, {
        method: 'POST',
      });
      setData((prev) =>
        prev
          ? {
              ...prev,
              isFollowing: res.following,
              user: { ...prev.user, followerCount: res.followerCount },
              stats: { ...prev.stats, followerCount: res.followerCount },
            }
          : prev,
      );
      toast.success(res.following ? '已关注这位同学' : '已取消关注');
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setFollowLoading(false);
    }
  }

  function openReport() {
    if (!user) {
      toast('登录后即可举报违规用户');
      navigate(`/login?redirect=${redirectParam}`);
      return;
    }
    setReportOpen(true);
  }

  function handleFavorite(itemId: number, next: { isFavorite: boolean; favoriteCount: number }) {
    setData((prev) =>
      prev
        ? {
            ...prev,
            listings: prev.listings.map((item) => (item.id === itemId ? { ...item, ...next } : item)),
          }
        : prev,
    );
  }

  return (
    <>
      <div className="pb-14 pt-5 sm:pb-16 sm:pt-7">
        <div className="shell">
          <nav aria-label="面包屑" className="flex items-center gap-1.5 text-[11.5px] text-muted">
            <Link to="/" className="rounded transition hover:text-crimson-700">
              首页
            </Link>
            <ChevronRight size={12} className="text-line-strong" aria-hidden />
            <Link to="/browse" className="rounded transition hover:text-crimson-700">
              逛闲置
            </Link>
            <ChevronRight size={12} className="text-line-strong" aria-hidden />
            <span className="max-w-[180px] truncate text-ink-soft">同学主页 · {person.nickname}</span>
          </nav>

          {/* profile header */}
          <section className="mt-5 overflow-hidden rounded-[28px] border border-line/80 bg-card shadow-[0_34px_80px_-60px_rgba(62,39,23,.6)] sm:rounded-[34px]">
            <div className="relative h-[150px] overflow-hidden sm:h-[200px] lg:h-[220px]">
              <div aria-hidden className="absolute inset-0 bg-[#241a15]" />
              <div
                aria-hidden
                className="absolute inset-0"
                style={{
                  background:
                    'radial-gradient(900px 380px at 86% -20%, rgba(155,28,44,.88), transparent 65%), radial-gradient(620px 300px at 6% 120%, rgba(174,133,71,.5), transparent 65%), linear-gradient(115deg, #2b1d16 0%, #3a211b 45%, #5c1b25 100%)',
                }}
              />
              <div
                aria-hidden
                className="absolute inset-0 opacity-60"
                style={{
                  backgroundImage:
                    'repeating-linear-gradient(115deg, rgba(255,255,255,.055) 0px, rgba(255,255,255,.055) 1px, transparent 1px, transparent 12px)',
                }}
              />
              <div
                aria-hidden
                className="pointer-events-none absolute -bottom-8 right-3 select-none font-serif text-[100px] font-bold leading-none tracking-[0.02em] text-cream/[0.06] sm:right-10 sm:text-[150px]"
              >
                实事求是
              </div>
              <div className="absolute left-5 top-5 flex items-center gap-2 text-[9px] font-semibold uppercase tracking-[0.22em] text-cream/55 sm:left-9 sm:top-7 sm:text-[10px]">
                <span className="h-1.5 w-1.5 rounded-full bg-[#d3a965]" aria-hidden />
                拾集同学录 · MEMBER PROFILE
              </div>
              <div
                aria-hidden
                className="absolute right-5 top-5 hidden rotate-[6deg] flex-col items-center rounded-[14px] border border-[#e6c38c]/35 px-3 py-2 text-center text-[#f0d3a3]/75 sm:flex sm:right-9 sm:top-7"
              >
                <span className="font-serif text-[15px] font-bold tracking-[0.14em]">实事求是</span>
                <span className="mt-0.5 text-[7px] font-semibold uppercase tracking-[0.24em]">RUC · SINCE 2025</span>
              </div>
              <div
                aria-hidden
                className="absolute bottom-4 right-5 hidden items-center gap-1.5 text-[9px] font-semibold uppercase tracking-[0.2em] text-cream/30 lg:flex"
              >
                <span className="h-px w-8 bg-cream/25" /> Shiji · Campus Profile
              </div>
            </div>

            <div className="relative px-5 pb-6 sm:px-9 sm:pb-8">
              <div className="flex flex-col gap-5 sm:flex-row sm:items-end sm:justify-between">
                <div className="flex min-w-0 flex-col gap-4 sm:flex-row sm:items-end">
                  <div className="w-fit self-start -mt-12 shrink-0 rounded-full border-[5px] border-card bg-card shadow-[0_18px_36px_-22px_rgba(40,25,15,.6)] sm:-mt-14">
                    <Avatar user={person} size={112} />
                  </div>
                  <div className="min-w-0 sm:pb-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <h1 className="font-serif text-[28px] font-bold leading-tight tracking-tight text-ink sm:text-[32px]">
                        {person.nickname}
                      </h1>
                      {person.verified ? <VerifiedMark showLabel /> : null}
                      {data.isSelf ? <Badge tone="red">这是你</Badge> : null}
                    </div>
                    <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-[12px] text-ink-soft">
                      <span className="font-medium">{person.school}</span>
                      <span className="h-3 w-px bg-line-strong" aria-hidden />
                      <span>{termText(person.degree, person.grade)}</span>
                      <span className="h-3 w-px bg-line-strong" aria-hidden />
                      <span className="inline-flex items-center gap-1">
                        <MapPin size={12} aria-hidden />
                        {person.campus}
                      </span>
                    </div>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2 sm:shrink-0">
                  {data.isSelf ? (
                    <>
                      <Link to="/me" className="btn btn-secondary">
                        <Pencil size={15} /> 编辑资料
                      </Link>
                      <Link to="/publish" className="btn btn-primary">
                        <Plus size={15} /> 发布闲置
                      </Link>
                    </>
                  ) : (
                    <>
                      <Button
                        variant={data.isFollowing ? 'secondary' : 'primary'}
                        onClick={() => void handleFollow()}
                        loading={followLoading}
                        icon={data.isFollowing ? <UserCheck size={16} /> : <UserPlus size={16} />}
                      >
                        {data.isFollowing ? '已关注' : '关注 TA'}
                      </Button>
                      <Button variant="ghost" onClick={openReport} icon={<Flag size={15} />} className="text-muted">
                        举报
                      </Button>
                    </>
                  )}
                </div>
              </div>

              <p className="mt-5 max-w-2xl whitespace-pre-line text-[13px] leading-[1.95] text-ink-soft/85">
                {person.bio || '这位同学还没有留下简介，但好物会替 TA 说话。'}
              </p>

              <dl className="mt-6 grid grid-cols-2 gap-x-4 gap-y-5 rounded-[22px] border border-line/70 bg-cream/55 px-5 py-4 sm:grid-cols-5 sm:gap-x-0 sm:gap-y-0 sm:divide-x sm:divide-line/70">
                <div className="min-w-0 sm:pr-4">
                  <dt className="text-[10.5px] tracking-wide text-muted">综合评分</dt>
                  <dd className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1">
                    <span className="font-serif text-[24px] font-bold leading-none text-ink tabular-nums">
                      {Number(stats.ratingAvg || 0).toFixed(1)}
                    </span>
                    <RatingStars rating={stats.ratingAvg} showValue={false} size={12} />
                  </dd>
                  <p className="mt-1.5 text-[10.5px] text-muted">{stats.ratingCount} 条评价</p>
                </div>
                <div className="min-w-0 sm:px-4">
                  <dt className="text-[10.5px] tracking-wide text-muted">累计成交</dt>
                  <dd className="mt-1.5 font-serif text-[24px] font-bold leading-none text-ink tabular-nums">
                    {totalDeals}
                    <span className="ml-1 text-[10px] font-normal text-muted">单</span>
                  </dd>
                  <p className="mt-1.5 text-[10.5px] text-muted">
                    卖家 {stats.completedAsSeller} · 买家 {stats.completedAsBuyer}
                  </p>
                </div>
                <div className="min-w-0 sm:px-4">
                  <dt className="text-[10.5px] tracking-wide text-muted">粉丝</dt>
                  <dd className="mt-1.5 font-serif text-[24px] font-bold leading-none text-ink tabular-nums">
                    {stats.followerCount}
                    <span className="ml-1 text-[10px] font-normal text-muted">人</span>
                  </dd>
                  <p className="mt-1.5 text-[10.5px] text-muted">关注 TA 的同学</p>
                </div>
                <div className="min-w-0 sm:px-4">
                  <dt className="text-[10.5px] tracking-wide text-muted">关注</dt>
                  <dd className="mt-1.5 font-serif text-[24px] font-bold leading-none text-ink tabular-nums">
                    {stats.followingCount}
                    <span className="ml-1 text-[10px] font-normal text-muted">人</span>
                  </dd>
                  <p className="mt-1.5 text-[10.5px] text-muted">TA 关注的同学</p>
                </div>
                <div className="col-span-2 min-w-0 sm:col-span-1 sm:pl-4">
                  <dt className="text-[10.5px] tracking-wide text-muted">在售好物</dt>
                  <dd className="mt-1.5 font-serif text-[24px] font-bold leading-none text-ink tabular-nums">
                    {stats.activeListings}
                    <span className="ml-1 text-[10px] font-normal text-muted">件</span>
                  </dd>
                  <p className="mt-1.5 text-[10.5px] text-muted">正在等待新主人</p>
                </div>
              </dl>

              <div className="mt-3.5 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[11px] text-muted">
                <span className="inline-flex items-center gap-1.5">
                  <CalendarDays size={12} aria-hidden /> {formatDate(person.createdAt, 'YYYY 年 M 月')}加入拾集
                </span>
                {person.verified ? (
                  <span className="inline-flex items-center gap-1.5">
                    <ShieldCheck size={12} className="text-sage" aria-hidden /> 已通过学号认证
                  </span>
                ) : null}
                <span className="inline-flex items-center gap-1.5">
                  <Sparkles size={12} className="text-gold" aria-hidden /> 校园里的真实同学
                </span>
              </div>
            </div>
          </section>

          {/* tabs */}
          <div className="mt-8 flex flex-wrap items-center justify-between gap-3">
            <Tabs
              items={[
                {
                  value: 'listings',
                  label: '在售好物',
                  count: stats.activeListings,
                  icon: <Package size={14} aria-hidden />,
                },
                {
                  value: 'reviews',
                  label: '收到的评价',
                  count: stats.ratingCount,
                  icon: <MessageSquareQuote size={14} aria-hidden />,
                },
              ]}
              value={tab}
              onChange={setTab}
            />
            <span className="text-[11.5px] text-muted">
              {tab === 'listings' ? '只展示审核通过、正在流转的好物' : '来自真实成交后的双向评价'}
            </span>
          </div>

          <div className="mt-6">
            {tab === 'listings' ? (
              listings.length ? (
                <div className="grid grid-cols-2 gap-x-4 gap-y-8 sm:gap-x-5 sm:gap-y-10 md:grid-cols-3 xl:grid-cols-4">
                  {listings.map((item, i) => (
                    <div key={item.id} className={cn('animate-rise', `stagger-${Math.min((i % 4) + 1, 5)}`)}>
                      <ListingCard
                        listing={item}
                        priority={i < 4}
                        onFavoriteChange={(next) => handleFavorite(item.id, next)}
                      />
                    </div>
                  ))}
                </div>
              ) : (
                <EmptyState
                  icon={<PackageOpen size={24} />}
                  title={data.isSelf ? '你还没有在售的好物' : '这位同学还没有在售的好物'}
                  description={
                    data.isSelf
                      ? '把闲置发布出来，让它遇见刚好需要的同学。'
                      : '改天再来看看，或者去逛逛其他同学的好物。'
                  }
                  action={
                    data.isSelf ? (
                      <Link to="/publish" className="btn btn-primary">
                        <Plus size={15} /> 发布闲置
                      </Link>
                    ) : (
                      <Link to="/browse" className="btn btn-primary">
                        去逛闲置 <ArrowRight size={14} />
                      </Link>
                    )
                  }
                />
              )
            ) : reviews.length ? (
              <div className="grid grid-cols-1 gap-6 lg:grid-cols-[260px_minmax(0,1fr)] lg:gap-7">
                <aside className="lg:sticky lg:top-[88px] lg:self-start">
                  <div className="rounded-[24px] border border-line/80 bg-card p-5 shadow-[0_22px_44px_-38px_rgba(62,39,23,.5)]">
                    <p className="text-[10px] font-semibold tracking-[0.18em] text-muted">RATING SUMMARY</p>
                    <div className="mt-4 flex items-end gap-3">
                      <span className="font-serif text-[48px] font-bold leading-none text-ink tabular-nums">
                        {Number(stats.ratingAvg || 0).toFixed(1)}
                      </span>
                      <div className="pb-1">
                        <RatingStars rating={stats.ratingAvg} showValue={false} size={14} />
                        <p className="mt-1.5 text-[11px] text-muted">{stats.ratingCount} 条真实评价</p>
                      </div>
                    </div>
                    <div className="mt-5 space-y-2">
                      {ratingBuckets.map((bucket) => (
                        <div key={bucket.star} className="flex items-center gap-2.5 text-[11px] text-muted">
                          <span className="w-7 shrink-0 tabular-nums">{bucket.star} 星</span>
                          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-line/70" aria-hidden>
                            <div
                              className="h-full rounded-full bg-gold"
                              style={{ width: `${Math.round((bucket.count / reviewBase) * 100)}%` }}
                            />
                          </div>
                          <span className="w-6 shrink-0 text-right tabular-nums">{bucket.count}</span>
                        </div>
                      ))}
                    </div>
                    <div className="mt-5 flex items-start gap-2 border-t border-line/70 pt-4 text-[11px] leading-relaxed text-muted">
                      <Sparkles size={13} className="mt-0.5 shrink-0 text-gold" aria-hidden />
                      评价来自已完成订单，真实且不可修改。
                    </div>
                  </div>
                </aside>
                <div className="min-w-0 space-y-4">
                  {reviews.map((review) => (
                    <ReviewCard key={review.id} review={review} />
                  ))}
                  {stats.ratingCount > reviews.length ? (
                    <p className="pt-1 text-center text-[11px] text-muted">仅展示最近 {reviews.length} 条评价</p>
                  ) : null}
                </div>
              </div>
            ) : (
              <EmptyState
                icon={<MessageSquareQuote size={24} />}
                title="还没有收到评价"
                description="完成一次交易后，对方的真实评价会出现在这里。"
              />
            )}
          </div>
        </div>
      </div>

      <ReportModal
        open={reportOpen}
        onClose={() => setReportOpen(false)}
        targetType="user"
        targetId={person.id}
        targetName={person.nickname}
      />
    </>
  );
}
