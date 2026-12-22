import { CircleDot } from 'lucide-react';
import type { OrderEvent } from '@shared/types';
import { cn } from '@/lib/cn';
import { formatDate } from '@/lib/format';
import { getEventMeta, sortEvents } from './order-meta';

/**
 * Order event timeline — ascending, newest event highlighted as 当前进度.
 */
export function OrderTimeline({ events }: { events: OrderEvent[] }) {
  const sorted = sortEvents(events);

  if (sorted.length === 0) {
    return (
      <div className="flex items-center gap-2.5 rounded-2xl border border-dashed border-line bg-cream/40 px-4 py-5 text-[13px] text-muted">
        <CircleDot size={16} aria-hidden />
        暂时还没有订单动态，稍后刷新看看。
      </div>
    );
  }

  return (
    <ol className="relative" aria-label="订单时间线">
      {sorted.map((event, index) => {
        const meta = getEventMeta(event.type);
        const Icon = meta.icon;
        const latest = index === sorted.length - 1;
        return (
          <li key={event.id} className="relative flex gap-3 pb-5 last:pb-0 sm:gap-3.5">
            {!latest ? (
              <span className="absolute bottom-0 left-[19px] top-10 w-px bg-line sm:left-[21px]" aria-hidden />
            ) : null}
            <span
              className={cn(
                'relative z-10 grid h-10 w-10 shrink-0 place-items-center rounded-[14px] border border-transparent sm:h-11 sm:w-11',
                meta.className,
                latest && 'ring-2 ring-crimson-200/80 ring-offset-2 ring-offset-card',
              )}
              aria-hidden
            >
              <Icon size={18} strokeWidth={1.9} />
            </span>
            <div
              className={cn(
                'min-w-0 flex-1 rounded-2xl border px-4 py-3 transition-colors',
                latest
                  ? 'border-crimson-100 bg-[#fffaf4] shadow-[0_14px_30px_-26px_rgba(100,40,30,.55)]'
                  : 'border-transparent bg-transparent pb-0 pl-0 pr-0 pt-1 sm:pl-0',
              )}
            >
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <span className="text-[13px] font-semibold text-ink">{meta.label}</span>
                {latest ? (
                  <span className="rounded-full bg-crimson-600 px-2 py-0.5 text-[10px] font-semibold leading-none text-cream">
                    当前进度
                  </span>
                ) : null}
                <time
                  dateTime={event.createdAt}
                  className="ml-auto shrink-0 text-[11px] tabular-nums text-muted"
                  title={formatDate(event.createdAt, 'YYYY年M月D日 HH:mm:ss')}
                >
                  {formatDate(event.createdAt, 'M月D日 HH:mm')}
                </time>
              </div>
              <p className="mt-1.5 whitespace-pre-wrap break-words text-[13px] leading-relaxed text-ink-soft">
                {event.note}
              </p>
              <p className="mt-1.5 text-[11px] text-muted">
                {event.actorName ? `操作人 · ${event.actorName}` : '系统自动处理'}
              </p>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
