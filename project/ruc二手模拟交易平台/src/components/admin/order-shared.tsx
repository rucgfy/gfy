import type { OrderEvent, OrderSummary, PublicUser } from '@shared/types';
import { cn } from '@/lib/cn';
import { formatDate, formatPoints } from '@/lib/format';
import { AdminAvatar, SafeImage } from './AdminKit';

type EventTone = 'crimson' | 'gold' | 'sage' | 'sky' | 'neutral';

const EVENT_META: Record<string, { label: string; tone: EventTone }> = {
  created: { label: '发起订单', tone: 'gold' },
  paid: { label: '买家已支付', tone: 'crimson' },
  handed_over: { label: '卖家确认交接', tone: 'sky' },
  completed: { label: '订单完成', tone: 'sage' },
  auto_completed: { label: '超时自动确认', tone: 'sage' },
  cancelled: { label: '订单取消', tone: 'neutral' },
  expired: { label: '超时取消', tone: 'neutral' },
  disputed: { label: '申请售后', tone: 'crimson' },
  dispute_refunded: { label: '纠纷裁决 · 退款', tone: 'sky' },
  dispute_released: { label: '纠纷裁决 · 放款', tone: 'sage' },
};

const EVENT_DOTS: Record<EventTone, string> = {
  crimson: 'bg-crimson-600',
  gold: 'bg-gold',
  sage: 'bg-sage',
  sky: 'bg-sky',
  neutral: 'bg-muted',
};

export function eventLabel(type: string): string {
  return EVENT_META[type]?.label ?? '状态更新';
}

/* -------------------------------------------------------------------------- */
/* Product line                                                               */
/* -------------------------------------------------------------------------- */

export function OrderProductCard({ order }: { order: OrderSummary }) {
  return (
    <div className="flex items-center gap-3 rounded-2xl border border-line/70 bg-cream/45 p-3">
      <SafeImage
        src={order.listing.images?.[0]}
        alt={order.listing.title}
        className="h-14 w-14 rounded-[14px]"
      />
      <div className="min-w-0 flex-1">
        <p className="line-clamp-2 text-[13px] font-medium leading-snug text-ink">
          {order.listing.title}
        </p>
        <p className="mt-1 truncate text-[11px] text-muted">
          {order.listing.category?.name || '未分类'} · {order.listing.campus || '校区未填'}
        </p>
      </div>
      <div className="hidden shrink-0 text-right sm:block">
        <div className="text-[10px] text-muted">成交积分</div>
        <div className="mt-0.5 font-serif text-[17px] font-bold tabular-nums text-crimson-700">
          {formatPoints(order.amountPoints)}
        </div>
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Parties                                                                    */
/* -------------------------------------------------------------------------- */

function PartyBlock({ role, user }: { role: string; user: PublicUser }) {
  return (
    <div className="min-w-0 rounded-2xl border border-line/70 bg-cream/40 p-3">
      <div className="mb-2 text-[9.5px] font-semibold uppercase tracking-[0.16em] text-muted">
        {role}
      </div>
      <div className="flex items-center gap-2.5">
        <AdminAvatar user={user} size="sm" />
        <div className="min-w-0">
          <div className="truncate text-[12.5px] font-medium text-ink">{user.nickname}</div>
          <div className="mt-0.5 truncate text-[10.5px] text-muted">
            {[user.school, user.degree].filter(Boolean).join(' · ') || '未填写院系'}
          </div>
        </div>
      </div>
    </div>
  );
}

export function OrderParties({ order }: { order: OrderSummary }) {
  return (
    <div className="grid grid-cols-2 gap-2.5">
      <PartyBlock role="买家 BUYER" user={order.buyer} />
      <PartyBlock role="卖家 SELLER" user={order.seller} />
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Events timeline                                                            */
/* -------------------------------------------------------------------------- */

export function OrderTimeline({ events }: { events: OrderEvent[] }) {
  if (!events || events.length === 0) {
    return (
      <div className="rounded-2xl border border-dashed border-line bg-cream/40 px-4 py-5 text-center text-[12px] text-muted">
        暂无订单事件记录
      </div>
    );
  }
  const ordered = [...events].sort((a, b) => {
    const diff = new Date(a.createdAt).getTime() - new Date(b.createdAt).getTime();
    return diff !== 0 ? diff : a.id - b.id;
  });

  return (
    <ol className="ml-1.5 border-l border-line/90 pl-5">
      {ordered.map((event, index) => {
        const meta = EVENT_META[event.type] ?? { label: '状态更新', tone: 'neutral' as EventTone };
        const latest = index === ordered.length - 1;
        return (
          <li key={event.id} className="relative pb-4 last:pb-0">
            <span
              className={cn(
                'absolute -left-[27px] top-[3px] h-3.5 w-3.5 rounded-full border-2 border-card',
                EVENT_DOTS[meta.tone],
                latest && 'ring-4 ring-crimson-600/10',
              )}
              aria-hidden
            />
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
              <span className="flex items-center gap-1.5 text-[12.5px] font-semibold text-ink">
                {meta.label}
                {latest ? (
                  <span className="rounded-full bg-crimson-50 px-1.5 py-0.5 text-[9px] font-semibold tracking-wide text-crimson-700">
                    最新
                  </span>
                ) : null}
              </span>
              <span className="text-[10.5px] tabular-nums text-muted">
                {formatDate(event.createdAt, 'M月D日 HH:mm')}
              </span>
            </div>
            {event.note ? (
              <p className="mt-1 text-[12px] leading-relaxed text-ink-soft">{event.note}</p>
            ) : null}
            <p className="mt-1 text-[10.5px] text-muted">
              操作人：{event.actorName || (event.actorId == null ? '系统' : `用户 #${event.actorId}`)}
            </p>
          </li>
        );
      })}
    </ol>
  );
}
