import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Check, Eye, Inbox, RefreshCw, X } from 'lucide-react';
import { toast } from 'sonner';
import type { AdminListingListResponse, Listing } from '@shared/types';
import { LISTING_STATUSES } from '@shared/constants';
import { ApiError, api } from '@/lib/api';
import { formatDate, formatNumber, timeAgo } from '@/lib/format';
import {
  Alert,
  Button,
  Field,
  ListingStatusBadge,
  Modal,
  Tabs,
  Textarea,
} from '@/components/ui';
import {
  AdminAvatar,
  AdminPageHeader,
  CategoryGlyph,
  CharCounter,
  DataTable,
  ErrorState,
  Panel,
  Pagination,
  QuietEmpty,
  SafeImage,
  SearchBox,
  type AdminTableColumn,
} from '@/components/admin/AdminKit';
import { ListingDetailModal } from '@/components/admin/ListingDetailModal';
import {
  handleAdminError,
  useAdminResource,
  useAdminTitle,
  useEnumParam,
} from '@/components/admin/hooks';

const LISTING_TABS = ['all', ...LISTING_STATUSES] as const;
type ListingTab = (typeof LISTING_TABS)[number];

const TAB_ITEMS: { value: ListingTab; label: string }[] = [
  { value: 'all', label: '全部' },
  { value: 'pending', label: '待审核' },
  { value: 'active', label: '在售' },
  { value: 'off_shelf', label: '已下架' },
  { value: 'rejected', label: '已驳回' },
  { value: 'reserved', label: '交易中' },
  { value: 'sold', label: '已售出' },
  { value: 'draft', label: '草稿' },
];

const PAGE_SIZE = 10;

export default function AdminListingsPage() {
  useAdminTitle('商品审核');
  const navigate = useNavigate();
  const [status, setStatus] = useEnumParam<ListingTab>('status', LISTING_TABS, 'all');
  const [qInput, setQInput] = useState('');
  const [q, setQ] = useState('');
  const [page, setPage] = useState(1);

  const { data, loading, refreshing, error, reload } = useAdminResource<AdminListingListResponse>(
    () =>
      api<AdminListingListResponse>('/admin/listings', {
        query: { status, q, page, pageSize: PAGE_SIZE },
      }),
    [status, q, page],
  );

  const [detailId, setDetailId] = useState<number | null>(null);
  const [approvingId, setApprovingId] = useState<number | null>(null);
  const [rejectTarget, setRejectTarget] = useState<Listing | null>(null);
  const [rejectReason, setRejectReason] = useState('');
  const [rejectError, setRejectError] = useState<string | null>(null);
  const [rejecting, setRejecting] = useState(false);

  // A new status tab always starts from the first page.
  useEffect(() => {
    setPage(1);
  }, [status]);

  function changeTab(next: ListingTab) {
    if (next === status) return;
    setStatus(next);
    setPage(1);
  }

  function submitSearch() {
    const next = qInput.trim();
    if (next === q && page === 1) {
      reload();
      return;
    }
    setQ(next);
    setPage(1);
  }

  function clearSearch() {
    setQInput('');
    setQ('');
    setPage(1);
  }

  function clearFilters() {
    setQInput('');
    setQ('');
    setStatus('all');
    setPage(1);
  }

  /** Rows leave the current filtered list after approve/reject; step back if the page empties. */
  function refreshAfterLeave() {
    if (status !== 'all' && data && data.items.length <= 1 && page > 1) {
      setPage(page - 1);
    } else {
      reload({ silent: true });
    }
  }

  async function approveListing(listing: Listing) {
    if (approvingId !== null) return;
    setApprovingId(listing.id);
    try {
      await api(`/admin/listings/${listing.id}/review`, {
        method: 'POST',
        body: { decision: 'approve' },
      });
      toast.success(`已通过审核，「${listing.title}」现已上架`);
      if (detailId === listing.id) setDetailId(null);
      refreshAfterLeave();
    } catch (err) {
      handleAdminError(err, navigate);
      if (detailId === listing.id) setDetailId(null);
      reload({ silent: true });
    } finally {
      setApprovingId(null);
    }
  }

  function openReject(listing: Listing) {
    setDetailId(null);
    setRejectTarget(listing);
    setRejectReason('');
    setRejectError(null);
  }

  function closeReject() {
    if (rejecting) return;
    setRejectTarget(null);
    setRejectReason('');
    setRejectError(null);
  }

  async function submitReject() {
    if (!rejectTarget || rejecting) return;
    const reason = rejectReason.trim();
    if (reason.length < 2) {
      setRejectError('请填写至少 2 个字的驳回原因，方便卖家修改后重新提交');
      return;
    }
    if (reason.length > 200) {
      setRejectError('驳回原因不能超过 200 个字');
      return;
    }
    setRejectError(null);
    setRejecting(true);
    try {
      await api(`/admin/listings/${rejectTarget.id}/review`, {
        method: 'POST',
        body: { decision: 'reject', reason },
      });
      toast.success(`已驳回「${rejectTarget.title}」，并通知卖家修改后重新提交`);
      setRejectTarget(null);
      setRejectReason('');
      refreshAfterLeave();
    } catch (err) {
      handleAdminError(err, navigate);
      if (err instanceof ApiError && (err.status === 404 || err.status === 409)) {
        setRejectTarget(null);
        reload({ silent: true });
      }
    } finally {
      setRejecting(false);
    }
  }

  const columns: AdminTableColumn<Listing>[] = [
    {
      key: 'listing',
      header: '商品',
      mobile: 'title',
      cell: (listing) => (
        <div className="flex items-center gap-2.5">
          <SafeImage
            src={listing.images?.[0]}
            alt={listing.title}
            className="h-11 w-11 rounded-[13px]"
          />
          <div className="min-w-0">
            <p className="line-clamp-2 text-[12.5px] font-medium leading-snug text-ink">
              {listing.title}
            </p>
            <p className="mt-1 flex items-center gap-1.5 text-[10px] text-muted">
              <span className="font-mono">#{listing.id}</span>
              <span className="text-line-strong" aria-hidden>
                ·
              </span>
              <span>{timeAgo(listing.createdAt)}</span>
            </p>
          </div>
        </div>
      ),
    },
    {
      key: 'category',
      header: '分类',
      mobileLabel: '分类',
      cell: (listing) => (
        <span className="inline-flex items-center gap-1.5 text-[12px] text-ink-soft">
          <span className="grid h-7 w-7 shrink-0 place-items-center rounded-[9px] bg-cream text-ink-soft">
            <CategoryGlyph icon={listing.category?.icon || 'Package'} size={14} />
          </span>
          <span className="truncate">{listing.category?.name || '未分类'}</span>
        </span>
      ),
    },
    {
      key: 'seller',
      header: '卖家',
      mobileLabel: '卖家',
      cell: (listing) => <SellerCell listing={listing} />,
    },
    {
      key: 'price',
      header: '积分',
      mobileLabel: '积分',
      thClassName: 'text-right',
      tdClassName: 'text-right whitespace-nowrap',
      cell: (listing) => (
        <span className="font-serif text-[15px] font-bold tabular-nums text-crimson-700">
          {formatNumber(listing.pricePoints)}
        </span>
      ),
    },
    {
      key: 'status',
      header: '状态',
      mobile: 'badge',
      tdClassName: 'whitespace-nowrap',
      cell: (listing) => <ListingStatusBadge status={listing.status} />,
    },
    {
      key: 'createdAt',
      header: '提交时间',
      mobileLabel: '提交时间',
      tdClassName: 'whitespace-nowrap text-[12px] text-muted',
      cell: (listing) => (
        <span title={formatDate(listing.createdAt, 'YYYY年M月D日 HH:mm')}>
          {formatDate(listing.createdAt, 'M月D日 HH:mm')}
        </span>
      ),
    },
    {
      key: 'actions',
      header: '操作',
      mobile: 'actions',
      thClassName: 'text-right',
      tdClassName: 'text-right',
      cell: (listing) => {
        const isPending = listing.status === 'pending';
        return (
          <div className="flex flex-wrap items-center justify-end gap-1.5">
            {isPending ? (
              <>
                <Button
                  variant="success"
                  size="sm"
                  className="min-h-10"
                  icon={<Check size={13} />}
                  loading={approvingId === listing.id}
                  disabled={approvingId !== null && approvingId !== listing.id}
                  onClick={() => void approveListing(listing)}
                  aria-label={`通过商品「${listing.title}」的审核`}
                >
                  通过
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  className="min-h-10"
                  icon={<X size={13} />}
                  disabled={approvingId !== null || rejecting}
                  onClick={() => openReject(listing)}
                  aria-label={`驳回商品「${listing.title}」`}
                >
                  驳回
                </Button>
              </>
            ) : null}
            <Button
              variant={isPending ? 'ghost' : 'secondary'}
              size="sm"
              className="min-h-10"
              icon={<Eye size={13} />}
              onClick={() => setDetailId(listing.id)}
              aria-label={`查看商品「${listing.title}」详情`}
            >
              查看
            </Button>
          </div>
        );
      },
    },
  ];

  const hasFilter = q.length > 0 || status !== 'all';

  return (
    <div>
      <AdminPageHeader
        eyebrow="Moderation / 商品审核"
        title="商品审核"
        description="核对图文与品类，让每一件好物安心上架。驳回时请写明原因，帮助卖家修改后重新提交。"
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
            onChange={(value) => changeTab(value as ListingTab)}
            className="w-fit max-w-full"
          />
          <SearchBox
            value={qInput}
            onChange={setQInput}
            onSubmit={submitSearch}
            onClear={clearSearch}
            placeholder="搜索商品标题 / 卖家昵称"
            label="搜索商品标题或卖家昵称"
            className="xl:w-[286px]"
          />
        </div>

        {loading ? (
          <DataTable
            columns={columns}
            rows={[]}
            rowKey={(listing) => listing.id}
            loading
            skeletonRows={5}
            minWidthClass="min-w-[960px]"
          />
        ) : error ? (
          <ErrorState
            title="商品列表加载失败"
            message={error}
            onRetry={() => reload()}
          />
        ) : data ? (
          <>
            <DataTable
              columns={columns}
              rows={data.items}
              rowKey={(listing) => listing.id}
              minWidthClass="min-w-[960px]"
              empty={
                <QuietEmpty
                  icon={<Inbox size={18} />}
                  title={q ? `没有找到与「${q}」匹配的商品` : '这里还没有商品'}
                  description={
                    q
                      ? '试试更换关键词，或清除筛选查看全部商品。'
                      : status === 'pending'
                        ? '当前没有待审核的商品，审核队列已清空。'
                        : '新发布的商品会出现在这里。'
                  }
                  action={
                    hasFilter ? (
                      <Button
                        variant="secondary"
                        className="min-h-10"
                        onClick={clearFilters}
                      >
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
                  unit="件商品"
                />
              </div>
            ) : null}
          </>
        ) : null}
      </Panel>

      {/* Detail */}
      <ListingDetailModal
        listingId={detailId}
        open={detailId !== null}
        onClose={() => setDetailId(null)}
        onApprove={(listing) => void approveListing(listing)}
        onReject={(listing) => openReject(listing)}
        approving={detailId !== null && approvingId === detailId}
      />

      {/* Reject reason */}
      <Modal
        open={rejectTarget !== null}
        onClose={closeReject}
        title="驳回商品审核"
        description={
          rejectTarget
            ? `「${rejectTarget.title}」将退回卖家修改，并通知卖家本次驳回原因。`
            : '请填写驳回原因'
        }
        size="md"
        footer={
          <>
            <Button
              variant="secondary"
              className="min-h-10 flex-1 sm:flex-none"
              onClick={closeReject}
              disabled={rejecting}
            >
              取消
            </Button>
            <Button
              variant="danger"
              className="min-h-10 flex-1 sm:flex-none"
              icon={<X size={14} />}
              loading={rejecting}
              onClick={() => void submitReject()}
            >
              确认驳回
            </Button>
          </>
        }
      >
        {rejectTarget ? (
          <div className="space-y-4 pb-1">
            <div className="flex items-center gap-3 rounded-2xl border border-line/70 bg-cream/45 p-3">
              <SafeImage
                src={rejectTarget.images?.[0]}
                alt={rejectTarget.title}
                className="h-12 w-12 rounded-[12px]"
              />
              <div className="min-w-0 flex-1">
                <p className="truncate text-[13px] font-medium text-ink">
                  {rejectTarget.title}
                </p>
                <p className="mt-1 truncate text-[11px] text-muted">
                  {rejectTarget.seller.nickname} · {rejectTarget.category?.name || '未分类'} ·{' '}
                  {formatNumber(rejectTarget.pricePoints)} 积分
                </p>
              </div>
            </div>

            <Field
              label="驳回原因"
              htmlFor="listing-reject-reason"
              required
              error={rejectError ?? undefined}
              hint="2–200 字。原因会展示给卖家，帮助其修改后重新提交审核。"
            >
              <Textarea
                id="listing-reject-reason"
                value={rejectReason}
                onChange={(event) => {
                  setRejectReason(event.target.value);
                  if (rejectError) setRejectError(null);
                }}
                maxLength={200}
                placeholder="例如：商品图片与描述不符，请补充实物细节图；或分类选择有误，请核对后重新提交。"
                aria-invalid={Boolean(rejectError)}
                style={{ minHeight: 110 }}
              />
            </Field>
            <CharCounter value={rejectReason} max={200} />

            <Alert tone="warning">
              驳回后商品状态将变为「未通过」，卖家会收到通知；卖家修改并重新提交后可再次进入审核队列。
            </Alert>
          </div>
        ) : null}
      </Modal>
    </div>
  );
}

function SellerCell({ listing }: { listing: Listing }) {
  return (
    <span className="flex min-w-0 items-center gap-2">
      <AdminAvatar user={listing.seller} size="xs" />
      <span className="max-w-[88px] truncate text-[12px] text-ink-soft">
        {listing.seller.nickname}
      </span>
    </span>
  );
}
