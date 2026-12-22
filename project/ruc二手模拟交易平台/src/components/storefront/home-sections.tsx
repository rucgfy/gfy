import { useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import {
  ArrowRight,
  ArrowUpRight,
  BadgeCheck,
  Check,
  ChevronDown,
  Coins,
  GraduationCap,
  HeartHandshake,
  KeyRound,
  MapPin,
  Megaphone,
  PackageOpen,
  Plus,
  Sparkles,
  Wallet,
} from 'lucide-react';
import type { Announcement, Category, Listing, WantedPost } from '@shared/types';
import { ListingCard, ListingCardSkeleton } from '@/components/ListingCard';
import { Avatar, Points, SectionHeading, Skeleton, VerifiedMark } from '@/components/ui';
import { cn } from '@/lib/cn';
import { formatDate, timeAgo } from '@/lib/format';
import { categoryTone, resolveCategoryIcon, wantedBudgetShort } from './catalog';
import { SmartImage } from './smart-image';

type FavoriteHandler = (id: number, next: { isFavorite: boolean; favoriteCount: number }) => void;

/* -------------------------------------------------------------------------- */
/* Announcements                                                              */
/* -------------------------------------------------------------------------- */

export function AnnouncementBar({ announcements }: { announcements: Announcement[] }) {
  const [open, setOpen] = useState(false);
  if (!announcements.length) return null;
  const first = announcements[0];
  const hasMore = announcements.length > 1 || Boolean(first.content);

  return (
    <section className="mt-4 overflow-hidden rounded-[18px] border border-line/70 bg-card/70 backdrop-blur-sm" aria-label="平台公告">
      <div className="flex items-center gap-3 px-4 py-2.5 sm:px-5">
        <span className="inline-flex shrink-0 items-center gap-1.5 text-[11px] font-semibold tracking-[0.12em] text-crimson-700">
          <Megaphone size={14} aria-hidden />
          公告
        </span>
        <span className="h-3 w-px shrink-0 bg-line" aria-hidden />
        <button
          type="button"
          onClick={() => hasMore && setOpen((v) => !v)}
          aria-expanded={hasMore ? open : undefined}
          className={cn(
            'flex min-w-0 flex-1 items-center gap-2 text-left',
            hasMore && 'cursor-pointer rounded-lg transition hover:text-crimson-700',
          )}
        >
          <span className="shrink-0 rounded-full bg-crimson-50 px-2 py-0.5 text-[10px] font-medium text-crimson-700">
            {first.tag || '通知'}
          </span>
          <span className="truncate text-[12.5px] text-ink-soft">{first.title}</span>
        </button>
        <span className="hidden shrink-0 text-[11px] text-muted sm:inline">{formatDate(first.createdAt, 'M月D日')}</span>
        {hasMore ? (
          <button
            type="button"
            onClick={() => setOpen((v) => !v)}
            aria-label={open ? '收起公告' : '展开全部公告'}
            aria-expanded={open}
            className="grid h-8 w-8 shrink-0 place-items-center rounded-full text-muted transition hover:bg-ink/5 hover:text-ink"
          >
            <ChevronDown size={15} className={cn('transition-transform duration-200', open && 'rotate-180')} />
          </button>
        ) : null}
      </div>
      {open ? (
        <div className="animate-fade-in border-t border-line/70 bg-cream/55 px-4 py-3.5 sm:px-5">
          <ul className="space-y-3.5">
            {announcements.map((item) => (
              <li key={item.id} className="flex gap-2.5">
                <span className="mt-[2px] h-fit shrink-0 rounded-full bg-crimson-50 px-2 py-0.5 text-[10px] font-medium text-crimson-700">
                  {item.tag || '通知'}
                </span>
                <div className="min-w-0">
                  <p className="text-[12.5px] font-medium text-ink">{item.title}</p>
                  {item.content ? <p className="mt-1 whitespace-pre-line text-[12px] leading-[1.8] text-muted">{item.content}</p> : null}
                  <p className="mt-1 text-[10.5px] text-muted/70">{formatDate(item.createdAt)}</p>
                </div>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}

/* -------------------------------------------------------------------------- */
/* Categories                                                                 */
/* -------------------------------------------------------------------------- */

export function CategorySection({ categories }: { categories: Category[] }) {
  if (!categories.length) return null;
  return (
    <section className="mt-14 sm:mt-20">
      <SectionHeading
        eyebrow="01 / CATEGORIES · 分类漫游"
        title="按兴趣，逛一逛"
        description="八个分类，装下校园生活的角角落落。总有一件，刚好是你需要的。"
        action={
          <Link to="/browse" className="btn btn-ghost btn-sm text-ink-soft">
            查看全部好物 <ArrowRight size={14} />
          </Link>
        }
      />
      <div className="mt-7 grid grid-cols-2 gap-3 sm:grid-cols-4 sm:gap-4 lg:mt-9 lg:grid-cols-8">
        {categories.slice(0, 8).map((cat, i) => {
          const Icon = resolveCategoryIcon(cat.icon, cat.slug);
          return (
            <div key={cat.id} className={cn('animate-rise', `stagger-${Math.min(i + 1, 5)}`)}>
              <Link
                to={`/browse?category=${encodeURIComponent(cat.slug)}`}
                className="group relative flex h-full flex-col overflow-hidden rounded-[22px] border border-line/80 bg-card p-4 transition-all duration-300 hover:-translate-y-1 hover:border-line-strong hover:shadow-[0_24px_44px_-32px_rgba(62,39,23,.6)]"
              >
                <span className={cn('grid h-11 w-11 place-items-center rounded-[15px] transition-transform duration-300 group-hover:scale-105', categoryTone(cat.slug))}>
                  <Icon size={20} strokeWidth={1.75} aria-hidden />
                </span>
                <span className="mt-4 font-serif text-[15.5px] font-bold leading-snug text-ink transition-colors group-hover:text-crimson-700">
                  {cat.name}
                </span>
                <span className="mt-1 text-[10.5px] text-muted">
                  {typeof cat.listingCount === 'number' ? `${cat.listingCount} 件在售` : cat.description || '去逛逛'}
                </span>
                <ArrowUpRight
                  size={15}
                  aria-hidden
                  className="pointer-events-none absolute right-3.5 top-4 text-muted/45 transition-all duration-300 group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-crimson-600"
                />
              </Link>
            </div>
          );
        })}
      </div>
    </section>
  );
}

/* -------------------------------------------------------------------------- */
/* Small inline empty state                                                   */
/* -------------------------------------------------------------------------- */

function HomeEmpty({
  icon,
  title,
  description,
  to,
  actionLabel,
}: {
  icon: ReactNode;
  title: string;
  description: string;
  to: string;
  actionLabel: string;
}) {
  return (
    <div className="mt-7 flex flex-col items-center justify-center rounded-[24px] border border-dashed border-line-strong bg-cream/45 px-6 py-11 text-center">
      <span className="mb-3 grid h-12 w-12 place-items-center rounded-2xl bg-card text-crimson-600 shadow-[0_10px_24px_-18px_rgba(62,39,23,.5)]">
        {icon}
      </span>
      <h3 className="font-serif text-[17px] font-bold text-ink">{title}</h3>
      <p className="mt-1.5 max-w-sm text-[12.5px] leading-relaxed text-muted">{description}</p>
      <Link to={to} className="btn btn-secondary btn-sm mt-4">
        {actionLabel} <ArrowRight size={13} />
      </Link>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Featured                                                                   */
/* -------------------------------------------------------------------------- */

export function FeaturedSection({ listings, onFavoriteChange }: { listings: Listing[]; onFavoriteChange: FavoriteHandler }) {
  return (
    <section className="mt-14 sm:mt-20">
      <SectionHeading
        eyebrow="02 / EDITOR'S PICK · 本期精选"
        title="被反复收藏的几件好物"
        description="从真实的校园流转里，被最多同学放进心愿单的闲置。每一件，都还有下一段故事。"
        action={
          <span className="hidden sm:inline-flex">
            <Link to="/browse?sort=popular" className="btn btn-secondary btn-sm">
              查看全部精选 <ArrowRight size={14} />
            </Link>
          </span>
        }
      />
      {listings.length ? (
        <div className="mt-7 grid grid-cols-2 gap-x-4 gap-y-8 sm:gap-x-6 sm:gap-y-10 lg:mt-9 lg:grid-cols-4">
          {listings.slice(0, 4).map((item, i) => (
            <div key={item.id} className={cn('animate-rise', `stagger-${Math.min(i + 1, 5)}`)}>
              <ListingCard
                listing={item}
                priority={i < 2}
                onFavoriteChange={(next) => onFavoriteChange(item.id, next)}
              />
            </div>
          ))}
        </div>
      ) : (
        <HomeEmpty
          icon={<PackageOpen size={22} />}
          title="精选好物还在路上"
          description="等一等，等同学们把心爱的闲置挂出来。也可以先去全部好物里逛逛。"
          to="/browse"
          actionLabel="去逛闲置"
        />
      )}
    </section>
  );
}

/* -------------------------------------------------------------------------- */
/* Graduation editorial                                                       */
/* -------------------------------------------------------------------------- */

function GraduationCard({ item, index }: { item: Listing; index: number }) {
  return (
    <Link
      to={`/item/${item.id}`}
      className="group relative flex w-[236px] shrink-0 snap-start flex-col overflow-hidden rounded-[22px] border border-cream/10 bg-[#fbf8f2] p-2.5 text-ink shadow-[0_24px_50px_-32px_rgba(0,0,0,.75)] transition-transform duration-300 hover:-translate-y-1 sm:w-[260px] lg:w-auto"
    >
      <div className="relative aspect-[4/3] overflow-hidden rounded-[16px] bg-[#e9e1d4]">
        <SmartImage
          src={item.images?.[0]}
          alt={item.title}
          loading="lazy"
          className="h-full w-full object-cover transition-transform duration-700 ease-out group-hover:scale-[1.05]"
        />
        <span className="absolute left-2.5 top-2.5 rounded-full bg-cream/90 px-2.5 py-1 text-[10px] font-semibold leading-none text-ink backdrop-blur-sm">
          {item.condition}
        </span>
        <span className="absolute bottom-2.5 left-2.5 inline-flex items-center gap-1 rounded-full bg-ink/70 px-2.5 py-1 text-[10px] font-medium leading-none text-cream backdrop-blur-sm">
          <GraduationCap size={11} aria-hidden /> 毕业季
        </span>
        <span className="absolute right-2.5 top-2.5 font-serif text-[12px] font-semibold italic tracking-wider text-cream drop-shadow-[0_1px_3px_rgba(0,0,0,.6)]">
          No.0{index + 1}
        </span>
      </div>
      <div className="flex flex-1 flex-col px-1.5 pb-1 pt-3">
        <div className="flex items-center gap-1.5 text-[10px] leading-none text-muted">
          <span className="font-semibold tracking-wide text-crimson-700/85">{item.category.name}</span>
          <span className="h-2.5 w-px bg-line-strong" />
          <span className="inline-flex min-w-0 items-center gap-0.5">
            <MapPin size={10} className="shrink-0" aria-hidden />
            <span className="truncate">{item.campus}</span>
          </span>
        </div>
        <h3 className="clamp-2 mt-1.5 font-serif text-[15.5px] font-bold leading-[1.5] text-ink transition-colors group-hover:text-crimson-700 sm:text-[16.5px]">
          {item.title}
        </h3>
        <div className="mt-auto flex items-center justify-between gap-2 pt-3">
          <Points value={item.pricePoints} size="sm" />
          <span className="grid h-7 w-7 place-items-center rounded-full border border-line text-muted transition-all group-hover:border-crimson-200 group-hover:bg-crimson-50 group-hover:text-crimson-700">
            <ArrowUpRight size={14} aria-hidden />
          </span>
        </div>
      </div>
    </Link>
  );
}

export function GraduationSection({ listings }: { listings: Listing[] }) {
  const items = listings.slice(0, 4);
  if (!items.length) return null;

  return (
    <section className="relative mt-14 overflow-hidden rounded-[28px] bg-[#221a15] px-5 py-9 text-cream shadow-[0_36px_70px_-46px_rgba(34,28,23,.9)] sm:mt-20 sm:rounded-[34px] sm:px-10 sm:py-12 lg:px-14 lg:py-14">
      <div aria-hidden className="pointer-events-none absolute inset-0">
        <div className="absolute inset-0 bg-[radial-gradient(780px_420px_at_86%_0%,rgba(155,28,44,.62),transparent_68%)]" />
        <div className="absolute inset-0 bg-[radial-gradient(560px_300px_at_4%_110%,rgba(174,133,71,.22),transparent_70%)]" />
        <div
          className="absolute inset-0 opacity-[0.35]"
          style={{
            backgroundImage: 'repeating-linear-gradient(115deg, rgba(255,255,255,.06) 0px, rgba(255,255,255,.06) 1px, transparent 1px, transparent 14px)',
          }}
        />
        <div className="absolute -bottom-9 -right-2 select-none font-serif text-[150px] font-bold leading-none tracking-tight text-cream/[0.045] sm:text-[240px]">
          毕业季
        </div>
      </div>

      <div className="relative">
        <div className="flex flex-wrap items-end justify-between gap-5">
          <div className="max-w-2xl">
            <div className="eyebrow" style={{ color: 'rgba(251, 248, 242, 0.5)' }}>
              03 / GRADUATION · 毕业季专题
            </div>
            <h2 className="mt-3 font-serif text-[28px] font-bold leading-[1.28] tracking-tight text-cream sm:text-[36px]">
              轻装告别，<span className="text-[#e9c48e]">把回忆留给下一届。</span>
            </h2>
            <p className="mt-3 max-w-xl text-[12.5px] leading-[1.9] text-cream/60 sm:text-[13.5px]">
              带不走的书、台灯和单车，都是学弟学妹刚好需要的。给它们找一个新主人，也给自己一段轻装的告别。
            </p>
          </div>
          <Link
            to={`/browse?tag=${encodeURIComponent('毕业季')}`}
            className="btn btn-sm shrink-0 border border-cream/25 bg-cream/[0.06] text-cream transition hover:bg-cream/15 md:px-5 md:py-3"
            style={{ borderColor: 'rgba(251, 248, 242, 0.25)' }}
          >
            逛逛毕业季好物 <ArrowRight size={15} />
          </Link>
        </div>

        <div className="no-scrollbar -mx-5 mt-7 flex snap-x snap-mandatory gap-4 overflow-x-auto px-5 pb-2 sm:mx-0 sm:px-0 lg:mt-9 lg:grid lg:grid-cols-4 lg:overflow-visible">
          {items.map((item, i) => (
            <GraduationCard key={item.id} item={item} index={i} />
          ))}
        </div>

        <div className="mt-5 flex flex-wrap items-center gap-x-3 gap-y-2 text-[11px] text-cream/40">
          <span className="inline-flex items-center gap-1.5">
            <GraduationCap size={14} aria-hidden /> 毕业季标签好物
          </span>
          <span className="hidden h-3 w-px bg-cream/15 sm:block" />
          <span>共 {listings.length} 件在售 · 点击卡片查看详情</span>
          <Link to="/wanted" className="ml-auto hidden items-center gap-1 text-cream/55 underline-offset-4 transition hover:text-cream hover:underline sm:inline-flex">
            没找到？去求购墙许个愿 <ArrowRight size={12} />
          </Link>
        </div>
      </div>
    </section>
  );
}

/* -------------------------------------------------------------------------- */
/* Wanted wall preview                                                        */
/* -------------------------------------------------------------------------- */

export function WantedWallSection({ wanted }: { wanted: WantedPost[] }) {
  return (
    <section className="mt-14 sm:mt-20">
      <SectionHeading
        eyebrow="04 / WANTED · 求购墙"
        title="正在找的，也许你刚好有"
        description="写下你想要的，让拥有它的人主动来找你。"
        action={
          <Link to="/wanted" className="btn btn-secondary btn-sm">
            去求购墙看看 <ArrowRight size={14} />
          </Link>
        }
      />
      {wanted.length ? (
        <div className="mt-7 grid grid-cols-1 gap-4 md:grid-cols-3 lg:mt-9 lg:gap-5">
          {wanted.slice(0, 3).map((post, i) => (
            <Link
              key={post.id}
              to="/wanted"
              className="group relative flex flex-col overflow-hidden rounded-[24px] border border-line/80 bg-card p-5 transition-all duration-300 hover:-translate-y-1 hover:border-line-strong hover:shadow-[0_26px_50px_-36px_rgba(62,39,23,.65)] sm:p-6"
            >
              <span aria-hidden className="pointer-events-none absolute -right-1 top-1 select-none font-serif text-[84px] font-bold leading-none text-crimson-100/70">
                “
              </span>
              <div className="relative flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold tracking-wide text-crimson-700">
                  <span className="font-serif italic text-muted/70">寻</span>
                  {String(i + 1).padStart(2, '0')}
                  <span className="h-2.5 w-px bg-line-strong" />
                  {post.category.name}
                </span>
                <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-gold-soft/60 px-2.5 py-1 text-[10.5px] font-semibold leading-none text-[#7d5a26]">
                  <Coins size={11} aria-hidden /> {wantedBudgetShort(post)}
                </span>
              </div>
              <h3 className="relative mt-4 pr-6 font-serif text-[18px] font-bold leading-[1.45] text-ink transition-colors group-hover:text-crimson-700 sm:text-[19px]">
                {post.title}
              </h3>
              <p className="clamp-2 mt-2 text-[12.5px] leading-[1.8] text-muted">
                {post.description || '期待有缘的好物出现。'}
              </p>
              <div className="relative mt-5 flex items-center justify-between gap-2 border-t border-line/70 pt-3.5">
                <span className="flex min-w-0 items-center gap-2">
                  <Avatar user={post.user} size={26} />
                  <span className="truncate text-[11.5px] font-medium text-ink-soft">{post.user.nickname}</span>
                  {post.user.verified ? <VerifiedMark className="shrink-0 scale-90" /> : null}
                </span>
                <span className="flex shrink-0 items-center gap-1.5 text-[10.5px] text-muted">
                  {post.campus ? (
                    <>
                      <MapPin size={11} aria-hidden />
                      {post.campus}
                      <span className="text-line-strong">·</span>
                    </>
                  ) : null}
                  {timeAgo(post.createdAt)}
                </span>
              </div>
            </Link>
          ))}
        </div>
      ) : (
        <HomeEmpty
          icon={<Sparkles size={22} />}
          title="求购墙还在等第一条许愿"
          description="没找到想要的东西？不妨写下第一条求购，让好物来找你。"
          to="/wanted"
          actionLabel="发布求购"
        />
      )}
    </section>
  );
}

/* -------------------------------------------------------------------------- */
/* Latest                                                                     */
/* -------------------------------------------------------------------------- */

export function LatestSection({ listings, onFavoriteChange }: { listings: Listing[]; onFavoriteChange: FavoriteHandler }) {
  return (
    <section className="mt-14 sm:mt-20">
      <SectionHeading
        eyebrow="05 / JUST IN · 最新上架"
        title="刚刚上架的新鲜好物"
        description="看看今天又有哪些闲置，正在等待下一位主人。"
        action={
          <Link to="/browse" className="btn btn-secondary btn-sm">
            查看全部 <ArrowRight size={14} />
          </Link>
        }
      />
      {listings.length ? (
        <div className="mt-7 grid grid-cols-2 gap-x-4 gap-y-8 sm:gap-x-6 sm:gap-y-10 lg:mt-9 lg:grid-cols-4">
          {listings.slice(0, 8).map((item, i) => (
            <div key={item.id} className={cn('animate-rise', `stagger-${Math.min((i % 4) + 1, 5)}`)}>
              <ListingCard listing={item} onFavoriteChange={(next) => onFavoriteChange(item.id, next)} />
            </div>
          ))}
        </div>
      ) : (
        <HomeEmpty
          icon={<PackageOpen size={22} />}
          title="暂时还没有新上架的好物"
          description="把你的闲置挂出来，成为今天的第一件新鲜好物。"
          to="/publish"
          actionLabel="发布闲置"
        />
      )}
    </section>
  );
}

/* -------------------------------------------------------------------------- */
/* Trust strip & publish CTA                                                  */
/* -------------------------------------------------------------------------- */

const TRUST_ITEMS = [
  {
    icon: BadgeCheck,
    title: '学号认证',
    text: '仅限人大同学，用学号完成身份认证，交易对象看得见、找得到。',
  },
  {
    icon: Wallet,
    title: '积分托管',
    text: '下单后积分先冻结在平台，确认收货才结算给卖家，不提前到账。',
  },
  {
    icon: KeyRound,
    title: '6 位交接码',
    text: '当面交接时，买家出示、卖家核验，每一次交付都有凭据。',
  },
  {
    icon: HeartHandshake,
    title: '双向评价',
    text: '成交之后互相评价，让靠谱的同学被更多人看见。',
  },
];

export function TrustSection() {
  return (
    <section className="mt-14 sm:mt-20" aria-label="平台信任保障">
      <div className="rounded-[28px] border border-line/80 bg-cream/55 px-6 py-8 sm:px-8 sm:py-10">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <div className="eyebrow">06 / TRUST · 为什么可以放心流转</div>
            <h2 className="mt-2.5 font-serif text-[24px] font-bold leading-tight tracking-tight text-ink sm:text-[28px]">
              把信任，设计进每一步里。
            </h2>
          </div>
          <Link to="/rules" className="link-underline inline-flex items-center gap-1 text-[12px] font-medium text-ink-soft">
            了解交易规则 <ArrowUpRight size={14} />
          </Link>
        </div>
        <div className="mt-7 grid grid-cols-1 gap-x-6 gap-y-7 sm:grid-cols-2 lg:grid-cols-4 lg:divide-x lg:divide-line/70 lg:gap-x-0">
          {TRUST_ITEMS.map((item, i) => {
            const Icon = item.icon;
            return (
              <div key={item.title} className={cn('relative', i > 0 && 'lg:pl-7')}>
                <div className="flex items-center gap-3">
                  <span className="grid h-11 w-11 place-items-center rounded-2xl border border-line/70 bg-card text-crimson-700 shadow-[0_10px_22px_-18px_rgba(62,39,23,.55)]">
                    <Icon size={19} strokeWidth={1.8} aria-hidden />
                  </span>
                  <span className="font-serif text-[12px] font-semibold italic tracking-[0.14em] text-muted/55">0{i + 1}</span>
                </div>
                <h3 className="mt-3.5 font-serif text-[17px] font-bold text-ink">{item.title}</h3>
                <p className="mt-1.5 max-w-[250px] text-[12px] leading-[1.8] text-muted">{item.text}</p>
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}

export function PublishCta() {
  return (
    <section className="relative mt-14 overflow-hidden rounded-[28px] bg-[#8f1928] text-cream sm:mt-20 sm:rounded-[34px]">
      <div aria-hidden className="pointer-events-none absolute inset-0">
        <div className="absolute inset-0 bg-[linear-gradient(118deg,#6d1320_0%,#8f1928_42%,#a32335_72%,#7c1522_100%)]" />
        <div className="absolute inset-0 bg-[radial-gradient(640px_320px_at_86%_18%,rgba(245,210,154,.22),transparent_68%)]" />
        <div
          className="absolute inset-0 opacity-40"
          style={{
            backgroundImage: 'radial-gradient(rgba(255,240,220,.28) 0.7px, transparent 0.7px)',
            backgroundSize: '16px 16px',
          }}
        />
        <div className="absolute -bottom-16 -left-8 select-none font-serif text-[200px] font-bold leading-none text-cream/[0.045]">拾</div>
      </div>

      <div className="relative grid grid-cols-1 items-center gap-8 px-6 py-10 sm:px-10 sm:py-12 lg:grid-cols-[1.15fr_0.85fr] lg:px-14 lg:py-14">
        <div>
          <div className="eyebrow" style={{ color: 'rgba(251, 248, 242, 0.55)' }}>
            07 / PASS IT ON · 让闲置继续发光
          </div>
          <h2 className="mt-3 font-serif text-[30px] font-bold leading-[1.28] tracking-tight sm:text-[38px] lg:text-[42px]">
            你闲置的，
            <br className="sm:hidden" />
            正是别人在找的。
          </h2>
          <p className="mt-4 max-w-xl text-[13px] leading-[1.95] text-cream/70 sm:text-[13.5px]">
            收拾书架时多出来的那本教材、只用过几次的台灯，都值得在校园里再被需要一次。发布不需要费用，审核通过后就会出现在「逛闲置」里。
          </p>
          <div className="mt-7 flex flex-wrap items-center gap-3">
            <Link to="/publish" className="btn bg-[#fbf6ec] text-crimson-800 shadow-[0_18px_30px_-18px_rgba(30,8,12,.9)] hover:bg-white">
              <Plus size={16} /> 发布我的闲置
            </Link>
            <Link
              to="/wanted"
              className="btn border border-cream/25 bg-transparent text-cream hover:bg-cream/10"
              style={{ borderColor: 'rgba(251, 248, 242, 0.25)' }}
            >
              去求购墙看看 <ArrowRight size={15} />
            </Link>
          </div>
          <div className="mt-5 flex flex-wrap gap-x-5 gap-y-1.5 text-[11px] text-cream/50">
            <span className="inline-flex items-center gap-1">
              <Check size={12} aria-hidden /> 免费发布
            </span>
            <span className="inline-flex items-center gap-1">
              <Check size={12} aria-hidden /> 管理员审核后上架
            </span>
            <span className="inline-flex items-center gap-1">
              <Check size={12} aria-hidden /> 成交仅收 2% 服务费
            </span>
          </div>
        </div>

        {/* sample receipt, purely decorative */}
        <div aria-hidden className="relative hidden h-[286px] select-none lg:block">
          <div className="absolute right-0 top-0 w-[292px] rotate-[5deg] rounded-[24px] border border-cream/15 bg-cream/[0.07] p-5">
            <div className="h-2 w-20 rounded bg-cream/15" />
            <div className="mt-3 h-2 w-32 rounded bg-cream/10" />
            <div className="mt-5 h-16 rounded-xl bg-cream/[0.07]" />
          </div>
          <div className="absolute left-1 top-7 w-[300px] -rotate-[3deg] rounded-[24px] border border-line/70 bg-[#fbf8f2] p-5 text-ink shadow-[0_32px_60px_-30px_rgba(30,8,12,.85)]">
            <div className="flex items-center justify-between gap-2 border-b border-line pb-3">
              <span className="eyebrow no-rule text-[9px] text-muted">SHIJI · 发布回执（示例）</span>
              <span className="font-serif text-[11px] text-muted">No. 0126</span>
            </div>
            <div className="mt-4 flex items-start justify-between gap-4">
              <div>
                <p className="text-[10px] text-muted">发布物品</p>
                <p className="mt-1 font-serif text-[19px] font-bold leading-snug">九成新暖光台灯</p>
                <p className="mt-1 text-[11px] text-muted">宿舍日用 · 中关村校区</p>
              </div>
              <span className="grid h-12 w-12 shrink-0 rotate-[8deg] place-items-center rounded-xl border-2 border-crimson-600/60 text-center font-serif text-[11px] font-bold leading-tight text-crimson-700">
                已上架
              </span>
            </div>
            <div className="mt-4 flex items-center justify-between rounded-xl bg-cream px-3 py-2.5">
              <span className="text-[11px] text-muted">积分定价</span>
              <Points value={68} size="sm" />
            </div>
            <div className="mt-3 space-y-1.5 text-[10.5px] text-muted">
              <p className="flex items-center gap-1.5">
                <Check size={11} className="text-sage" /> 管理员审核通过
              </p>
              <p className="flex items-center gap-1.5">
                <Check size={11} className="text-sage" /> 已展示在「逛闲置」与首页最新
              </p>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

/* -------------------------------------------------------------------------- */
/* Skeleton                                                                   */
/* -------------------------------------------------------------------------- */

export function HomeSkeleton() {
  return (
    <div className="pb-8 pt-5" aria-busy="true" aria-label="首页加载中">
      <div className="shell">
        <Skeleton className="h-10 w-full rounded-[18px]" />
        <div className="mt-4 grid grid-cols-1 overflow-hidden rounded-[32px] border border-line/70 bg-card/60 lg:grid-cols-[1.05fr_.95fr]">
          <div className="space-y-4 px-6 py-10 sm:px-10 lg:px-14">
            <Skeleton className="h-3 w-52" />
            <div className="pt-3">
              <Skeleton className="h-12 w-[92%] sm:h-14" />
              <Skeleton className="mt-3 h-12 w-[68%] sm:h-14" />
            </div>
            <Skeleton className="mt-2 h-4 w-[86%]" />
            <Skeleton className="h-4 w-[58%]" />
            <Skeleton className="mt-4 h-[52px] w-full max-w-[520px] rounded-full" />
            <div className="flex gap-3 pt-2">
              <Skeleton className="h-6 w-16 rounded-full" />
              <Skeleton className="h-6 w-16 rounded-full" />
              <Skeleton className="h-6 w-16 rounded-full" />
            </div>
            <div className="mt-6 grid grid-cols-4 gap-4 border-t border-line/70 pt-6">
              {Array.from({ length: 4 }).map((_, i) => (
                <Skeleton key={i} className="h-12" />
              ))}
            </div>
          </div>
          <div className="relative min-h-[360px] lg:min-h-[520px]">
            <Skeleton className="absolute right-6 top-8 h-[74%] w-[68%] rounded-[28px]" />
            <Skeleton className="absolute bottom-8 left-6 h-[36%] w-[36%] rounded-[22px]" />
            <Skeleton className="absolute right-6 top-6 h-20 w-20 rounded-full" />
          </div>
        </div>

        <div className="mt-14">
          <Skeleton className="h-4 w-40" />
          <Skeleton className="mt-3 h-8 w-64" />
          <div className="mt-7 grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-8">
            {Array.from({ length: 8 }).map((_, i) => (
              <Skeleton key={i} className="h-[128px] rounded-[22px]" />
            ))}
          </div>
        </div>

        <div className="mt-16">
          <Skeleton className="h-4 w-44" />
          <Skeleton className="mt-3 h-8 w-72" />
          <div className="mt-7 grid grid-cols-2 gap-x-5 gap-y-9 lg:grid-cols-4">
            {Array.from({ length: 4 }).map((_, i) => (
              <ListingCardSkeleton key={i} />
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Error                                                                      */
/* -------------------------------------------------------------------------- */

export function HomeError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="shell flex min-h-[60vh] flex-col items-center justify-center py-16 text-center">
      <div className="grid h-16 w-16 place-items-center rounded-[22px] border border-line bg-card text-crimson-700 shadow-[0_18px_40px_-28px_rgba(58,36,20,.55)]">
        <Sparkles size={26} aria-hidden />
      </div>
      <p className="mt-6 font-serif text-[11px] font-semibold tracking-[0.22em] text-muted">OOPS · 首页暂时走神了</p>
      <h1 className="mt-2 font-serif text-[26px] font-bold tracking-tight text-ink sm:text-[30px]">集市还没来得及摆好</h1>
      <p className="mt-3 max-w-md text-[13px] leading-relaxed text-muted">{message || '网络好像开了个小差，请稍后再试。'}</p>
      <button type="button" onClick={onRetry} className="btn btn-primary mt-6">
        <Sparkles size={15} /> 再试一次
      </button>
      <Link to="/browse" className="link-underline mt-4 text-[12.5px] text-ink-soft">
        或者，直接去逛闲置
      </Link>
    </div>
  );
}
