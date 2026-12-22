import { Quote } from 'lucide-react';
import type { PublicUser, Review } from '@shared/types';
import { Avatar, Badge, RatingStars } from '@/components/ui';
import { formatDate } from '@/lib/format';

type ReviewTone = 'neutral' | 'red' | 'green' | 'gold' | 'blue' | 'dark' | 'outline';

/**
 * A review left on an order. `label` distinguishes 我的评价 from 对方给我的评价.
 */
export function ReviewCard({
  review,
  label,
  tone = 'gold',
  author,
}: {
  review: Review;
  label: string;
  tone?: ReviewTone;
  author?: PublicUser | null;
}) {
  const reviewer = review.reviewer ?? author ?? null;

  return (
    <article className="relative flex h-full flex-col overflow-hidden rounded-[20px] border border-line/80 bg-cream/45 p-4 sm:p-5">
      <Quote
        size={52}
        strokeWidth={1}
        className="pointer-events-none absolute -right-1 -top-2 text-ink/[0.045]"
        aria-hidden
      />
      <div className="relative flex items-start justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2.5">
          <Avatar user={reviewer} size="sm" />
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="truncate text-[13px] font-semibold text-ink">
                {reviewer?.nickname ?? '拾集同学'}
              </span>
              <Badge tone={tone} className="shrink-0 px-2 py-0.5 text-[10px]">
                {label}
              </Badge>
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-2">
              <RatingStars rating={review.rating} size={13} />
              <span className="text-[11px] text-muted">{formatDate(review.createdAt, 'M月D日')}</span>
            </div>
          </div>
        </div>
      </div>

      {review.content ? (
        <p className="relative mt-3.5 whitespace-pre-wrap break-words text-[13.5px] leading-[1.85] text-ink-soft">
          {review.content}
        </p>
      ) : (
        <p className="relative mt-3.5 text-[13px] italic text-muted">对方没有留下文字评价，只点亮了 {review.rating} 颗星。</p>
      )}

      {review.tags.length > 0 ? (
        <div className="relative mt-3.5 flex flex-wrap gap-1.5">
          {review.tags.map((tag) => (
            <span
              key={tag}
              className="rounded-full border border-line bg-card px-2.5 py-1 text-[11px] leading-none text-ink-soft"
            >
              #{tag}
            </span>
          ))}
        </div>
      ) : null}
    </article>
  );
}
