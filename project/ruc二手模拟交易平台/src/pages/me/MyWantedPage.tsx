import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  ArrowRight,
  CircleAlert,
  CircleCheck,
  CircleX,
  Clock,
  MapPin,
  Megaphone,
  Pencil,
  Plus,
  RefreshCw,
  RotateCcw,
  Trash2,
} from 'lucide-react';
import { toast } from 'sonner';
import { WANTED_STATUSES, WANTED_STATUS_LABELS } from '@shared/constants';
import type { WantedStatus } from '@shared/constants';
import type { Category, MetaResponse, WantedPost } from '@shared/types';
import { ConfirmDialog } from '@/components/account/ConfirmDialog';
import { MePageHeading } from '@/components/account/PageHeading';
import { WantedModal } from '@/components/account/WantedModal';
import { wantedBudgetText } from '@/components/account/utils';
import { Button, EmptyState, PointCoin, Skeleton, Tabs, WantedStatusBadge } from '@/components/ui';
import { api, errorMessage } from '@/lib/api';
import { cn } from '@/lib/cn';
import { formatDate, formatDateTime, timeAgo } from '@/lib/format';

type WantedFilter = 'all' | WantedStatus;
type WantedAction = 'fulfill' | 'reopen' | 'close';
type WantedModalState = { mode: 'create' | 'edit'; item: WantedPost | null };

function WantedListSkeleton() {
  return (
    <div aria-hidden>
      <div className="flex gap-1.5 overflow-hidden">
        {[56, 68, 68, 68].map((_, index) => (
          <Skeleton key={index} className="h-9 w-[68px] shrink-0 rounded-full" />
        ))}
      </div>
      <div className="mt-5 space-y-3.5">
        {[0, 1].map((index) => (
          <div key={index} className="card p-5 sm:p-6">
            <div className="flex items-center justify-between gap-3">
              <Skeleton className="h-6 w-40 rounded-full" />
              <Skeleton className="h-3 w-24" />
            </div>
            <Skeleton className="mt-4 h-6 w-3/5" />
            <Skeleton className="mt-3 h-4 w-full" />
            <Skeleton className="mt-2 h-4 w-4/5" />
            <div className="mt-5 flex items-center justify-between gap-3 border-t border-line/70 pt-3.5">
              <Skeleton className="h-5 w-32" />
              <Skeleton className="h-9 w-52 rounded-full" />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

interface WantedCardProps {
  item: WantedPost;
  busy: { id: number; action: WantedAction } | null;
  onStatus: (item: WantedPost, next: WantedStatus, action: WantedAction) => void;
  onEdit: (item: WantedPost) => void;
  onDelete: (item: WantedPost) => void;
}

function WantedCard({ item, busy, onStatus, onEdit, onDelete }: WantedCardProps) {
  const anyBusy = busy !== null;
  const rowBusy = busy?.id === item.id;
  const accent =
    item.status === 'open' ? 'bg-crimson-600' : item.status === 'fulfilled' ? 'bg-sage' : 'bg-line-strong';

  return (
    <article className="card relative overflow-hidden p-5 sm:p-6" aria-busy={rowBusy || undefined}>
      <span aria-hidden className={cn('absolute left-0 top-6 h-10 w-[3px] rounded-full', accent)} />

      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-2">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
          <WantedStatusBadge status={item.status} />
          <span className="inline-flex items-center rounded-full border border-line bg-cream/60 px-2.5 py-1 text-[10.5px] font-medium text-ink-soft">
            {item.category?.name ?? '其他'}
          </span>
          {item.campus ? (
            <span className="inline-flex items-center gap-1 text-[11px] text-muted">
              <MapPin size={12} aria-hidden /> {item.campus}
            </span>
          ) : (
            <span className="text-[11px] text-muted">不限校区</span>
          )}
        </div>
        <span className="text-[10.5px] text-muted" title={formatDateTime(item.createdAt)}>
          发布于 {formatDate(item.createdAt, 'YYYY年M月D日')}
        </span>
      </div>

      <h3 className="mt-3 font-serif text-[20px] font-bold leading-snug tracking-tight text-ink sm:text-[22px]">
        {item.title}
      </h3>
      {item.description ? (
        <p className="mt-2 max-w-3xl whitespace-pre-line text-[12.5px] leading-[1.85] text-ink-soft/80">
          {item.description}
        </p>
      ) : (
        <p className="mt-2 text-[12px] text-muted/70">未填写补充说明</p>
      )}

      <div className="mt-4 flex flex-wrap items-center justify-between gap-x-4 gap-y-3 border-t border-line/70 pt-3.5">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[11.5px]">
          <span className="inline-flex items-center gap-1.5 font-serif text-[15px] font-bold text-crimson-700">
            <PointCoin className="text-[15px]" />
            {wantedBudgetText(item.budgetMin, item.budgetMax)}
          </span>
          <span className="inline-flex items-center gap-1 text-muted" title={formatDateTime(item.updatedAt)}>
            <Clock size={12} aria-hidden /> 更新于 {timeAgo(item.updatedAt)}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {item.status === 'open' ? (
            <>
              <Button
                variant="success"
                size="sm"
                className="min-h-10"
                icon={<CircleCheck size={14} />}
                loading={rowBusy && busy?.action === 'fulfill'}
                disabled={anyBusy}
                onClick={() => onStatus(item, 'fulfilled', 'fulfill')}
              >
                标记已收到
              </Button>
              <Button
                variant="secondary"
                size="sm"
                className="min-h-10"
                icon={<Pencil size={13} />}
                disabled={anyBusy}
                onClick={() => onEdit(item)}
              >
                编辑
              </Button>
              <Button
                variant="ghost"
                size="sm"
                className="min-h-10"
                icon={<CircleX size={14} />}
                loading={rowBusy && busy?.action === 'close'}
                disabled={anyBusy}
                onClick={() => onStatus(item, 'closed', 'close')}
              >
                关闭
              </Button>
            </>
          ) : (
            <Button
              variant="secondary"
              size="sm"
              className="min-h-10"
              icon={<RotateCcw size={13} />}
              loading={rowBusy && busy?.action === 'reopen'}
              disabled={anyBusy}
              onClick={() => onStatus(item, 'open', 'reopen')}
            >
              重新开启
            </Button>
          )}
          <Button
            variant="soft"
            size="sm"
            className="min-h-10"
            icon={<Trash2 size={13} />}
            disabled={anyBusy}
            onClick={() => onDelete(item)}
          >
            删除
          </Button>
        </div>
      </div>
    </article>
  );
}

export default function MyWantedPage() {
  const [items, setItems] = useState<WantedPost[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [tick, setTick] = useState(0);
  const [filter, setFilter] = useState<WantedFilter>('all');

  const [categories, setCategories] = useState<Category[]>([]);
  const [categoriesLoading, setCategoriesLoading] = useState(true);
  const [categoriesError, setCategoriesError] = useState('');
  const [modal, setModal] = useState<WantedModalState | null>(null);

  const [busy, setBusy] = useState<{ id: number; action: WantedAction } | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<WantedPost | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState('');

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setError('');
    (async () => {
      try {
        const res = await api<{ items: WantedPost[] }>('/me/wanted');
        if (!alive) return;
        setItems(Array.isArray(res.items) ? res.items : []);
      } catch (err) {
        if (!alive) return;
        setError(errorMessage(err));
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
  }, [tick]);

  const loadCategories = useCallback(async () => {
    setCategoriesLoading(true);
    setCategoriesError('');
    try {
      const meta = await api<MetaResponse>('/meta');
      const list = Array.isArray(meta.categories) ? meta.categories : [];
      setCategories(list);
      if (list.length === 0) setCategoriesError('暂时没有可用的求购分类');
    } catch (err) {
      setCategoriesError(errorMessage(err));
    } finally {
      setCategoriesLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadCategories();
  }, [loadCategories]);

  const counts = useMemo(() => {
    const base: Record<WantedStatus, number> = { open: 0, fulfilled: 0, closed: 0 };
    for (const item of items ?? []) base[item.status] += 1;
    return { ...base, all: items?.length ?? 0 };
  }, [items]);

  const filtered = useMemo(
    () => (items ?? []).filter((item) => filter === 'all' || item.status === filter),
    [items, filter],
  );

  const tabItems = [
    { value: 'all', label: '全部', count: counts.all },
    ...WANTED_STATUSES.map((status) => ({
      value: status,
      label: WANTED_STATUS_LABELS[status],
      count: counts[status],
    })),
  ];

  const openCreate = () => {
    if (categoriesError || (!categoriesLoading && categories.length === 0)) void loadCategories();
    setModal({ mode: 'create', item: null });
  };
  const closeModal = useCallback(() => setModal(null), []);

  const handleSaved = useCallback((saved: WantedPost, mode: 'create' | 'edit') => {
    setItems((prev) => {
      const list = prev ?? [];
      return mode === 'create' ? [saved, ...list] : list.map((item) => (item.id === saved.id ? saved : item));
    });
    if (mode === 'create') setFilter('all');
    setModal(null);
  }, []);

  async function updateStatus(item: WantedPost, next: WantedStatus, action: WantedAction) {
    if (busy) return;
    setBusy({ id: item.id, action });
    try {
      const res = await api<{ wanted: WantedPost }>(`/wanted/${item.id}`, {
        method: 'PATCH',
        body: { status: next },
      });
      setItems((prev) => (prev ? prev.map((entry) => (entry.id === item.id ? res.wanted : entry)) : prev));
      toast.success(
        action === 'fulfill'
          ? '已标记为「已收到」，恭喜找到心仪好物'
          : action === 'reopen'
            ? '求购已重新开启，会再次展示在求购墙'
            : '求购已关闭，不再展示在求购墙',
      );
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setBusy(null);
    }
  }

  function openDelete(item: WantedPost) {
    setDeleteError('');
    setDeleteTarget(item);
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
      await api<{ ok: boolean }>(`/wanted/${target.id}`, { method: 'DELETE' });
      toast.success('求购已删除');
      setItems((prev) => (prev ? prev.filter((item) => item.id !== target.id) : prev));
      setDeleteTarget(null);
    } catch (err) {
      const message = errorMessage(err);
      setDeleteError(message);
      toast.error(message);
    } finally {
      setDeleting(false);
    }
  }

  const retry = () => setTick((value) => value + 1);
  const showInitialSkeleton = loading && items === null;
  const filterLabel = filter === 'all' ? '' : WANTED_STATUS_LABELS[filter];

  return (
    <div>
      <MePageHeading
        eyebrow="MY WANTED · 求购清单"
        title="我的求购"
        description="写下想找的好物，收到后记得标记；也可以随时重新开启、关闭或删除。"
        action={
          <>
            <Link to="/wanted" className="btn btn-secondary min-h-10">
              去求购墙 <ArrowRight size={14} aria-hidden />
            </Link>
            <Button variant="primary" className="min-h-10" icon={<Plus size={15} />} onClick={openCreate}>
              发布求购
            </Button>
          </>
        }
      />

      <div className="mt-5">
        {showInitialSkeleton ? (
          <WantedListSkeleton />
        ) : error && items === null ? (
          <EmptyState
            icon={<CircleAlert size={24} aria-hidden />}
            title="没能加载你的求购"
            description={error}
            action={
              <Button variant="primary" icon={<RefreshCw size={15} />} onClick={retry} className="min-h-10">
                重新加载
              </Button>
            }
          />
        ) : (
          <>
            <div className="flex flex-col gap-2.5">
              <Tabs
                items={tabItems}
                value={filter}
                onChange={(value) => setFilter(value as WantedFilter)}
                className="w-fit max-w-full"
              />
              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted">
                <span>
                  共 <span className="font-semibold tabular-nums text-ink-soft">{counts.all}</span> 条求购
                  {filter !== 'all' ? ` · 当前「${filterLabel}」${filtered.length} 条` : ''}
                </span>
                <span>仅「求购中」的求购会展示在求购墙</span>
              </div>
            </div>

            <div className="mt-4">
              {filtered.length === 0 ? (
                counts.all === 0 ? (
                  <EmptyState
                    icon={<Megaphone size={24} aria-hidden />}
                    title="还没有发出求购"
                    description="找不到心仪的好物？写下你想要的，让刚好有闲置的同学来找你。"
                    action={
                      <div className="flex flex-wrap items-center justify-center gap-2">
                        <Button variant="primary" icon={<Plus size={15} />} onClick={openCreate} className="min-h-10">
                          发布求购
                        </Button>
                        <Link to="/wanted" className="btn btn-secondary min-h-10">
                          去求购墙看看
                        </Link>
                      </div>
                    }
                  />
                ) : (
                  <EmptyState
                    icon={<Megaphone size={24} aria-hidden />}
                    title={`没有「${filterLabel}」的求购`}
                    description="可以切换筛选看看其他状态，或者再发布一条新的求购。"
                    action={
                      <div className="flex flex-wrap items-center justify-center gap-2">
                        <Button variant="secondary" onClick={() => setFilter('all')} className="min-h-10">
                          查看全部
                        </Button>
                        <Button variant="primary" icon={<Plus size={15} />} onClick={openCreate} className="min-h-10">
                          发布求购
                        </Button>
                      </div>
                    }
                  />
                )
              ) : (
                <div className="space-y-3.5">
                  {filtered.map((item) => (
                    <WantedCard
                      key={item.id}
                      item={item}
                      busy={busy}
                      onStatus={(target, next, action) => void updateStatus(target, next, action)}
                      onEdit={(target) => setModal({ mode: 'edit', item: target })}
                      onDelete={openDelete}
                    />
                  ))}
                </div>
              )}
            </div>
          </>
        )}
      </div>

      {modal ? (
        <WantedModal
          key={modal.mode === 'edit' && modal.item ? `edit-${modal.item.id}` : 'create'}
          wanted={modal.item}
          categories={categories}
          categoriesLoading={categoriesLoading}
          categoriesError={categoriesError}
          onRetryCategories={() => void loadCategories()}
          onClose={closeModal}
          onSaved={handleSaved}
        />
      ) : null}

      <ConfirmDialog
        open={deleteTarget !== null}
        title="删除这条求购？"
        description="删除后，它会从求购墙和你的求购清单中一并消失，且无法恢复。"
        confirmLabel="确认删除"
        cancelLabel="再想想"
        tone="danger"
        loading={deleting}
        error={deleteError}
        onConfirm={() => void handleDelete()}
        onClose={closeDelete}
      >
        {deleteTarget ? (
          <div className="rounded-2xl border border-line bg-cream/55 px-3.5 py-3">
            <div className="flex flex-wrap items-center gap-2">
              <WantedStatusBadge status={deleteTarget.status} />
              <span className="text-[10.5px] text-muted">
                {deleteTarget.category?.name} · {deleteTarget.campus || '不限校区'}
              </span>
            </div>
            <p className="mt-1.5 font-serif text-[15px] font-bold text-ink">{deleteTarget.title}</p>
            <p className="mt-1 text-[11.5px] text-crimson-700">
              {wantedBudgetText(deleteTarget.budgetMin, deleteTarget.budgetMax)}
            </p>
          </div>
        ) : null}
      </ConfirmDialog>
    </div>
  );
}
