import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { PackageOpen, ShoppingBag, Store } from 'lucide-react';
import type { OrderListResponse, OrderSummary } from '@shared/types';
import type { OrderStatus } from '@shared/constants';
import { ORDER_STATUSES, ORDER_STATUS_LABELS } from '@shared/constants';
import { Button, EmptyState, Tabs } from '@/components/ui';
import { api, errorMessage } from '@/lib/api';
import { OrderCard, OrderCardSkeleton } from '@/components/trade/OrderCard';
import { FilterChips, RefreshButton, TradeErrorState, TradePageHeading } from '@/components/trade/shared';

type OrderRoleTab = 'buyer' | 'seller';

const STATUS_DISPLAY_ORDER: readonly OrderStatus[] = [
  'pending_payment',
  'pending_handover',
  'pending_confirm',
  'completed',
  'disputed',
  'cancelled',
  'refunded',
];

const ROLE_TABS = [
  { value: 'buyer', label: '我买到的', icon: <ShoppingBag size={15} /> },
  { value: 'seller', label: '我卖出的', icon: <Store size={15} /> },
];

function readStatus(raw: string | null): OrderStatus | 'all' {
  if (raw && (ORDER_STATUSES as readonly string[]).includes(raw)) return raw as OrderStatus;
  return 'all';
}

export default function MyOrdersPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const role: OrderRoleTab = searchParams.get('role') === 'seller' ? 'seller' : 'buyer';
  const status = readStatus(searchParams.get('status'));

  const [items, setItems] = useState<OrderSummary[]>([]);
  const [counts, setCounts] = useState<OrderListResponse['counts'] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const seqRef = useRef(0);

  const load = useCallback(
    async (silent = false) => {
      const seq = ++seqRef.current;
      if (!silent) {
        setLoading(true);
        setError(null);
      }
      try {
        const data = await api<OrderListResponse>('/orders', {
          query: { role, status: status === 'all' ? undefined : status },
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
    [role, status],
  );

  useEffect(() => {
    void load();
  }, [load]);

  const patchQuery = useCallback(
    (patch: { role?: OrderRoleTab; status?: OrderStatus | 'all' }) => {
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          if (patch.role) {
            if (patch.role === 'buyer') next.delete('role');
            else next.set('role', patch.role);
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

  function handleRoleChange(next: string) {
    const nextRole: OrderRoleTab = next === 'seller' ? 'seller' : 'buyer';
    if (nextRole === role) return;
    setCounts(null);
    setItems([]);
    setError(null);
    patchQuery({ role: nextRole, status: 'all' });
  }

  function handleStatusChange(next: string) {
    patchQuery({ status: next as OrderStatus | 'all' });
  }

  const statusChips = useMemo(
    () => [
      { value: 'all', label: '全部', count: counts?.all },
      ...STATUS_DISPLAY_ORDER.map((value) => ({
        value,
        label: ORDER_STATUS_LABELS[value],
        count: counts?.[value],
      })),
    ],
    [counts],
  );

  const inProgress = counts
    ? counts.pending_payment + counts.pending_handover + counts.pending_confirm + counts.disputed
    : null;

  const statsAside = (
    <aside className="flex items-stretch gap-2" aria-label="订单概览">
      <div className="min-w-[84px] rounded-2xl border border-line/80 bg-card/75 px-4 py-2.5 text-center">
        <p className="text-[10px] font-medium tracking-[0.12em] text-muted">进行中</p>
        <p className="mt-1 font-serif text-[21px] font-bold leading-none tabular-nums text-crimson-700">
          {inProgress === null ? '—' : inProgress}
        </p>
      </div>
      <div className="min-w-[84px] rounded-2xl border border-line/80 bg-card/75 px-4 py-2.5 text-center">
        <p className="text-[10px] font-medium tracking-[0.12em] text-muted">已完成</p>
        <p className="mt-1 font-serif text-[21px] font-bold leading-none tabular-nums text-ink">
          {counts ? counts.completed : '—'}
        </p>
      </div>
    </aside>
  );

  return (
    <div className="space-y-6 pb-6">
      <TradePageHeading
        eyebrow="MY ORDERS · 我的订单"
        title="每一笔流转，都有迹可循"
        description="从下单、支付到当面交接，跟好每一笔校园流转。待办事项会在这里等你处理，有疑问也可以从订单里联系对方。"
        aside={statsAside}
      />

      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Tabs items={ROLE_TABS} value={role} onChange={handleRoleChange} />
          <div className="flex items-center gap-2">
            <span className="hidden text-[11px] text-muted md:inline">按最新下单排序</span>
            <RefreshButton onClick={() => void load()} loading={loading} label="刷新订单" />
          </div>
        </div>
        <FilterChips
          items={statusChips}
          value={status}
          onChange={handleStatusChange}
          label="按订单状态筛选"
          className="pt-0.5"
        />
      </div>

      {loading ? (
        <div className="space-y-4" aria-busy="true" aria-label="正在加载订单">
          <OrderCardSkeleton />
          <OrderCardSkeleton />
          <OrderCardSkeleton />
        </div>
      ) : error ? (
        <TradeErrorState title="订单暂时没有加载出来" description={error} onRetry={() => void load()} />
      ) : items.length === 0 ? (
        status !== 'all' ? (
          <EmptyState
            icon={<PackageOpen size={22} />}
            title="这个状态下还没有订单"
            description="换个筛选条件看看，或者回到全部订单，继续跟进正在进行的流转。"
            action={
              <Button variant="secondary" onClick={() => handleStatusChange('all')}>
                查看全部订单
              </Button>
            }
          />
        ) : role === 'buyer' ? (
          <EmptyState
            icon={<ShoppingBag size={22} />}
            title="还没有买到的订单"
            description="去逛逛校园里的闲置好物，遇到喜欢的，就把它带回宿舍吧。下单后可以在这里跟进支付与交接。"
            action={
              <Link to="/browse" className="btn btn-primary min-h-[44px]">
                去逛闲置
              </Link>
            }
          />
        ) : (
          <EmptyState
            icon={<Store size={22} />}
            title="还没有卖出的订单"
            description="把闲置发布出来，让它在另一位同学手里再走一程。买家下单后，订单会出现在这里。"
            action={
              <Link to="/publish" className="btn btn-primary min-h-[44px]">
                发布闲置
              </Link>
            }
          />
        )
      ) : (
        <div className="space-y-4">
          {items.map((order, index) => (
            <OrderCard key={order.id} order={order} index={index} />
          ))}
          <p className="pt-2 text-center text-[11px] leading-relaxed text-muted">
            积分由平台托管 · 当面验货后再确认收货 · 如有疑问可在订单内申请售后
          </p>
        </div>
      )}
    </div>
  );
}
