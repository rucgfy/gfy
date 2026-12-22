import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import type { LucideIcon } from 'lucide-react';
import {
  BadgeCheck,
  Bell,
  BellOff,
  CheckCheck,
  ChevronRight,
  Coins,
  Flag,
  Handshake,
  LoaderCircle,
  Megaphone,
  MessageCircle,
  Package,
  ShieldAlert,
  Star,
} from 'lucide-react';
import { toast } from 'sonner';
import type { Notification, NotificationListResponse } from '@shared/types';
import { Button, EmptyState, Skeleton, Tabs } from '@/components/ui';
import { api, errorMessage } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { cn } from '@/lib/cn';
import { formatDate, timeAgo } from '@/lib/format';
import { RefreshButton, TradeErrorState } from '@/components/trade/shared';

/* -------------------------------------------------------------------------- */
/* Notification type presentation                                             */
/* -------------------------------------------------------------------------- */

interface TypeMeta {
  icon: LucideIcon;
  label: string;
  tile: string;
  dot: string;
}

const TYPE_FALLBACK: TypeMeta = {
  icon: Bell,
  label: '通知',
  tile: 'bg-[#f0ebe2] text-ink-soft',
  dot: 'bg-ink-soft',
};

const TYPE_META: Record<string, TypeMeta> = {
  order: { icon: Package, label: '订单', tile: 'bg-gold-soft/70 text-[#86632c]', dot: 'bg-gold' },
  offer: { icon: Handshake, label: '报价', tile: 'bg-gold-soft/70 text-[#86632c]', dot: 'bg-gold' },
  listing: { icon: BadgeCheck, label: '审核', tile: 'bg-sage-soft text-sage', dot: 'bg-sage' },
  message: { icon: MessageCircle, label: '私信', tile: 'bg-sky-soft text-sky', dot: 'bg-sky' },
  review: { icon: Star, label: '评价', tile: 'bg-gold-soft/70 text-[#86632c]', dot: 'bg-gold' },
  dispute: { icon: ShieldAlert, label: '纠纷', tile: 'bg-crimson-50 text-crimson-700', dot: 'bg-crimson-600' },
  report: { icon: Flag, label: '举报', tile: 'bg-amber-soft text-amber', dot: 'bg-amber' },
  points: { icon: Coins, label: '积分', tile: 'bg-gold-soft/70 text-[#86632c]', dot: 'bg-gold' },
  system: { icon: Megaphone, label: '系统', tile: 'bg-[#f0ebe2] text-ink-soft', dot: 'bg-ink-soft' },
};

function safeLink(link: string | null): string | null {
  if (!link) return null;
  if (!link.startsWith('/') || link.startsWith('//')) return null;
  // A few legacy notification rows point at `/users/:id`; the profile route is `/user/:id`.
  if (link.startsWith('/users/') && !link.startsWith('/users/me')) {
    return `/user/${link.slice('/users/'.length)}`;
  }
  return link;
}

/* -------------------------------------------------------------------------- */
/* Notification card                                                          */
/* -------------------------------------------------------------------------- */

function NotificationCard({
  item,
  index,
  pending,
  onOpen,
}: {
  item: Notification;
  index: number;
  pending: boolean;
  onOpen: () => void;
}) {
  const meta = TYPE_META[item.type] ?? TYPE_FALLBACK;
  const Icon = meta.icon;
  const unread = !item.readAt;
  const link = safeLink(item.link);

  return (
    <li className="animate-rise" style={{ animationDelay: `${Math.min(index, 6) * 45}ms` }}>
      <button
        type="button"
        onClick={onOpen}
        disabled={pending}
        aria-label={`${unread ? '未读通知：' : ''}${item.title}${link ? '，点击查看' : unread ? '，点击标为已读' : ''}`}
        className={cn(
          'group relative flex w-full items-start gap-3.5 rounded-[22px] border p-4 text-left transition-all duration-300 disabled:cursor-default sm:gap-4 sm:p-5',
          unread
            ? 'border-crimson-200/70 bg-[#fffaf4] shadow-[0_20px_44px_-34px_rgba(100,40,30,.5)] hover:-translate-y-0.5 hover:border-crimson-300'
            : 'border-line/70 bg-card/60 hover:border-line-strong hover:bg-card',
        )}
      >
        <span
          className={cn('relative grid h-11 w-11 shrink-0 place-items-center rounded-[15px]', meta.tile)}
          aria-hidden
        >
          <Icon size={19} strokeWidth={1.9} />
          {unread ? (
            <span className="absolute -right-0.5 -top-0.5 h-2.5 w-2.5 rounded-full border-2 border-[#fffaf4] bg-crimson-600" />
          ) : null}
        </span>

        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-line/70 bg-card/70 px-2 py-0.5 text-[10px] leading-none text-muted">
              <span className={cn('h-1 w-1 rounded-full', meta.dot)} aria-hidden />
              {meta.label}
            </span>
            {unread ? (
              <span className="rounded-full bg-crimson-600 px-2 py-0.5 text-[9.5px] font-semibold leading-none text-cream">
                未读
              </span>
            ) : null}
            <time
              dateTime={item.createdAt}
              title={formatDate(item.createdAt, 'YYYY年M月D日 HH:mm:ss')}
              className="ml-auto shrink-0 text-[10.5px] tabular-nums text-muted"
            >
              {timeAgo(item.createdAt)}
            </time>
          </div>

          <h2
            className={cn(
              'mt-1.5 text-balance font-serif text-[16px] leading-snug sm:text-[17px]',
              unread ? 'font-bold text-ink' : 'font-semibold text-ink-soft',
            )}
          >
            {item.title}
          </h2>
          {item.content ? (
            <p
              className={cn(
                'mt-1 whitespace-pre-wrap break-words text-[12.5px] leading-relaxed',
                unread ? 'text-ink-soft' : 'text-muted',
              )}
            >
              {item.content}
            </p>
          ) : null}

          <div className="mt-2.5 flex items-center justify-between gap-2 text-[10.5px] text-muted">
            <span className="tabular-nums">{formatDate(item.createdAt, 'YYYY年M月D日 HH:mm')}</span>
            <span className="inline-flex items-center gap-1 font-medium text-crimson-700/80 transition group-hover:text-crimson-700">
              {pending ? (
                <>
                  <LoaderCircle size={12} className="animate-spin" aria-hidden />
                  正在处理…
                </>
              ) : (
                <>
                  {link ? '查看详情' : unread ? '标为已读' : '已读'}
                  <ChevronRight size={12.5} aria-hidden />
                </>
              )}
            </span>
          </div>
        </div>
      </button>
    </li>
  );
}

function NotificationSkeleton() {
  return (
    <div className="space-y-3" aria-busy="true" aria-label="正在加载通知">
      {[0, 1, 2, 3].map((item) => (
        <div key={item} className="flex gap-4 rounded-[22px] border border-line/70 bg-card/60 p-4 sm:p-5">
          <Skeleton className="h-11 w-11 shrink-0 rounded-[15px]" />
          <div className="min-w-0 flex-1 space-y-2.5">
            <Skeleton className="h-3 w-24" />
            <Skeleton className="h-5 w-2/3" />
            <Skeleton className="h-3.5 w-full" />
            <Skeleton className="h-3.5 w-4/5" />
          </div>
        </div>
      ))}
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Page                                                                       */
/* -------------------------------------------------------------------------- */

export default function NotificationsPage() {
  const navigate = useNavigate();
  const { refreshBadges } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const tab: 'all' | 'unread' = searchParams.get('tab') === 'unread' ? 'unread' : 'all';

  const [items, setItems] = useState<Notification[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [pendingId, setPendingId] = useState<number | null>(null);
  const [markingAll, setMarkingAll] = useState(false);
  const seqRef = useRef(0);

  const load = useCallback(async (silent = false) => {
    const seq = ++seqRef.current;
    if (!silent) {
      setLoading(true);
      setError(null);
    }
    try {
      const data = await api<NotificationListResponse>('/notifications');
      if (seq !== seqRef.current) return;
      setItems(data.items);
      setUnreadCount(data.unreadCount);
      setError(null);
    } catch (err) {
      if (seq !== seqRef.current) return;
      if (silent) toast.error(errorMessage(err));
      else setError(errorMessage(err));
    } finally {
      if (seq === seqRef.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function handleRefresh() {
    if (refreshing) return;
    setRefreshing(true);
    await load(true);
    setRefreshing(false);
  }

  function handleTabChange(next: string) {
    setSearchParams(
      (prev) => {
        const params = new URLSearchParams(prev);
        if (next === 'unread') params.set('tab', 'unread');
        else params.delete('tab');
        return params;
      },
      { replace: true },
    );
  }

  async function handleOpen(item: Notification) {
    if (pendingId !== null) return;
    const link = safeLink(item.link);
    if (!item.readAt) {
      setPendingId(item.id);
      try {
        const res = await api<{ ok: boolean; unreadCount: number }>(`/notifications/${item.id}/read`, {
          method: 'POST',
        });
        setItems((prev) =>
          prev.map((entry) =>
            entry.id === item.id ? { ...entry, readAt: new Date().toISOString() } : entry,
          ),
        );
        setUnreadCount(typeof res.unreadCount === 'number' ? res.unreadCount : Math.max(0, unreadCount - 1));
        void refreshBadges();
      } catch (err) {
        toast.error(errorMessage(err));
        setPendingId(null);
        return;
      }
      setPendingId(null);
    }
    if (link) navigate(link);
  }

  async function handleReadAll() {
    if (markingAll || unreadCount === 0) return;
    setMarkingAll(true);
    try {
      await api<{ ok: boolean; unreadCount: number }>('/notifications/read-all', { method: 'POST' });
      const now = new Date().toISOString();
      setItems((prev) => prev.map((entry) => (entry.readAt ? entry : { ...entry, readAt: now })));
      setUnreadCount(0);
      await refreshBadges();
      toast.success('已全部标为已读');
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setMarkingAll(false);
    }
  }

  const filtered = useMemo(
    () => (tab === 'unread' ? items.filter((item) => !item.readAt) : items),
    [items, tab],
  );

  const tabs = useMemo(
    () => [
      { value: 'all', label: '全部', count: items.length },
      { value: 'unread', label: '未读', count: unreadCount, icon: <Bell size={14} /> },
    ],
    [items.length, unreadCount],
  );

  const emptyUnread = tab === 'unread' && items.length > 0;

  return (
    <div className="pb-12 pt-8 sm:pt-12">
      <div className="shell-narrow">
        <div className="mx-auto w-full max-w-[840px]">
          {/* Header */}
          <header className="flex flex-col gap-5 lg:flex-row lg:items-end lg:justify-between">
            <div className="min-w-0">
              <p className="eyebrow mb-2.5">NOTIFICATIONS · 通知</p>
              <h1 className="font-serif text-[30px] font-bold leading-tight tracking-tight text-ink sm:text-[38px]">
                通知中心
              </h1>
              <p className="mt-2.5 max-w-xl text-[13px] leading-relaxed text-muted sm:text-sm">
                订单进度、报价回音、私信与平台处理结果，都会在这里留下一封短信。未读的，别错过。
              </p>
            </div>
            <div className="flex shrink-0 flex-nowrap items-center gap-2">
              <span
                className={cn(
                  'inline-flex h-10 items-center gap-1.5 rounded-full border px-3.5 text-[11.5px] font-medium',
                  unreadCount > 0
                    ? 'border-crimson-100 bg-crimson-50 text-crimson-700'
                    : 'border-line bg-card/70 text-muted',
                )}
              >
                <Bell size={13.5} aria-hidden />
                未读 {unreadCount} 条
              </span>
              <Button
                variant="secondary"
                onClick={() => void handleReadAll()}
                loading={markingAll}
                disabled={unreadCount === 0 || loading}
                icon={<CheckCheck size={15} />}
                className="min-h-[40px]"
              >
                全部标为已读
              </Button>
              <RefreshButton
                onClick={() => void handleRefresh()}
                loading={refreshing || loading}
                label="刷新通知"
              />
            </div>
          </header>

          {/* Tabs */}
          <div className="mt-6 flex flex-wrap items-center justify-between gap-3">
            <Tabs items={tabs} value={tab} onChange={handleTabChange} />
            <span className="hidden text-[11px] text-muted sm:inline">
              {tab === 'unread' ? `还有 ${unreadCount} 条未读` : `共 ${items.length} 条通知`}
            </span>
          </div>

          {/* Body */}
          <div className="mt-4">
            {loading ? (
              <NotificationSkeleton />
            ) : error ? (
              <TradeErrorState
                title="通知暂时没有加载出来"
                description={error}
                onRetry={() => void load()}
              />
            ) : filtered.length === 0 ? (
              <EmptyState
                icon={emptyUnread ? <BellOff size={22} /> : <Bell size={22} />}
                title={emptyUnread ? '没有未读通知' : '通知箱还是空的'}
                description={
                  emptyUnread
                    ? '所有通知都看过了。新的订单进度、报价回音和平台消息，会第一时间出现在这里。'
                    : '订单进度、报价回复、私信和纠纷处理结果，都会在这里第一时间告诉你。去逛逛好物，或者发布一件闲置，让故事开始吧。'
                }
                action={
                  emptyUnread ? (
                    <Button variant="secondary" onClick={() => handleTabChange('all')}>
                      查看全部通知
                    </Button>
                  ) : (
                    <Link to="/browse" className="btn btn-primary min-h-[44px]">
                      去逛闲置
                    </Link>
                  )
                }
              />
            ) : (
              <ul className="space-y-3">
                {filtered.map((item, index) => (
                  <NotificationCard
                    key={item.id}
                    item={item}
                    index={index}
                    pending={pendingId === item.id}
                    onOpen={() => void handleOpen(item)}
                  />
                ))}
              </ul>
            )}
          </div>

          {!loading && !error && filtered.length > 0 ? (
            <p className="mt-5 text-center text-[11px] leading-relaxed text-muted">
              点击通知即可标为已读并查看详情 · 最多展示最近 100 条通知
            </p>
          ) : null}
        </div>
      </div>
    </div>
  );
}
