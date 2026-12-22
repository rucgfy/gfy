import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  Archive,
  ArrowUpRight,
  CircleAlert,
  Clock,
  Eye,
  Heart,
  MapPin,
  PackageOpen,
  Pencil,
  Plus,
  RefreshCw,
  RotateCcw,
  Trash2,
} from 'lucide-react';
import { toast } from 'sonner';
import { LISTING_STATUS_LABELS } from '@shared/constants';
import type { Listing, MyListingsResponse } from '@shared/types';
import { ConfirmDialog } from '@/components/account/ConfirmDialog';
import { MePageHeading } from '@/components/account/PageHeading';
import { fallbackToPlaceholder } from '@/components/account/utils';
import { Button, EmptyState, ListingStatusBadge, Points, Skeleton, Tabs } from '@/components/ui';
import { api, errorMessage } from '@/lib/api';
import { formatCompact, formatDateTime, timeAgo } from '@/lib/format';

const STATUS_TABS = [
  { value: 'all', label: '全部' },
  { value: 'active', label: '在售' },
  { value: 'pending', label: '审核中' },
  { value: 'draft', label: '草稿' },
  { value: 'rejected', label: '未通过' },
  { value: 'off_shelf', label: '已下架' },
  { value: 'reserved', label: '交易中' },
  { value: 'sold', label: '已售出' },
] as const;

type StatusTab = (typeof STATUS_TABS)[number]['value'];
type RowAction = 'off' | 'relist';

const VALID_TABS = new Set<string>(STATUS_TABS.map((tab) => tab.value));
const EDITABLE_STATUSES = new Set<string>(['draft', 'rejected', 'off_shelf', 'active']);

function statusHint(listing: Listing): string | null {
  switch (listing.status) {
    case 'pending':
      return '正在等待管理员审核，通过后会公开展示；审核期间暂不可修改。';
    case 'reserved':
      return '有买家正在交易中，订单结束前暂不可修改，也无法删除。';
    case 'sold':
      return '这件好物已经找到新主人，交易记录会一直为你保留。';
    case 'off_shelf':
      return '已下架，不会出现在前台。修改后可重新提交审核，或直接重新上架。';
    default:
      return null;
  }
}

function TabsSkeleton() {
  return (
    <div className="flex gap-1.5 overflow-hidden" aria-hidden>
      {[0, 1, 2, 3, 4, 5, 6, 7].map((index) => (
        <Skeleton key={index} className="h-9 w-[68px] shrink-0 rounded-full" />
      ))}
    </div>
  );
}

function ListSkeleton() {
  return (
    <div className="space-y-3" aria-hidden>
      {[0, 1, 2].map((index) => (
        <div key={index} className="card flex gap-4 p-4">
          <Skeleton className="h-[98px] w-[98px] shrink-0 rounded-[16px] sm:h-[128px] sm:w-[172px] sm:rounded-[18px]" />
          <div className="min-w-0 flex-1 space-y-2.5">
            <Skeleton className="h-3 w-28" />
            <Skeleton className="h-5 w-3/4" />
            <Skeleton className="h-4 w-24" />
            <Skeleton className="h-9 w-52 rounded-full" />
          </div>
        </div>
      ))}
    </div>
  );
}

function ListEmpty({ status, onShowAll }: { status: StatusTab; onShowAll: () => void }) {
  if (status === 'all') {
    return (
      <EmptyState
        icon={<PackageOpen size={24} aria-hidden />}
        title="还没有发布过闲置"
        description="把用不上的好物拍下来，写上几句介绍，让它去往下一间宿舍。"
        action={
          <Link to="/publish" className="btn btn-primary min-h-10">
            <Plus size={15} aria-hidden /> 发布第一件闲置
          </Link>
        }
      />
    );
  }
  const label = STATUS_TABS.find((tab) => tab.value === status)?.label ?? '';
  return (
    <EmptyState
      icon={<PackageOpen size={24} aria-hidden />}
      title={`「${label}」下暂时没有好物`}
      description="换个分类看看，或者现在发布一件新的闲置。"
      action={
        <div className="flex flex-wrap items-center justify-center gap-2">
          <Button variant="secondary" onClick={onShowAll} className="min-h-10">
            查看全部
          </Button>
          <Link to="/publish" className="btn btn-primary min-h-10">
            <Plus size={15} aria-hidden /> 发布新闲置
          </Link>
        </div>
      }
    />
  );
}

interface ListingRowProps {
  listing: Listing;
  busy: { id: number; action: RowAction } | null;
  onOffShelf: (listing: Listing) => void;
  onRelist: (listing: Listing) => void;
  onDelete: (listing: Listing) => void;
}

function ListingRow({ listing, busy, onOffShelf, onRelist, onDelete }: ListingRowProps) {
  const status = listing.status;
  const editable = EDITABLE_STATUSES.has(status);
  const canOff = status === 'active' || status === 'pending';
  const canRelist = status === 'off_shelf' || status === 'rejected';
  const canDelete = status === 'draft' || status === 'rejected' || status === 'off_shelf';
  const rowBusy = busy?.id === listing.id;
  const anyBusy = busy !== null;
  const hint = statusHint(listing);

  return (
    <article className="card overflow-hidden p-3.5 sm:p-4" aria-busy={rowBusy || undefined}>
      <div className="flex gap-3.5 sm:gap-5">
        <Link
          to={`/item/${listing.id}`}
          aria-label={`查看 ${listing.title}`}
          className="group block h-[98px] w-[98px] shrink-0 overflow-hidden rounded-[16px] bg-[#e9e1d4] sm:h-[128px] sm:w-[172px] sm:rounded-[18px]"
        >
          <img
            src={listing.images[0] || '/images/placeholder.svg'}
            alt={listing.title}
            loading="lazy"
            onError={fallbackToPlaceholder}
            className="h-full w-full object-cover transition-transform duration-500 ease-out group-hover:scale-[1.04]"
          />
        </Link>

        <div className="flex min-w-0 flex-1 flex-col">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[10.5px] text-muted">
            <ListingStatusBadge status={status} />
            <span className="font-medium text-crimson-700/85">{listing.category?.name}</span>
            <span className="h-2.5 w-px bg-line-strong" />
            <span className="inline-flex items-center gap-1">
              <MapPin size={11} aria-hidden /> {listing.campus}
            </span>
            <span className="hidden h-2.5 w-px bg-line-strong sm:inline" />
            <span title={formatDateTime(listing.updatedAt)}>更新于 {timeAgo(listing.updatedAt)}</span>
          </div>

          <Link to={`/item/${listing.id}`} className="mt-1.5 block">
            <h3 className="clamp-2 font-serif text-[16.5px] font-bold leading-[1.5] text-ink transition-colors hover:text-crimson-700 sm:text-[19px]">
              {listing.title}
            </h3>
          </Link>

          <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1.5">
            <Points value={listing.pricePoints} originalPrice={listing.originalPrice} size="sm" />
            <span className="inline-flex items-center gap-1 text-[11px] text-muted" title="浏览量">
              <Eye size={12} aria-hidden /> {formatCompact(listing.viewCount)}
            </span>
            <span className="inline-flex items-center gap-1 text-[11px] text-muted" title="收藏数">
              <Heart size={12} aria-hidden /> {formatCompact(listing.favoriteCount)}
            </span>
          </div>
        </div>
      </div>

      {status === 'rejected' && listing.rejectReason ? (
        <div className="mt-3 flex items-start gap-2 rounded-[14px] border border-crimson-100 bg-crimson-50/75 px-3 py-2.5 text-[12px] leading-relaxed text-crimson-700">
          <CircleAlert size={14} className="mt-0.5 shrink-0" aria-hidden />
          <p>
            <span className="font-semibold">未通过原因：</span>
            {listing.rejectReason}
          </p>
        </div>
      ) : null}

      {hint ? <p className="mt-2.5 text-[11px] leading-relaxed text-muted">{hint}</p> : null}

      <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line/70 pt-3">
        {editable ? (
          <Link
            to={`/publish/${listing.id}/edit`}
            className={`btn btn-sm min-h-10 ${status === 'rejected' ? 'btn-primary' : 'btn-secondary'}`}
          >
            <Pencil size={13} aria-hidden /> {status === 'rejected' ? '修改后重提' : '编辑'}
          </Link>
        ) : null}

        {canRelist ? (
          <Button
            variant={status === 'off_shelf' ? 'primary' : 'secondary'}
            size="sm"
            className="min-h-10"
            icon={<RotateCcw size={13} />}
            loading={rowBusy && busy?.action === 'relist'}
            disabled={anyBusy}
            onClick={() => onRelist(listing)}
          >
            {status === 'off_shelf' ? '重新上架' : '重新提交审核'}
          </Button>
        ) : null}

        {canOff ? (
          <Button
            variant="secondary"
            size="sm"
            className="min-h-10"
            icon={<Archive size={13} />}
            loading={rowBusy && busy?.action === 'off'}
            disabled={anyBusy}
            onClick={() => onOffShelf(listing)}
          >
            下架
          </Button>
        ) : null}

        {canDelete ? (
          <Button
            variant="soft"
            size="sm"
            className="min-h-10"
            icon={<Trash2 size={13} />}
            disabled={anyBusy}
            onClick={() => onDelete(listing)}
          >
            删除
          </Button>
        ) : null}

        <Link to={`/item/${listing.id}`} className="btn btn-ghost btn-sm ml-auto min-h-10 text-ink-soft">
          查看详情 <ArrowUpRight size={13} aria-hidden />
        </Link>
      </div>
    </article>
  );
}

export default function MyListingsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const rawStatus = searchParams.get('status') ?? 'all';
  const status: StatusTab = VALID_TABS.has(rawStatus) ? (rawStatus as StatusTab) : 'all';

  const [items, setItems] = useState<Listing[]>([]);
  const [counts, setCounts] = useState<Record<string, number> | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [loading, setLoading] = useState(true);
  const [pageError, setPageError] = useState('');
  const [tick, setTick] = useState(0);
  const [busy, setBusy] = useState<{ id: number; action: RowAction } | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Listing | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState('');

  const requestRef = useRef(0);
  const loadedRef = useRef(false);

  const refreshList = useCallback(async (target: StatusTab, mode: 'initial' | 'refresh') => {
    const requestId = ++requestRef.current;
    if (mode === 'initial') {
      setLoading(true);
      setPageError('');
    }
    try {
      const res = await api<MyListingsResponse>('/me/listings', {
        query: target === 'all' ? undefined : { status: target },
      });
      if (requestId !== requestRef.current) return;
      setItems(Array.isArray(res.items) ? res.items : []);
      setCounts(res.counts ?? {});
      setLoaded(true);
      loadedRef.current = true;
      setPageError('');
    } catch (err) {
      if (requestId !== requestRef.current) return;
      const message = errorMessage(err);
      if (mode === 'initial' || !loadedRef.current) setPageError(message);
      else toast.error(message);
    } finally {
      if (requestId === requestRef.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshList(status, 'initial');
    return () => {
      requestRef.current += 1;
    };
  }, [status, tick, refreshList]);

  const retry = () => setTick((value) => value + 1);

  function changeTab(next: string) {
    if (next === status) return;
    if (next === 'all') setSearchParams({}, { replace: true });
    else setSearchParams({ status: next }, { replace: true });
  }

  async function handleOffShelf(listing: Listing) {
    if (busy) return;
    setBusy({ id: listing.id, action: 'off' });
    try {
      await api<{ listing: Listing }>(`/listings/${listing.id}/off-shelf`, { method: 'POST' });
      toast.success('已下架，这件好物暂时告别了橱窗');
      await refreshList(status, 'refresh');
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setBusy(null);
    }
  }

  async function handleRelist(listing: Listing) {
    if (busy) return;
    setBusy({ id: listing.id, action: 'relist' });
    try {
      await api<{ listing: Listing }>(`/listings/${listing.id}/relist`, { method: 'POST' });
      toast.success('已重新提交审核，请等待管理员通过');
      await refreshList(status, 'refresh');
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setBusy(null);
    }
  }

  function openDelete(listing: Listing) {
    setDeleteError('');
    setDeleteTarget(listing);
  }

  const closeDelete = useCallback(() => {
    setDeleteTarget(null);
    setDeleteError('');
  }, []);

  async function handleDelete() {
    if (!deleteTarget || deleting) return;
    const target = deleteTarget;
    setDeleting(true);
    setDeleteError('');
    try {
      await api<{ ok: boolean }>(`/listings/${target.id}`, { method: 'DELETE' });
      toast.success('已删除这件闲置');
      setDeleteTarget(null);
      await refreshList(status, 'refresh');
    } catch (err) {
      const message = errorMessage(err);
      setDeleteError(message);
      toast.error(message);
    } finally {
      setDeleting(false);
    }
  }

  const tabItems = STATUS_TABS.map((tab) => ({
    value: tab.value,
    label: tab.label,
    count: tab.value === 'all' ? counts?.all ?? 0 : counts?.[tab.value] ?? 0,
  }));
  const currentLabel = STATUS_TABS.find((tab) => tab.value === status)?.label ?? '全部';
  const showInitialSkeleton = !loaded && loading;

  return (
    <div>
      <MePageHeading
        eyebrow="MY LISTINGS · 我的发布"
        title="我的发布"
        description="管理你在拾集发布的每一件好物：修改信息、下架休息，或重新提交审核。"
        action={
          <Link to="/publish" className="btn btn-primary min-h-10">
            <Plus size={15} aria-hidden /> 发布新闲置
          </Link>
        }
      />

      <div className="mt-5">
        {showInitialSkeleton ? (
          <TabsSkeleton />
        ) : (
          <div className="flex flex-col gap-2.5">
            <Tabs items={tabItems} value={status} onChange={changeTab} className="w-fit max-w-full" />
            <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted">
              <span>
                共{' '}
                <span className="font-semibold tabular-nums text-ink-soft">{counts?.[status] ?? 0}</span> 件
                {status === 'all' ? '好物' : `「${currentLabel}」好物`}
              </span>
              <span className="inline-flex items-center gap-1">
                <Clock size={12} aria-hidden /> 按最近更新排序
              </span>
            </div>
          </div>
        )}
      </div>

      <div className="mt-4">
        {showInitialSkeleton || (loading && loaded) ? (
          <ListSkeleton />
        ) : pageError && !loaded ? (
          <EmptyState
            icon={<CircleAlert size={24} aria-hidden />}
            title="没能加载你的发布"
            description={pageError}
            action={
              <Button variant="primary" icon={<RefreshCw size={15} />} onClick={retry} className="min-h-10">
                重新加载
              </Button>
            }
          />
        ) : items.length === 0 ? (
          <ListEmpty status={status} onShowAll={() => changeTab('all')} />
        ) : (
          <div className="space-y-3">
            {items.map((listing) => (
              <ListingRow
                key={listing.id}
                listing={listing}
                busy={busy}
                onOffShelf={(target) => void handleOffShelf(target)}
                onRelist={(target) => void handleRelist(target)}
                onDelete={openDelete}
              />
            ))}
          </div>
        )}
      </div>

      <ConfirmDialog
        open={deleteTarget !== null}
        title="删除这件闲置？"
        description="删除后，商品图片与收藏记录会一并移除，且无法恢复。"
        confirmLabel="确认删除"
        cancelLabel="再想想"
        tone="danger"
        loading={deleting}
        error={deleteError}
        onConfirm={() => void handleDelete()}
        onClose={closeDelete}
      >
        {deleteTarget ? (
          <div className="flex items-center gap-3 rounded-2xl border border-line bg-cream/55 p-2.5">
            <img
              src={deleteTarget.images[0] || '/images/placeholder.svg'}
              alt=""
              onError={fallbackToPlaceholder}
              className="h-12 w-12 shrink-0 rounded-[11px] object-cover"
            />
            <div className="min-w-0">
              <p className="clamp-1 text-[13px] font-medium text-ink">{deleteTarget.title}</p>
              <p className="mt-0.5 text-[10.5px] text-muted">
                当前状态：{LISTING_STATUS_LABELS[deleteTarget.status]} · 已有订单记录的商品不能删除
              </p>
            </div>
          </div>
        ) : null}
      </ConfirmDialog>
    </div>
  );
}
