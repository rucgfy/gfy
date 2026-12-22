import { useCallback, useEffect, useState } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import {
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  CircleAlert,
  Coins,
  MapPin,
  Plus,
  RefreshCw,
  RotateCcw,
  Sparkles,
  Trash2,
} from 'lucide-react';
import { toast } from 'sonner';
import { CAMPUSES, WANTED_STATUSES, type WantedStatus } from '@shared/constants';
import type { Category, MetaResponse, WantedPost } from '@shared/types';
import { Button, EmptyState, Modal, Skeleton, Tabs } from '@/components/ui';
import { api, errorMessage } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { cn } from '@/lib/cn';
import { FALLBACK_CATEGORIES, resolveCategoryIcon, wantedBudgetLong } from '@/components/storefront/catalog';
import { Pagination } from '@/components/storefront/pagination';
import { WantedCard } from '@/components/storefront/wanted-card';
import { WantedFormModal } from '@/components/storefront/wanted-form-modal';
import { useDocumentTitle } from '@/components/storefront/use-document-title';

const PAGE_SIZE = 12;

interface WantedListResponse {
  items: WantedPost[];
  total: number;
  page: number;
  pageSize: number;
  hasMore: boolean;
}

type WantedTab = 'open' | 'fulfilled' | 'closed' | 'all';

const TABS: { value: WantedTab; label: string }[] = [
  { value: 'open', label: '求购中' },
  { value: 'fulfilled', label: '已收到' },
  { value: 'closed', label: '已关闭' },
  { value: 'all', label: '全部' },
];

function WantedCardSkeleton() {
  return (
    <div className="rounded-[26px] border border-line/70 bg-card/70 p-6" aria-hidden>
      <div className="flex gap-2">
        <Skeleton className="h-5 w-20 rounded-full" />
        <Skeleton className="h-5 w-14 rounded-full" />
        <Skeleton className="h-5 w-16 rounded-full" />
      </div>
      <Skeleton className="mt-5 h-7 w-4/5" />
      <Skeleton className="mt-3 h-4 w-full" />
      <Skeleton className="mt-2 h-4 w-2/3" />
      <div className="mt-5 flex gap-2">
        <Skeleton className="h-7 w-28 rounded-full" />
        <Skeleton className="h-7 w-24 rounded-full" />
      </div>
      <div className="mt-5 flex items-center gap-2 border-t border-line/70 pt-4">
        <Skeleton className="h-8 w-8 rounded-full" />
        <Skeleton className="h-4 w-28" />
      </div>
    </div>
  );
}

export default function WantedPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const { user } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  const [meta, setMeta] = useState<MetaResponse | null>(null);
  const [posts, setPosts] = useState<WantedPost[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [reloadKey, setReloadKey] = useState(0);

  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<WantedPost | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [deleting, setDeleting] = useState<WantedPost | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);

  const rawStatus = searchParams.get('status') || 'open';
  const status: WantedTab = (WANTED_STATUSES as readonly string[]).includes(rawStatus) || rawStatus === 'all'
    ? (rawStatus as WantedTab)
    : 'open';
  const category = searchParams.get('category') ?? '';
  const campus = searchParams.get('campus') ?? '';
  const page = Math.max(1, Number.parseInt(searchParams.get('page') ?? '1', 10) || 1);
  const queryKey = searchParams.toString();

  useDocumentTitle('求购墙');

  const categories: Category[] = meta?.categories?.length ? meta.categories : FALLBACK_CATEGORIES;
  const campuses = meta?.campuses?.length ? meta.campuses : [...CAMPUSES];

  const updateParams = useCallback(
    (patch: Record<string, string | null | undefined>, options?: { resetPage?: boolean; replace?: boolean }) => {
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          Object.entries(patch).forEach(([key, value]) => {
            if (value === null || value === undefined || value === '') next.delete(key);
            else next.set(key, value);
          });
          if (options?.resetPage) next.delete('page');
          return next;
        },
        { replace: options?.replace },
      );
    },
    [setSearchParams],
  );

  useEffect(() => {
    let alive = true;
    api<MetaResponse>('/meta')
      .then((res) => {
        if (alive) setMeta(res);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    let alive = true;
    const controller = new AbortController();
    setLoading(true);
    setError('');
    api<WantedListResponse>('/wanted', {
      query: {
        status,
        category: category || undefined,
        campus: campus || undefined,
        page,
        pageSize: PAGE_SIZE,
      },
      signal: controller.signal,
    })
      .then((res) => {
        if (!alive) return;
        setPosts(res.items ?? []);
        const count = res.total ?? 0;
        setTotal(count);
        const lastPage = Math.max(1, Math.ceil(count / (res.pageSize || PAGE_SIZE)));
        if (count > 0 && page > lastPage) {
          updateParams({ page: lastPage > 1 ? String(lastPage) : null }, { replace: true });
        }
      })
      .catch((err) => {
        if (!alive) return;
        setError(errorMessage(err));
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
      controller.abort();
    };
  }, [queryKey, reloadKey, updateParams, status, category, campus, page]);

  function openCreate() {
    if (!user) {
      toast('登录后即可发布求购');
      navigate(`/login?redirect=${encodeURIComponent('/wanted')}`);
      return;
    }
    setEditing(null);
    setFormOpen(true);
  }

  function openEdit(post: WantedPost) {
    setEditing(post);
    setFormOpen(true);
  }

  function handleSaved(_wanted: WantedPost, isEdit: boolean) {
    setFormOpen(false);
    setEditing(null);
    if (!isEdit) {
      if (status !== 'open' && status !== 'all') {
        updateParams({ status: null, page: null }, { resetPage: true });
      } else if (page > 1) {
        updateParams({ page: null });
      }
    }
    setReloadKey((k) => k + 1);
  }

  async function handleStatusChange(post: WantedPost, next: WantedStatus) {
    if (busyId !== null) return;
    if (!user) {
      toast('登录后即可管理自己的求购');
      navigate(`/login?redirect=${encodeURIComponent(location.pathname + location.search)}`);
      return;
    }
    setBusyId(post.id);
    try {
      await api(`/wanted/${post.id}`, { method: 'PATCH', body: { status: next } });
      toast.success(
        next === 'fulfilled' ? '已标记为「已收到」，恭喜完成求购' : next === 'closed' ? '求购已关闭' : '求购已重新开启',
      );
      setReloadKey((k) => k + 1);
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setBusyId(null);
    }
  }

  async function confirmDelete() {
    if (!deleting || deleteBusy) return;
    setDeleteBusy(true);
    try {
      await api(`/wanted/${deleting.id}`, { method: 'DELETE' });
      toast.success('求购已删除');
      setDeleting(null);
      setReloadKey((k) => k + 1);
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setDeleteBusy(false);
    }
  }

  function goToPage(next: number) {
    const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
    const target = Math.min(Math.max(1, next), totalPages);
    if (target === page) return;
    updateParams({ page: target <= 1 ? null : String(target) });
    window.requestAnimationFrame(() => {
      document.getElementById('wanted-list')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
  }

  const hasFilter = Boolean(category || campus);
  const activeCategoryName = categories.find((cat) => cat.slug === category)?.name;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const emptyTitle = hasFilter
    ? '这些条件下，还没有人发出求购'
    : status === 'fulfilled'
      ? '还没有「已收到」的求购'
      : status === 'closed'
        ? '还没有关闭的求购'
        : status === 'all'
          ? '求购墙还是空的'
          : '求购墙还是空的，来做第一个许愿的人吧';
  const emptyDescription = hasFilter
    ? '换个分类或校区看看，或者直接发布一条属于你的求购，让好物来找你。'
    : '没找到想要的东西？写下你正在寻找的好物、预算和校区，让刚好拥有它的人主动来找你。';

  return (
    <div className="pb-14 pt-5 sm:pb-16 sm:pt-7">
      <div className="shell">
        <nav aria-label="面包屑" className="flex items-center gap-1.5 text-[11.5px] text-muted">
          <Link to="/" className="rounded transition hover:text-crimson-700">
            首页
          </Link>
          <span className="text-line-strong" aria-hidden>
            /
          </span>
          <span className="text-ink-soft">求购墙</span>
        </nav>

        {/* hero */}
        <section className="relative mt-5 overflow-hidden rounded-[28px] border border-line/80 bg-[#f8f2e7] shadow-[0_34px_80px_-60px_rgba(62,39,23,.6)] sm:rounded-[34px]">
          <div aria-hidden className="pointer-events-none absolute inset-0">
            <div className="absolute -left-24 -top-24 h-[420px] w-[420px] rounded-full bg-[radial-gradient(circle,rgba(155,28,44,.10),transparent_66%)]" />
            <div className="absolute -bottom-32 -right-20 h-[420px] w-[420px] rounded-full bg-[radial-gradient(circle,rgba(174,133,71,.22),transparent_66%)]" />
            <div
              className="absolute inset-0 opacity-50"
              style={{
                backgroundImage: 'radial-gradient(rgba(82,56,31,.16) .6px, transparent .6px)',
                backgroundSize: '18px 18px',
              }}
            />
          </div>
          <div className="relative grid grid-cols-1 gap-8 px-6 py-9 sm:px-10 sm:py-12 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,0.8fr)] lg:items-center lg:px-14">
            <div className="min-w-0">
              <div className="eyebrow">WANTED · 求购墙</div>
              <h1 className="mt-4 font-serif text-[31px] font-bold leading-[1.24] tracking-tight text-ink sm:text-[42px] lg:text-[46px]">
                没找到想要的？
                <br />
                <span className="text-crimson-700">发个求购，让好物来找你。</span>
              </h1>
              <p className="mt-4 max-w-xl text-[13px] leading-[1.9] text-ink-soft/80 sm:text-[13.5px]">
                写下你正在找的那件东西和预算。也许某个角落的书架、柜子里，刚好有人愿意把它交给你。
              </p>
              <div className="mt-6 flex flex-wrap items-center gap-3">
                <Button size="lg" onClick={openCreate} icon={<Plus size={18} />}>
                  发布求购
                </Button>
                <Link to="/browse" className="btn btn-secondary btn-lg">
                  先去逛逛 <ArrowRight size={15} />
                </Link>
              </div>
              <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[11px] text-muted">
                <span className="inline-flex items-center gap-1.5">
                  <CheckCircle2 size={12} className="text-sage" aria-hidden /> 发布即展示
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <CheckCircle2 size={12} className="text-sage" aria-hidden /> 随时编辑或标记已收到
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <CheckCircle2 size={12} className="text-sage" aria-hidden /> 只展示真实的校园需求
                </span>
              </div>
            </div>

            {/* decorative wanted notes */}
            <div className="relative hidden h-[250px] lg:block" aria-hidden>
              <div className="absolute right-2 top-1 w-[236px] rotate-[3deg] rounded-[22px] border border-line bg-card p-5 shadow-[0_26px_50px_-30px_rgba(62,39,23,.5)]">
                <div className="flex items-center justify-between">
                  <span className="text-[9px] font-semibold uppercase tracking-[0.22em] text-muted">WANTED NOTE</span>
                  <span className="h-2 w-2 rounded-full bg-crimson-500" />
                </div>
                <p className="mt-4 font-serif text-[23px] font-bold text-ink">寻物启事</p>
                <p className="mt-2 text-[11.5px] leading-[1.9] text-muted">
                  把想要的写下来，
                  <br />
                  让刚好拥有它的人看见。
                </p>
                <div className="mt-4 space-y-2">
                  <div className="h-1.5 w-full rounded-full bg-line" />
                  <div className="h-1.5 w-4/5 rounded-full bg-line" />
                  <div className="h-1.5 w-3/5 rounded-full bg-line" />
                </div>
                <div className="mt-4 flex items-center justify-between">
                  <span className="text-[10px] text-muted">拾集 · 求购墙</span>
                  <Coins size={15} className="text-gold" />
                </div>
                <span className="absolute -bottom-4 -right-3 grid h-16 w-16 rotate-[-12deg] place-items-center rounded-full border-2 border-crimson-600/55 bg-[#fbf5ea]/95 font-serif text-[12px] font-bold tracking-[0.08em] text-crimson-700">
                  待认领
                </span>
              </div>
              <div className="absolute left-0 top-9 w-[152px] -rotate-[6deg] rounded-[20px] border border-line/70 bg-[#f1e8d9] p-4 shadow-[0_18px_36px_-26px_rgba(62,39,23,.5)]">
                <span className="grid h-8 w-8 place-items-center rounded-xl bg-card text-crimson-700">
                  <Coins size={15} />
                </span>
                <p className="mt-3 font-serif text-[14px] font-bold text-ink-soft">预算写清楚</p>
                <p className="mt-1.5 text-[10.5px] leading-[1.8] text-muted">合适的预算，更容易被刚好拥有它的人看见。</p>
              </div>
            </div>
          </div>
        </section>

        {/* toolbar */}
        <div className="mt-8 flex flex-col gap-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <Tabs
              items={TABS.map((tab) => ({ value: tab.value, label: tab.label }))}
              value={status}
              onChange={(value) => updateParams({ status: value === 'open' ? null : value }, { resetPage: true })}
            />
            <div className="flex flex-wrap items-center gap-2.5">
              <div className="relative">
                <label htmlFor="wanted-campus-filter" className="sr-only">
                  按校区筛选
                </label>
                <select
                  id="wanted-campus-filter"
                  value={campus}
                  onChange={(e) => updateParams({ campus: e.target.value || null }, { resetPage: true })}
                  className="h-10 appearance-none rounded-full border border-line bg-card pl-9 pr-8 text-[12px] font-medium text-ink-soft outline-none transition hover:border-line-strong"
                >
                  <option value="">全部校区</option>
                  {campuses.map((item) => (
                    <option key={item} value={item}>
                      {item}
                    </option>
                  ))}
                </select>
                <MapPin size={14} className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-muted" aria-hidden />
                <ChevronDown size={13} className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-muted" aria-hidden />
              </div>
              <span className="text-[11.5px] text-muted">
                共 <b className="font-serif text-[15px] font-bold text-ink tabular-nums">{loading ? '—' : total}</b> 条
              </span>
            </div>
          </div>

          <div className="no-scrollbar -mx-5 flex items-center gap-2 overflow-x-auto px-5 pb-1 sm:mx-0 sm:flex-wrap sm:px-0">
            <button
              type="button"
              aria-pressed={!category}
              onClick={() => updateParams({ category: null }, { resetPage: true })}
              className={cn('chip h-9 shrink-0 px-3.5', !category && 'chip-active')}
            >
              全部分类
            </button>
            {categories.map((cat) => {
              const Icon = resolveCategoryIcon(cat.icon, cat.slug);
              const active = category === cat.slug;
              return (
                <button
                  key={cat.id}
                  type="button"
                  aria-pressed={active}
                  onClick={() => updateParams({ category: active ? null : cat.slug }, { resetPage: true })}
                  className={cn('chip h-9 shrink-0 gap-1.5 px-3.5', active && 'chip-active')}
                >
                  <Icon size={13} strokeWidth={1.8} aria-hidden />
                  {cat.name}
                </button>
              );
            })}
            {hasFilter ? (
              <button
                type="button"
                onClick={() => updateParams({ category: null, campus: null }, { resetPage: true })}
                className="ml-1 inline-flex h-9 shrink-0 items-center gap-1 rounded-full px-3 text-[11.5px] font-medium text-muted transition hover:text-crimson-700"
              >
                <RotateCcw size={12} aria-hidden /> 清除筛选
              </button>
            ) : null}
          </div>

          {hasFilter ? (
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[11px] text-muted">已选条件</span>
              {category ? (
                <button
                  type="button"
                  onClick={() => updateParams({ category: null }, { resetPage: true })}
                  className="inline-flex h-8 items-center gap-1.5 rounded-full border border-crimson-100 bg-crimson-50/80 pl-3 pr-2 text-[11.5px] font-medium text-crimson-800 transition hover:bg-crimson-100"
                >
                  分类 · {activeCategoryName ?? category}
                  <span aria-hidden>×</span>
                </button>
              ) : null}
              {campus ? (
                <button
                  type="button"
                  onClick={() => updateParams({ campus: null }, { resetPage: true })}
                  className="inline-flex h-8 items-center gap-1.5 rounded-full border border-crimson-100 bg-crimson-50/80 pl-3 pr-2 text-[11.5px] font-medium text-crimson-800 transition hover:bg-crimson-100"
                >
                  校区 · {campus}
                  <span aria-hidden>×</span>
                </button>
              ) : null}
            </div>
          ) : null}
        </div>

        {/* list */}
        <div id="wanted-list" className="mt-6 scroll-mt-24">
          {loading ? (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:gap-5">
              {Array.from({ length: 4 }).map((_, i) => (
                <WantedCardSkeleton key={i} />
              ))}
            </div>
          ) : error ? (
            <div className="flex flex-col items-center justify-center rounded-[26px] border border-dashed border-line-strong bg-cream/45 px-6 py-14 text-center sm:py-16">
              <div className="mb-4 grid h-16 w-16 place-items-center rounded-[22px] bg-crimson-50 text-crimson-700">
                <CircleAlert size={26} strokeWidth={1.7} aria-hidden />
              </div>
              <h3 className="font-serif text-[21px] font-bold text-ink">求购墙暂时没有加载出来</h3>
              <p className="mt-2 max-w-md text-[13px] leading-relaxed text-muted">{error || '网络好像开了个小差，请稍后再试。'}</p>
              <Button className="mt-5" onClick={() => setReloadKey((k) => k + 1)} icon={<RefreshCw size={14} />}>
                重新加载
              </Button>
            </div>
          ) : posts.length === 0 ? (
            <EmptyState
              icon={<Sparkles size={24} />}
              title={emptyTitle}
              description={emptyDescription}
              className="py-14 sm:py-16"
              action={
                <div className="flex flex-wrap items-center justify-center gap-2.5">
                  {hasFilter ? (
                    <Button
                      variant="secondary"
                      onClick={() => updateParams({ category: null, campus: null }, { resetPage: true })}
                      icon={<RotateCcw size={14} />}
                    >
                      清除筛选
                    </Button>
                  ) : null}
                  <Button onClick={openCreate} icon={<Plus size={15} />}>
                    发布求购
                  </Button>
                </div>
              }
            />
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:gap-5">
              {posts.map((post, i) => (
                <WantedCard
                  key={post.id}
                  post={post}
                  index={(page - 1) * PAGE_SIZE + i + 1}
                  isOwn={Boolean(user && user.id === post.userId)}
                  busy={busyId === post.id}
                  onEdit={openEdit}
                  onStatus={(target, next) => void handleStatusChange(target, next)}
                  onDelete={(target) => setDeleting(target)}
                />
              ))}
            </div>
          )}

          {!loading && !error && posts.length > 0 ? (
            <Pagination page={page} totalPages={totalPages} onChange={goToPage} />
          ) : null}
        </div>

        <p className="mt-8 text-center text-[11px] leading-relaxed text-muted">
          求购信息由同学自行发布。请保持友善沟通，不要发布违禁物品或虚假需求。
        </p>
      </div>

      <WantedFormModal
        open={formOpen}
        onClose={() => {
          setFormOpen(false);
          setEditing(null);
        }}
        categories={categories}
        campuses={campuses}
        editing={editing}
        onSaved={handleSaved}
      />

      <Modal
        open={Boolean(deleting)}
        onClose={deleteBusy ? () => undefined : () => setDeleting(null)}
        title="删除这条求购？"
        description="删除后将无法恢复，其他同学也不会再看到这条求购。"
        size="sm"
        footer={
          <>
            <Button variant="ghost" onClick={() => setDeleting(null)} disabled={deleteBusy}>
              再想想
            </Button>
            <Button
              variant="danger"
              onClick={() => void confirmDelete()}
              loading={deleteBusy}
              icon={<Trash2 size={14} />}
            >
              确认删除
            </Button>
          </>
        }
      >
        {deleting ? (
          <div className="rounded-2xl border border-line/70 bg-cream/60 px-4 py-3.5">
            <p className="text-[10.5px] text-muted">求购标题</p>
            <p className="mt-1 font-serif text-[16px] font-bold text-ink">{deleting.title}</p>
            <p className="mt-1.5 text-[11.5px] text-muted">
              {deleting.category.name} · {wantedBudgetLong(deleting)}
            </p>
          </div>
        ) : null}
      </Modal>
    </div>
  );
}
