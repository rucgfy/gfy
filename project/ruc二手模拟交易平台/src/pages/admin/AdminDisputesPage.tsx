import { useState } from 'react';
import {
  Eye,
  Gavel,
  HandCoins,
  RefreshCw,
  Scale,
  Undo2,
} from 'lucide-react';
import type { AdminDispute, AdminDisputeListResponse } from '@shared/types';
import { api } from '@/lib/api';
import { cn } from '@/lib/cn';
import { formatDate, formatNumber } from '@/lib/format';
import { Button, OrderStatusBadge, Skeleton, Tabs } from '@/components/ui';
import {
  ADMIN_PANEL,
  AdminAvatar,
  AdminPageHeader,
  ErrorState,
  QuietEmpty,
  SafeImage,
} from '@/components/admin/AdminKit';
import { DisputeDetailModal } from '@/components/admin/DisputeDetailModal';
import {
  useAdminResource,
  useAdminTitle,
  useEnumParam,
} from '@/components/admin/hooks';
import { DisputeStatusBadge } from '@/components/admin/status';

const DISPUTE_TABS = ['all', 'open', 'resolved'] as const;
type DisputeTab = (typeof DISPUTE_TABS)[number];

const PAGE_TITLE: Record<DisputeTab, { emptyTitle: string; emptyDescription: string }> = {
  all: {
    emptyTitle: '还没有纠纷记录',
    emptyDescription: '买卖双方在订单中申请售后时，纠纷会出现在这里等待仲裁。',
  },
  open: {
    emptyTitle: '暂无待处理的纠纷',
    emptyDescription: '当前没有需要仲裁的售后申请，平台交易秩序良好。',
  },
  resolved: {
    emptyTitle: '暂无已处理的纠纷',
    emptyDescription: '完成裁决的纠纷会归档在这里，方便随时查阅处理结果。',
  },
};

function DisputeSkeleton() {
  return (
    <div className="space-y-3.5" aria-busy="true" aria-label="正在加载纠纷列表">
      {[0, 1, 2].map((item) => (
        <div key={item} className={cn(ADMIN_PANEL, 'p-4 sm:p-5')}>
          <div className="flex items-center gap-3">
            <Skeleton className="h-10 w-10 rounded-full" />
            <div className="space-y-2">
              <Skeleton className="h-3 w-32" />
              <Skeleton className="h-2.5 w-44" />
            </div>
            <Skeleton className="ml-auto h-6 w-16 rounded-full" />
          </div>
          <div className="mt-4 grid gap-4 xl:grid-cols-2">
            <div className="space-y-2.5">
              <Skeleton className="h-2.5 w-16" />
              <Skeleton className="h-5 w-2/3" />
              <Skeleton className="h-3 w-full" />
            </div>
            <Skeleton className="h-24 w-full rounded-2xl" />
          </div>
        </div>
      ))}
    </div>
  );
}

export default function AdminDisputesPage() {
  useAdminTitle('纠纷处理');
  const [status, setStatus] = useEnumParam<DisputeTab>('status', DISPUTE_TABS, 'all');
  const [detailId, setDetailId] = useState<number | null>(null);

  const { data, loading, refreshing, error, reload } =
    useAdminResource<AdminDisputeListResponse>(
      () => api<AdminDisputeListResponse>('/admin/disputes', { query: { status } }),
      [status],
    );

  const counts = data?.counts ?? { open: 0, resolved: 0 };
  const items = data?.items ?? [];
  const activeDispute =
    detailId !== null && data ? data.items.find((item) => item.id === detailId) ?? null : null;
  const emptyCopy = PAGE_TITLE[status];

  return (
    <div>
      <AdminPageHeader
        eyebrow="Disputes / 纠纷处理"
        title="纠纷处理"
        description="买卖双方协商未果时，由管理员依据订单事件与双方说明作出裁决。退款或放款都会即时变更积分与商品状态，且不可撤销。"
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

      <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <Tabs
          items={[
            { value: 'all', label: '全部', count: data ? counts.open + counts.resolved : undefined },
            { value: 'open', label: '待处理', count: data ? counts.open : undefined },
            { value: 'resolved', label: '已处理', count: data ? counts.resolved : undefined },
          ]}
          value={status}
          onChange={(value) => setStatus(value as DisputeTab)}
          className="w-fit max-w-full"
        />
        <p className="flex items-center gap-1.5 text-[11px] text-muted">
          <Scale size={13} aria-hidden />
          待处理纠纷会优先展示；裁决前请先核对订单事件时间线。
        </p>
      </div>

      {loading ? (
        <DisputeSkeleton />
      ) : error ? (
        <ErrorState title="纠纷列表加载失败" message={error} onRetry={() => reload()} />
      ) : items.length === 0 ? (
        <QuietEmpty
          icon={<Scale size={20} />}
          title={emptyCopy.emptyTitle}
          description={emptyCopy.emptyDescription}
          className="py-16"
          action={
            status !== 'all' ? (
              <Button
                variant="secondary"
                className="min-h-10"
                onClick={() => setStatus('all')}
              >
                查看全部纠纷
              </Button>
            ) : undefined
          }
        />
      ) : (
        <div className="space-y-3.5">
          {items.map((dispute) => (
            <DisputeCard key={dispute.id} dispute={dispute} onView={() => setDetailId(dispute.id)} />
          ))}
        </div>
      )}

      <DisputeDetailModal
        dispute={activeDispute}
        open={detailId !== null && activeDispute !== null}
        onClose={() => setDetailId(null)}
        onResolved={() => reload({ silent: true })}
      />
    </div>
  );
}

function DisputeCard({ dispute, onView }: { dispute: AdminDispute; onView: () => void }) {
  const isOpen = dispute.status === 'open';
  const isRefund = dispute.status === 'resolved_refund';
  const order = dispute.order;

  return (
    <article className={cn(ADMIN_PANEL, 'overflow-hidden')}>
      <div className="flex flex-col gap-4 p-4 sm:p-5 xl:flex-row xl:items-stretch">
        <div className="min-w-0 flex-1">
          {/* Applicant + status */}
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="flex min-w-0 items-center gap-2.5">
              <AdminAvatar user={dispute.applicant} size="md" />
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <span className="truncate text-[13px] font-medium text-ink">
                    {dispute.applicantName || dispute.applicant.nickname}
                  </span>
                  <span className="rounded-full bg-cream px-2 py-0.5 text-[9.5px] text-muted">
                    申请人
                  </span>
                  <span className="text-[10.5px] text-muted">
                    发起于 {formatDate(dispute.createdAt, 'M月D日 HH:mm')}
                  </span>
                </div>
                <div className="mt-1 truncate text-[10.5px] text-muted">
                  {[dispute.applicant.school, dispute.applicant.degree, dispute.applicant.campus]
                    .filter(Boolean)
                    .join(' · ') || '未填写院系信息'}
                </div>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <span className="font-mono text-[10px] text-muted">纠纷 #{dispute.id}</span>
              <DisputeStatusBadge status={dispute.status} />
            </div>
          </div>

          <div className="mt-4 grid gap-3.5 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.05fr)]">
            {/* Reason / description */}
            <div className="min-w-0">
              <div className="text-[9.5px] font-semibold uppercase tracking-[0.16em] text-muted">
                纠纷原因
              </div>
              <h3 className="mt-1.5 font-serif text-[19px] font-bold leading-snug text-ink">
                {dispute.reason}
              </h3>
              <p className="mt-1.5 line-clamp-2 whitespace-pre-line break-words text-[12.5px] leading-relaxed text-ink-soft">
                {dispute.description || '申请人未填写详细情况说明。'}
              </p>

              {!isOpen ? (
                <div className="mt-3 rounded-2xl border border-line/70 bg-cream/50 p-3">
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                    <span className="inline-flex items-center gap-1.5 text-[11.5px] font-semibold text-ink">
                      {isRefund ? (
                        <Undo2 size={13} className="text-sky" aria-hidden />
                      ) : (
                        <HandCoins size={13} className="text-sage" aria-hidden />
                      )}
                      裁决结果：{isRefund ? '退款给买家' : '放款给卖家'}
                    </span>
                    <span className="text-[10.5px] text-muted">
                      · 处理于 {formatDate(dispute.resolvedAt, 'M月D日 HH:mm')}
                    </span>
                  </div>
                  <p className="mt-1.5 line-clamp-2 whitespace-pre-line break-words text-[12px] leading-relaxed text-ink-soft">
                    {dispute.resolutionNote || '管理员未填写处理说明。'}
                  </p>
                </div>
              ) : null}
            </div>

            {/* Order snapshot */}
            <div className="min-w-0 rounded-2xl border border-line/70 bg-cream/45 p-3">
              <div className="flex items-center gap-2.5">
                <SafeImage
                  src={order.listing.images?.[0]}
                  alt={order.listing.title}
                  className="h-11 w-11 rounded-[12px]"
                />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-[12.5px] font-medium text-ink">
                    {order.listing.title}
                  </p>
                  <p className="mt-0.5 truncate font-mono text-[10px] text-muted">
                    {order.orderNo}
                  </p>
                </div>
                <OrderStatusBadge status={order.status} />
              </div>
              <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t border-line/60 pt-2.5 text-[11px] text-muted">
                <span className="inline-flex items-center gap-1">
                  <span className="rounded bg-card px-1 py-0.5 text-[9px]">买</span>
                  {order.buyer.nickname}
                </span>
                <span className="inline-flex items-center gap-1">
                  <span className="rounded bg-card px-1 py-0.5 text-[9px]">卖</span>
                  {order.seller.nickname}
                </span>
                <span className="ml-auto inline-flex items-baseline gap-1">
                  <span className="font-serif text-[16px] font-bold tabular-nums text-crimson-700">
                    {formatNumber(order.amountPoints)}
                  </span>
                  <span className="text-[9.5px]">积分</span>
                </span>
              </div>
            </div>
          </div>
        </div>

        {/* Action column */}
        <div className="flex shrink-0 flex-row items-center gap-2 border-t border-line/60 pt-3.5 xl:w-[154px] xl:flex-col xl:items-stretch xl:justify-center xl:border-l xl:border-t-0 xl:pl-4 xl:pt-0">
          <Button
            variant={isOpen ? 'primary' : 'secondary'}
            className="min-h-10 flex-1 xl:flex-none"
            icon={isOpen ? <Gavel size={14} /> : <Eye size={14} />}
            onClick={onView}
            aria-label={isOpen ? `查看并处理纠纷 #${dispute.id}` : `查看纠纷 #${dispute.id} 详情`}
          >
            {isOpen ? '查看并处理' : '查看详情'}
          </Button>
          <p className="hidden text-center text-[10px] leading-relaxed text-muted xl:block">
            {isOpen ? (
              <>
                积分处于冻结状态
                <br />
                请核对事件后裁决
              </>
            ) : (
              '已归档 · 不可修改'
            )}
          </p>
          {isOpen ? (
            <p className="max-w-[120px] text-[10px] leading-relaxed text-muted xl:hidden">
              积分已冻结，等待仲裁
            </p>
          ) : null}
        </div>
      </div>
    </article>
  );
}
