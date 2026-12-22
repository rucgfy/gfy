import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Heart, MapPin } from 'lucide-react';
import { toast } from 'sonner';
import type { Listing } from '@shared/types';
import { LISTING_STATUS_LABELS } from '@shared/constants';
import { api, errorMessage } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { cn } from '@/lib/cn';
import { formatCompact, timeAgo } from '@/lib/format';
import { Avatar, ListingStatusBadge, Points, VerifiedMark } from './ui';

export interface ListingCardProps {
  listing: Listing;
  className?: string;
  priority?: boolean;
  onFavoriteChange?: (next: { isFavorite: boolean; favoriteCount: number }) => void;
  showFavorite?: boolean;
}

export function ListingCard({ listing, className, priority = false, onFavoriteChange, showFavorite = true }: ListingCardProps) {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [isFavorite, setIsFavorite] = useState(listing.isFavorite);
  const [favoriteCount, setFavoriteCount] = useState(listing.favoriteCount);
  const [favoriting, setFavoriting] = useState(false);

  useEffect(() => {
    setIsFavorite(listing.isFavorite);
    setFavoriteCount(listing.favoriteCount);
  }, [listing.id, listing.isFavorite, listing.favoriteCount]);

  const isActive = listing.status === 'active';
  const href = `/item/${listing.id}`;

  async function toggleFavorite(e: React.MouseEvent) {
    e.preventDefault();
    e.stopPropagation();
    if (favoriting) return;
    if (!user) {
      toast('登录后就能收藏喜欢的好物');
      navigate(`/login?redirect=${encodeURIComponent(href)}`);
      return;
    }
    setFavoriting(true);
    try {
      const res = await api<{ isFavorite: boolean; favoriteCount: number }>(`/listings/${listing.id}/favorite`, { method: 'POST' });
      setIsFavorite(res.isFavorite);
      setFavoriteCount(res.favoriteCount);
      onFavoriteChange?.({ isFavorite: res.isFavorite, favoriteCount: res.favoriteCount });
      toast.success(res.isFavorite ? '已收藏，稍后去「我的收藏」看看' : '已取消收藏');
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setFavoriting(false);
    }
  }

  return (
    <article
      className={cn(
        'group relative flex min-w-0 flex-col transition-transform duration-300 ease-out hover:-translate-y-1',
        className,
      )}
    >
      <div className="relative aspect-[4/3] overflow-hidden rounded-[22px] bg-[#e9e1d4] shadow-[0_18px_40px_-32px_rgba(58,36,20,.55)]">
        <Link to={href} className="block h-full w-full" aria-label={listing.title}>
          <img
            src={listing.images[0] || '/images/placeholder.svg'}
            alt={listing.title}
            loading={priority ? 'eager' : 'lazy'}
            className="h-full w-full object-cover transition-transform duration-700 ease-out group-hover:scale-[1.045]"
            onError={(e) => {
              const target = e.currentTarget;
              if (!target.src.endsWith('/images/placeholder.svg')) target.src = '/images/placeholder.svg';
            }}
          />
          <span className="pointer-events-none absolute inset-0 bg-gradient-to-t from-[#20140e]/20 via-transparent to-transparent opacity-70" />
        </Link>

        <span className="pointer-events-none absolute left-3 top-3 inline-flex items-center rounded-full border border-white/55 bg-cream/90 px-2.5 py-1 text-[11px] font-semibold leading-none text-ink shadow-sm backdrop-blur-sm">
          {listing.condition}
        </span>

        {isActive && showFavorite ? (
          <button
            type="button"
            onClick={toggleFavorite}
            disabled={favoriting}
            aria-label={isFavorite ? '取消收藏' : '收藏'}
            aria-pressed={isFavorite}
            className={cn(
              'absolute right-3 top-3 grid h-9 w-9 place-items-center rounded-full border border-white/60 bg-cream/90 text-ink-soft shadow-sm backdrop-blur-sm transition-all hover:scale-105 hover:bg-white hover:text-crimson-600 disabled:opacity-60',
              isFavorite && 'border-crimson-200 bg-white text-crimson-600',
            )}
          >
            <Heart size={16} strokeWidth={2} className={cn('transition', isFavorite && 'fill-crimson-600 text-crimson-600')} />
          </button>
        ) : null}

        {!isActive ? (
          <span className="pointer-events-none absolute bottom-3 left-3 inline-flex items-center gap-1.5 rounded-full bg-ink/85 px-2.5 py-1 text-[11px] font-semibold text-cream backdrop-blur-sm">
            <span className="h-1.5 w-1.5 rounded-full bg-cream/70" />
            {LISTING_STATUS_LABELS[listing.status]}
          </span>
        ) : null}

        {isActive && listing.negotiable ? (
          <span className="pointer-events-none absolute bottom-3 right-3 rounded-full border border-white/25 bg-[#241a14]/55 px-2 py-1 text-[10px] font-medium text-cream backdrop-blur-sm">
            可小刀
          </span>
        ) : null}
      </div>

      <div className="flex flex-1 flex-col px-0.5 pt-3.5">
        <div className="flex items-center gap-1.5 text-[11px] leading-none text-muted">
          <span className="font-semibold tracking-wide text-crimson-700/85">{listing.category.name}</span>
          <span className="h-2.5 w-px bg-line-strong" />
          <span className="inline-flex min-w-0 items-center gap-0.5">
            <MapPin size={11} className="shrink-0" />
            <span className="truncate">{listing.campus}</span>
          </span>
        </div>

        <Link to={href} className="mt-1.5 block">
          <h3 className="clamp-2 font-serif text-[16.5px] font-bold leading-[1.5] tracking-[0.005em] text-ink transition-colors group-hover:text-crimson-700 sm:text-[17.5px]">
            {listing.title}
          </h3>
        </Link>

        <div className="mt-2.5 flex items-center justify-between gap-2">
          <Points value={listing.pricePoints} originalPrice={listing.originalPrice} size="md" />
          <span className="shrink-0 text-[11px] text-muted">{timeAgo(listing.publishedAt || listing.createdAt)}</span>
        </div>

        <div className="mt-3 flex items-center justify-between gap-2 border-t border-line/70 pt-2.5">
          <div className="flex min-w-0 items-center gap-1.5">
            <Avatar user={listing.seller} size={22} />
            <span className="truncate text-[11px] font-medium text-ink-soft">{listing.seller.nickname}</span>
            {listing.seller.verified ? <VerifiedMark className="shrink-0 scale-90" /> : null}
          </div>
          <span className="inline-flex shrink-0 items-center gap-1 text-[11px] text-muted">
            <Heart size={11} />
            {formatCompact(favoriteCount)}
          </span>
        </div>
      </div>
    </article>
  );
}

export function ListingCardSkeleton({ className }: { className?: string }) {
  return (
    <div className={cn('flex flex-col', className)} aria-hidden>
      <div className="skeleton aspect-[4/3] rounded-[22px]" />
      <div className="mt-4 flex gap-2">
        <div className="skeleton h-3 w-14" />
        <div className="skeleton h-3 w-20" />
      </div>
      <div className="skeleton mt-3 h-5 w-4/5" />
      <div className="skeleton mt-2 h-5 w-3/5" />
      <div className="skeleton mt-4 h-6 w-28" />
    </div>
  );
}
