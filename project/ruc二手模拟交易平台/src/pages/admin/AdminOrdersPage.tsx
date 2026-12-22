import { useEffect, useState } from 'react';
import { Eye, Inbox, ReceiptText, RefreshCw } from 'lucide-react';
import type { AdminOrderListResponse, OrderSummary } from '@shared/types';
import { ORDER_STATUSES, ORDER_STATUS_LABELS } from '@shared/constants';
import { api } from '@/lib/api';
import { formatDate, formatNumber } from '@/lib/format';
import { Button, OrderStatusBadge, Tabs } from '@/components/ui';
import {
  AdminPageHeader,
  DataTable,
  ErrorState,
  Panel,
  Pagination,
  QuietEmpty,
  SafeImage,
  SearchBox,
  type AdminTableColumn,
} from '@/components/admin/AdminKit';
import { OrderDetailModal } from '@/components/admin/OrderDetailModal';
import { useAdminResource, useAdminTitle, useEnumParam } from '@/components/admin/hooks';

const ORDER_TABS = ['all', ...ORDER_STATUSES] as const;
type OrderTab = (typeof ORDER_TABS)[number];

const TAB_ITEMS: { value: OrderTab; label: string }[] = [
  { value: 'all', label: '全部' },
  ...ORDER_STATUSES.map((value) => ({ value, label: ORDER_STATUS_LABELS[value] })),
];

const PAGE_SIZE = 10;

export default function AdminOrdersPage() {
  useAdminTitle('订单管理');
  const [status, setStatus] = useEnumParam<OrderTab>('status', ORDER_TABS, 'all');
  const [qInput, setQInput] = useState('');
  const [q, setQ] = useState('');
  const [page, setPage] = useState(1);
  const [detailId, setDetailId] = useState<number | null>(null);

  const { data, loading, refreshing, error, reload } = useAdminResource<AdminOrderListResponse>(
    () =>
      api<AdminOrderListResponse>('/admin/orders', {
        query: { status, q, page, pageSize: PAGE_SIZE },
      }),
    [status, q, page],
  );

  useEffect(() => {
    setPage(1);
  }, [status]);

  function submitSearch() {
    const next = qInput.trim();
    if (next === q && page === 1) {
      reload();
      return;
    }
    setQ(next);
    setPage(1);
  }

  function clearFilters() {
    setQInput('');
    setQ('');
    setStatus('all');
    setPage(1);
  }

  const columns: AdminTableColumn<OrderSummary>[] = [
    {
      key: 'listing',
      header: '商品 / 订单号',
      mobile: 'title',
      cell: (order) => (
        <div className="flex items-center gap-2.5">
          <SafeImage
            src={order.listing.images?.[0]}
            alt={order.listing.title}
            className="h-11 w-11 rounded-[13px]"
          />
          <div className="min-w-0">
            <p className="line-clamp-2 text-[12.5px] font-medium leading-snug text-ink">
              {order.listing.title}
            </p>
            <p className="mt-1 truncate font-mono text-[10px] text-muted">
              {order.orderNo}
            </p>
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
            <span className="max-w-[90px] truncate text-ink-soft">{order.buyer.nickname}</span>
          </div>
          <div className="flex items-center gap-1.5">
            <span className="rounded bg-cream px-1 py-0.5 text-[9px] text-muted">卖</span>
            <span className="max-w-[90px] truncate text-ink-soft">{order.seller.nickname}</span>
          </div>
        </div>
      ),
    },
    {
      key: 'amount',
      header: '金额结算',
      mobileLabel: '金额结算',
      tdClassName: 'whitespace-nowrap',
      cell: (order) => (
        <div>
          <div>
            <span className="font-serif text-[15px] font-bold tabular-nums text-crimson-700">
              {formatNumber(order.amountPoints)}
            </span>
            <span className="ml-1 text-[9.5px] text-muted">积分</span>
          </div>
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
          onClick={() => setDetailId(order.id)}
          aria-label={`查看订单 ${order.orderNo}`}
        >
          查看
        </Button>
      ),
    },
  ];

  const hasFilter = q.length > 0 || status !== 'all';

  return (
    <div>
      <AdminPageHeader
        eyebrow="Orders / 订单管理"
        title="订单管理"
        description="查看平台全部订单的流转情况与金额结算；点击「查看」可核对交易双方、事件时间线与纠纷摘要。"
        actions={
          <Button
            variant="secondary"
            className="min-h-10"
            icon={<RefreshCw size={14} />}
            loading={refreshing}
            onClick={() => reload({ silent: true })}
          >
            刷新列表
          </Button>
        }
      />

      <Panel bodyClassName="space-y-4">
        <div className="flex flex-col gap-3 xl:flex-row xl:items-center xl:justify-between">
          <Tabs
            items={TAB_ITEMS.map((tab) => ({ value: tab.value, label: tab.label }))}
            value={status}
            onChange={(value) => {
              setStatus(value as OrderTab);
              setPage(1);
            }}
            className="w-fit max-w-full"
          />
          <SearchBox
            value={qInput}
            onChange={setQInput}
            onSubmit={submitSearch}
            onClear={() => {
              setQInput('');
              setQ('');
              setPage(1);
            }}
            placeholder="搜索订单号 / 商品 / 买家 / 卖家"
            label="搜索订单号、商品标题、买家或卖家昵称"
            className="xl:w-[302px]"
          />
        </div>

        {loading ? (
          <DataTable
            columns={columns}
            rows={[]}
            rowKey={(order) => order.id}
            loading
            skeletonRows={5}
            minWidthClass="min-w-[900px]"
          />
        ) : error ? (
          <ErrorState title="订单列表加载失败" message={error} onRetry={() => reload()} />
        ) : data ? (
          <>
            <DataTable
              columns={columns}
              rows={data.items}
              rowKey={(order) => order.id}
              minWidthClass="min-w-[900px]"
              empty={
                <QuietEmpty
                  icon={<Inbox size={18} />}
                  title={q ? `没有找到与「${q}」匹配的订单` : '这里还没有订单'}
                  description={
                    q
                      ? '可以尝试订单号、商品标题或买卖双方的昵称。'
                      : status === 'all'
                        ? '当同学们发起交易后，订单会出现在这里。'
                        : '当前状态下暂时没有订单，切换其他状态试试。'
                  }
                  action={
                    hasFilter ? (
                      <Button variant="secondary" className="min-h-10" onClick={clearFilters}>
                        清除筛选条件
                      </Button>
                    ) : undefined
                  }
                />
              }
            />
            {data.total > 0 ? (
              <div className="border-t border-line/60 pt-4">
                <Pagination
                  page={page}
                  pageSize={data.pageSize}
                  total={data.total}
                  onChange={setPage}
                  unit="笔订单"
                />
              </div>
            ) : null}
          </>
        ) : null}

        <div className="flex items-center gap-1.5 text-[10.5px] text-muted">
          <ReceiptText size={12} aria-hidden />
          共 {data ? formatNumber(data.total) : '—'} 笔订单 · 订单状态由买卖双方在订单页推进，管理员仅作查看与纠纷仲裁。
        </div>
      </Panel>

      <OrderDetailModal
        orderId={detailId}
        open={detailId !== null}
        onClose={() => setDetailId(null)}
      />
    </div>
  );
}
