import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  ArrowRight,
  ArrowUpRight,
  Check,
  CheckCircle2,
  ClipboardCheck,
  Coins,
  Eye,
  Flag,
  PackageOpen,
  Percent,
  ReceiptText,
  RefreshCw,
  Scale,
  Users,
} from 'lucide-react';
import { toast } from 'sonner';
import type { AdminStats, Listing, OrderSummary } from '@shared/types';
import { api } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { cn } from '@/lib/cn';
import { formatDate, formatNumber, formatPoints, timeAgo } from '@/lib/format';
import { Button, OrderStatusBadge, Skeleton } from '@/components/ui';
import {
  AdminPageHeader,
  DataTable,
  ErrorState,
  Panel,
  QuietEmpty,
  SafeImage,
  type AdminTableColumn,
} from '@/components/admin/AdminKit';
import { DistributionBars, TrendChart } from '@/components/admin/charts';
import { OrderDetailModal } from '@/components/admin/OrderDetailModal';
import { handleAdminError, useAdminResource, useAdminTitle } from '@/components/admin/hooks';

type Tone = 'ink' | 'crimson' | 'gold' | 'sage' | 'sky' | 'amber';

const TONE_TILE: Record<Tone, string> = {
  ink: 'bg-[#f0ebe2] text-ink-soft',
  crimson: 'bg-crimson-50 text-crimson-700',
  gold: 'bg-gold-soft text-[#80602e]',
  sage: 'bg-sage-soft text-sage',
  sky: 'bg-sky-soft text-sky',
  amber: 'bg-amber-soft text-amber',
};

interface StatCardConfig {
  key: string;
  label: string;
  value: number;
  unit?: string;
  icon: typeof Users;
  tone: Tone;
  sub: string;
  to?: string;
  alert?: boolean;
}

const WEEKDAYS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];

function greetingFor(hour: number): string {
  if (hour < 5) return '夜深了';
  if (hour < 11) return '早上好';
  if (hour < 13) return '中午好';
  if (hour < 18) return '下午好';
  return '晚上好';
}

function buildCards(counts: AdminStats['counts']): StatCardConfig[] {
  return [
    {
      key: 'users',
      label: '学生用户',
      value: counts.users,
      icon: Users,
      tone: 'ink',
      sub: '已注册的校园账号',
    },
    {
      key: 'activeListings',
      label: '在售商品',
      value: counts.activeListings,
      icon: PackageOpen,
      tone: 'sage',
      sub: '当前可被兑换的好物',
      to: '/admin/listings?status=active',
    },
    {
      key: 'pendingListings',
      label: '待审核商品',
      value: counts.pendingListings,
      icon: ClipboardCheck,
      tone: 'gold',
      sub: counts.pendingListings > 0 ? '等待核对图文与品类' : '审核队列已清空',
      to: '/admin/listings?status=pending',
      alert: counts.pendingListings > 0,
    },
    {
      key: 'totalOrders',
      label: '总订单',
      value: counts.totalOrders,
      icon: ReceiptText,
      tone: 'sky',
      sub: `已完成 ${formatNumber(counts.completedOrders)} 笔`,
      to: '/admin/orders',
    },
    {
      key: 'openDisputes',
      label: '待处理纠纷',
      value: counts.openDisputes,
      icon: Scale,
      tone: 'crimson',
      sub: counts.openDisputes > 0 ? '积分冻结，等待仲裁' : '暂无待仲裁纠纷',
      to: '/admin/disputes?status=open',
      alert: counts.openDisputes > 0,
    },
    {
      key: 'pendingReports',
      label: '待处理举报',
      value: counts.pendingReports,
      icon: Flag,
      tone: 'amber',
      sub: counts.pendingReports > 0 ? '等待核实处理' : '暂无待核实举报',
      to: '/admin/reports?status=pending',
      alert: counts.pendingReports > 0,
    },
    {
      key: 'totalPointsCirculating',
      label: '流通积分',
      value: counts.totalPointsCirculating,
      icon: Coins,
      tone: 'gold',
      sub: `累计发行 ${formatNumber(counts.totalPointsIssued)}`,
    },
    {
      key: 'totalFees',
      label: '累计手续费',
      value: counts.totalFees,
      icon: Percent,
      tone: 'ink',
      sub: '按成交额 2% 计提',
    },
  ];
}

function StatCard({ card }: { card: StatCardConfig }) {
  const Icon = card.icon;
  const inner = (
    <div
      className={cn(
        'relative flex h-full min-w-0 flex-col overflow-hidden rounded-[22px] border bg-card p-4 transition-all sm:p-5',
        card.to
          ? 'border-line/80 hover:-translate-y-0.5 hover:border-line-strong hover:shadow-[0_28px_50px_-36px_rgba(62,39,23,.55)]'
          : 'border-line/80 shadow-[0_18px_40px_-38px_rgba(62,39,23,.4)]',
        card.alert && 'border-crimson-200/70 bg-[linear-gradient(150deg,#fffdf8_48%,#fbf1ef_100%)]',
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <span className="flex items-center gap-1.5 text-[11.5px] font-medium tracking-[0.02em] text-muted">
          {card.alert ? (
            <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-crimson-600" aria-hidden />
          ) : null}
          {card.label}
        </span>
        <span className={cn('grid h-8 w-8 shrink-0 place-items-center rounded-[11px]', TONE_TILE[card.tone])}>
          <Icon size={15} strokeWidth={1.9} aria-hidden />
        </span>
      </div>
      <div className="mt-3 flex items-baseline gap-1.5">
        <span className="font-serif text-[28px] font-bold leading-none tracking-tight text-ink tabular-nums sm:text-[32px]">
          {formatNumber(card.value)}
        </span>
        {card.unit ? <span className="text-[10.5px] font-medium text-muted">{card.unit}</span> : null}
      </div>
      <div className="mt-2 flex flex-1 items-end justify-between gap-2 text-[10.5px] leading-snug text-muted">
        <span>{card.sub}</span>
        {card.to ? (
          <ArrowUpRight
            size={13}
            className="shrink-0 text-muted/55 transition group-hover:-translate-y-0.5 group-hover:translate-x-0.5 group-hover:text-crimson-700"
            aria-hidden
          />
        ) : null}
      </div>
    </div>
  );

  if (!card.to) return <div className="h-full">{inner}</div>;
  return (
    <Link to={card.to} className="group block h-full rounded-[22px]" aria-label={`${card.label}：${card.value}`}>
      {inner}
    </Link>
  );
}

function DashboardSkeleton() {
  return (
    <div aria-busy="true" aria-label="正在加载运营数据">
      <div className="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
        {Array.from({ length: 8 }).map((_, index) => (
          <div key={index} className="rounded-[22px] border border-line/70 bg-card p-4 sm:p-5">
            <div className="flex justify-between">
              <Skeleton className="h-3 w-16" />
              <Skeleton className="h-8 w-8 rounded-[11px]" />
            </div>
            <Skeleton className="mt-4 h-8 w-24" />
            <Skeleton className="mt-3 h-2.5 w-28" />
          </div>
        ))}
      </div>
      <div className="mt-5 grid min-w-0 grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1.62fr)_minmax(0,1fr)]">
        <Skeleton className="h-[440px] rounded-[24px]" />
        <Skeleton className="h-[440px] rounded-[24px]" />
      </div>
      <div className="mt-5 grid min-w-0 grid-cols-1 gap-5 lg:grid-cols-2">
        <Skeleton className="h-[400px] rounded-[24px]" />
        <Skeleton className="h-[400px] rounded-[24px]" />
      </div>
      <Skeleton className="mt-5 h-[380px] rounded-[24px]" />
    </div>
  );
}

export default function AdminDashboardPage() {
  useAdminTitle('运营总览');
  const { user } = useAuth();
  const navigate = useNavigate();
  const { data: stats, loading, refreshing, error, reload } = useAdminResource<AdminStats>(
    () => api<AdminStats>('/admin/stats'),
    [],
  );
  const [approvingId, setApprovingId] = useState<number | null>(null);
  const [detailOrderId, setDetailOrderId] = useState<number | null>(null);

  const now = new Date();
  const greeting = greetingFor(now.getHours());
  const dateText = formatDate(now.toISOString(), 'YYYY年M月D日');
  const weekday = WEEKDAYS[now.getDay()];

  const pendingQueue = stats?.pendingQueue ?? [];
  const recentOrders = stats?.recentOrders ?? [];

  const orderColumns: AdminTableColumn<OrderSummary>[] = [
    {
      key: 'listing',
      header: '商品 / 订单号',
      mobile: 'title',
      cell: (order) => (
        <div className="flex items-center gap-2.5">
          <SafeImage
            src={order.listing.images?.[0]}
            alt={order.listing.title}
            className="h-10 w-10 rounded-[12px]"
          />
          <div className="min-w-0">
            <div className="line-clamp-2 text-[12.5px] font-medium leading-snug text-ink">
              {order.listing.title}
            </div>
            <div className="mt-0.5 truncate font-mono text-[10px] text-muted">
              {order.orderNo}
            </div>
          </div>
        </div>
      ),
    },
    {
      key: 'parties',
      header: '交易双方',
      mobileLabel: '交易双方',
      cell: (order) => (
        <div className="space-y-1 text-[11.5px] leading-tight">
          <div className="flex items-center gap-1.5">
            <span className="rounded bg-cream px-1 py-0.5 text-[9px] text-muted">买</span>
            <span className="truncate text-ink-soft">{order.buyer.nickname}</span>
          </div>
          <div className="flex items-center gap-1.5">
            <span className="rounded bg-cream px-1 py-0.5 text-[9px] text-muted">卖</span>
            <span className="truncate text-ink-soft">{order.seller.nickname}</span>
          </div>
        </div>
      ),
    },
    {
      key: 'amount',
      header: '成交积分',
      mobileLabel: '成交积分',
      tdClassName: 'whitespace-nowrap',
      cell: (order) => (
        <div>
          <span className="font-serif text-[15px] font-bold tabular-nums text-crimson-700">
            {formatNumber(order.amountPoints)}
          </span>
          <span className="ml-1 text-[10px] text-muted">积分</span>
          <div className="mt-0.5 text-[10px] tabular-nums text-muted">
            手续费 {formatNumber(order.feePoints)} · 实收 {formatNumber(order.sellerReceives)}
          </div>
        </div>
      ),
    },
    {
      key: 'status',
      header: '状态',
      mobile: 'badge',
      tdClassName: 'whitespace-nowrap',
      cell: (order) => <OrderStatusBadge status={order.status} />,
    },
    {
      key: 'createdAt',
      header: '创建时间',
      mobileLabel: '创建时间',
      tdClassName: 'whitespace-nowrap text-[12px] text-muted',
      cell: (order) => (
        <span title={formatDate(order.createdAt, 'YYYY年M月D日 HH:mm')}>
          {formatDate(order.createdAt, 'M月D日 HH:mm')}
        </span>
      ),
    },
    {
      key: 'actions',
      header: '操作',
      mobile: 'actions',
      thClassName: 'text-right',
      tdClassName: 'text-right',
      cell: (order) => (
        <Button
          variant="secondary"
          size="sm"
          className="min-h-10"
          icon={<Eye size={13} />}
          onClick={() => setDetailOrderId(order.id)}
          aria-label={`查看订单 ${order.orderNo}`}
        >
          查看
        </Button>
      ),
    },
  ];

  async function handleQuickApprove(listing: Listing) {
    if (approvingId !== null) return;
    setApprovingId(listing.id);
    try {
      await api(`/admin/listings/${listing.id}/review`, {
        method: 'POST',
        body: { decision: 'approve' },
      });
      toast.success(`「${listing.title}」已通过审核并上架`);
      reload({ silent: true });
    } catch (err) {
      handleAdminError(err, navigate);
      reload({ silent: true });
    } finally {
      setApprovingId(null);
    }
  }

  const description = stats
    ? `今天是 ${dateText}（${weekday}）。当前有 ${stats.counts.pendingListings} 件商品待审核、${stats.counts.openDisputes} 起纠纷待仲裁、${stats.counts.pendingReports} 条举报待处理。`
    : `今天是 ${dateText}（${weekday}）。这里是拾集 RUC 的平台运营总览。`;

  return (
    <div>
      <AdminPageHeader
        eyebrow="Overview / 运营总览"
        title={`${greeting}，${user?.nickname || '管理员'}`}
        description={description}
        actions={
          <Button
            variant="secondary"
            className="min-h-10"
            icon={<RefreshCw size={14} />}
            loading={refreshing}
            onClick={() => reload({ silent: true })}
          >
            刷新数据
          </Button>
        }
      />

      {loading ? (
        <DashboardSkeleton />
      ) : error || !stats ? (
        <ErrorState
          title="运营数据加载失败"
          message={error || '暂时无法获取后台统计数据，请稍后重试。'}
          onRetry={() => reload()}
        />
      ) : (
        <>
          {/* Metric cards */}
          <div className="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
            {buildCards(stats.counts).map((card) => (
              <StatCard key={card.key} card={card} />
            ))}
          </div>

          {/* Trend + pending queue */}
          <div className="mt-5 grid min-w-0 grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1.62fr)_minmax(0,1fr)]">
            <Panel
              title="近 7 日流转趋势"
              subtitle="新发布商品、新订单与完成订单的每日变化"
              actions={
                <span className="hidden items-center gap-1.5 rounded-full border border-line bg-cream/60 px-2.5 py-1 text-[10px] font-medium text-muted sm:inline-flex">
                  <span className="h-1.5 w-1.5 rounded-full bg-sage" aria-hidden />
                  数据截至今日
                </span>
              }
              className="h-full min-w-0"
            >
              <TrendChart data={stats.trend} />
            </Panel>

            <Panel
              title="待审核队列"
              subtitle="最新提交、等待核对上架的商品"
              actions={
                <Link
                  to="/admin/listings?status=pending"
                  className="admin-link inline-flex items-center gap-1 rounded-full py-1 text-[11.5px] font-semibold transition hover:gap-1.5"
                >
                  全部审核
                  <ArrowRight size={13} aria-hidden />
                </Link>
              }
              className="flex h-full min-w-0 flex-col"
              bodyClassName="flex flex-1 flex-col"
            >
              {pendingQueue.length === 0 ? (
                <QuietEmpty
                  className="my-auto"
                  icon={<CheckCircle2 size={18} />}
                  title="审核队列已清空"
                  description="新提交的闲置会出现在这里，及时审核能让好物更快流转。"
                />
              ) : (
                <ul className="-my-1 divide-y divide-line/55">
                  {pendingQueue.map((listing) => (
                    <li key={listing.id} className="flex min-w-0 flex-wrap items-center gap-3 py-3">
                      <SafeImage
                        src={listing.images?.[0]}
                        alt={listing.title}
                        className="h-11 w-11 rounded-[13px]"
                      />
                      <div className="min-w-0 flex-1">
                        <p
                          className="truncate text-[12.5px] font-medium text-ink"
                          title={listing.title}
                        >
                          {listing.title}
                        </p>
                        <div className="mt-1 flex items-center gap-1.5 text-[10.5px] text-muted">
                          <span className="max-w-[92px] truncate">{listing.seller.nickname}</span>
                          <span className="text-line-strong" aria-hidden>
                            ·
                          </span>
                          <span>{timeAgo(listing.createdAt)}</span>
                          <span className="text-line-strong" aria-hidden>
                            ·
                          </span>
                          <span className="truncate">{listing.category?.name}</span>
                        </div>
                        <div className="mt-1.5 flex items-baseline gap-1">
                          <span className="font-serif text-[14px] font-bold tabular-nums text-crimson-700">
                            {formatNumber(listing.pricePoints)}
                          </span>
                          <span className="text-[9.5px] text-muted">积分</span>
                        </div>
                      </div>
                      <Button
                        variant="success"
                        size="sm"
                        className="min-h-10 shrink-0"
                        icon={<Check size={13} />}
                        loading={approvingId === listing.id}
                        disabled={approvingId !== null && approvingId !== listing.id}
                        onClick={() => void handleQuickApprove(listing)}
                        aria-label={`通过商品「${listing.title}」的审核`}
                      >
                        通过
                      </Button>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
          </div>

          {/* Distributions */}
          <div className="mt-5 grid min-w-0 grid-cols-1 gap-5 lg:grid-cols-2">
            <Panel
              title="在售商品 · 分类分布"
              subtitle="当前在售好物的分类构成"
              actions={
                <span className="text-[10.5px] tabular-nums text-muted">
                  共 {formatNumber(stats.categoryStats.reduce((sum, item) => sum + item.count, 0))} 件
                </span>
              }
              className="h-full min-w-0"
            >
              <DistributionBars
                items={stats.categoryStats}
                emptyTitle="暂无在售分类数据"
                emptyDescription="待商品通过审核上架后，这里会展示分类分布。"
              />
            </Panel>
            <Panel
              title="在售商品 · 校区分布"
              subtitle="好物在四个校区的流转热度"
              actions={
                <span className="text-[10.5px] tabular-nums text-muted">
                  共 {formatNumber(stats.campusStats.reduce((sum, item) => sum + item.count, 0))} 件
                </span>
              }
              className="h-full min-w-0"
            >
              <DistributionBars
                items={stats.campusStats}
                emptyTitle="暂无在售校区数据"
                emptyDescription="待商品通过审核上架后，这里会展示校区分布。"
              />
            </Panel>
          </div>

          {/* Recent orders */}
          <Panel
            className="mt-5 min-w-0"
            title="最近订单"
            subtitle="平台最新产生的 6 笔交易"
            actions={
              <Link
                to="/admin/orders"
                className="inline-flex items-center gap-1 rounded-full py-1 text-[11.5px] font-semibold text-crimson-700 transition hover:gap-1.5"
              >
                全部订单
                <ArrowRight size={13} aria-hidden />
              </Link>
            }
          >
            <DataTable
              columns={orderColumns}
              rows={recentOrders}
              rowKey={(order) => order.id}
              minWidthClass="min-w-[840px]"
              skeletonRows={4}
              empty={
                <QuietEmpty
                  icon={<ReceiptText size={18} />}
                  title="还没有订单"
                  description="当同学下单后，最近订单会展示在这里。"
                />
              }
            />
          </Panel>
        </>
      )}

      <OrderDetailModal
        orderId={detailOrderId}
        open={detailOrderId !== null}
        onClose={() => setDetailOrderId(null)}
      />
    </div>
  );
}
