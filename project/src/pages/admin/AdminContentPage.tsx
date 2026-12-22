import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Eye,
  EyeOff,
  Megaphone,
  Pencil,
  Plus,
  RefreshCw,
  Save,
  Tags,
  Trash2,
} from 'lucide-react';
import { toast } from 'sonner';
import type { AdminCategoryInput, Announcement, Category } from '@shared/types';
import { CATEGORY_ICONS } from '@shared/constants';
import { ApiError, api, errorMessage } from '@/lib/api';
import { cn } from '@/lib/cn';
import { formatDate, formatNumber } from '@/lib/format';
import {
  Alert,
  Badge,
  Button,
  Field,
  Input,
  Modal,
  Skeleton,
  Tabs,
  Textarea,
} from '@/components/ui';
import {
  AdminPageHeader,
  CATEGORY_ICON_OPTIONS,
  CategoryGlyph,
  CharCounter,
  ConfirmModal,
  ErrorState,
  Panel,
  QuietEmpty,
  Toggle,
} from '@/components/admin/AdminKit';
import {
  handleAdminError,
  useAdminResource,
  useAdminTitle,
  useEnumParam,
} from '@/components/admin/hooks';

const CONTENT_TABS = ['announcements', 'categories'] as const;
type ContentTab = (typeof CONTENT_TABS)[number];

const ANNOUNCEMENT_TAGS = ['公告', '活动', '提醒', '毕业季', '安全提示'];
const SLUG_PATTERN = /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}$/;

interface ListResponse<T> {
  items: T[];
}

/* -------------------------------------------------------------------------- */
/* Page                                                                       */
/* -------------------------------------------------------------------------- */

export default function AdminContentPage() {
  useAdminTitle('运营配置');
  const navigate = useNavigate();
  const [tab, setTab] = useEnumParam<ContentTab>('tab', CONTENT_TABS, 'announcements');

  const annRes = useAdminResource<ListResponse<Announcement>>(
    () => api<ListResponse<Announcement>>('/admin/announcements'),
    [],
  );
  const catRes = useAdminResource<ListResponse<Category>>(
    () => api<ListResponse<Category>>('/admin/categories'),
    [],
  );

  const announcements = annRes.data?.items ?? [];
  const categories = catRes.data?.items ?? [];

  /* Announcement modal state */
  const [annFormOpen, setAnnFormOpen] = useState(false);
  const [annEditing, setAnnEditing] = useState<Announcement | null>(null);
  const [togglingAnnId, setTogglingAnnId] = useState<number | null>(null);
  const [deleteAnn, setDeleteAnn] = useState<Announcement | null>(null);
  const [deleteAnnError, setDeleteAnnError] = useState<string | null>(null);
  const [deletingAnn, setDeletingAnn] = useState(false);

  /* Category modal state */
  const [catFormOpen, setCatFormOpen] = useState(false);
  const [catEditing, setCatEditing] = useState<Category | null>(null);
  const [deleteCat, setDeleteCat] = useState<Category | null>(null);
  const [deleteCatError, setDeleteCatError] = useState<string | null>(null);
  const [deletingCat, setDeletingCat] = useState(false);

  const suggestedSortOrder =
    categories.reduce((max, category) => Math.max(max, category.sortOrder ?? 0), 0) + 1;

  const busy = annRes.loading || catRes.loading || annRes.refreshing || catRes.refreshing;

  function refreshAll() {
    annRes.reload({ silent: true });
    catRes.reload({ silent: true });
  }

  /* ----------------------------- Announcements ----------------------------- */

  function openAnnCreate() {
    setAnnEditing(null);
    setAnnFormOpen(true);
  }

  function openAnnEdit(announcement: Announcement) {
    setAnnEditing(announcement);
    setAnnFormOpen(true);
  }

  function closeAnnForm() {
    setAnnFormOpen(false);
  }

  async function toggleAnnouncement(announcement: Announcement) {
    if (togglingAnnId !== null) return;
    setTogglingAnnId(announcement.id);
    try {
      await api(`/admin/announcements/${announcement.id}`, {
        method: 'PATCH',
        body: { active: !announcement.active },
      });
      toast.success(
        announcement.active
          ? `已停用公告「${announcement.title}」`
          : `已启用公告「${announcement.title}」`,
      );
      annRes.reload({ silent: true });
    } catch (err) {
      handleAdminError(err, navigate);
      annRes.reload({ silent: true });
    } finally {
      setTogglingAnnId(null);
    }
  }

  function openDeleteAnn(announcement: Announcement) {
    setDeleteAnn(announcement);
    setDeleteAnnError(null);
  }

  function closeDeleteAnn() {
    if (deletingAnn) return;
    setDeleteAnn(null);
    setDeleteAnnError(null);
  }

  async function confirmDeleteAnn() {
    if (!deleteAnn || deletingAnn) return;
    setDeletingAnn(true);
    setDeleteAnnError(null);
    try {
      await api(`/admin/announcements/${deleteAnn.id}`, { method: 'DELETE' });
      toast.success(`已删除公告「${deleteAnn.title}」`);
      setDeleteAnn(null);
      annRes.reload({ silent: true });
    } catch (err) {
      setDeleteAnnError(errorMessage(err));
      handleAdminError(err, navigate);
      annRes.reload({ silent: true });
      if (err instanceof ApiError && err.status === 404) setDeleteAnn(null);
    } finally {
      setDeletingAnn(false);
    }
  }

  /* ------------------------------- Categories ------------------------------- */

  function openCatCreate() {
    setCatEditing(null);
    setCatFormOpen(true);
  }

  function openCatEdit(category: Category) {
    setCatEditing(category);
    setCatFormOpen(true);
  }

  function closeCatForm() {
    setCatFormOpen(false);
  }

  function openDeleteCat(category: Category) {
    setDeleteCat(category);
    setDeleteCatError(null);
  }

  function closeDeleteCat() {
    if (deletingCat) return;
    setDeleteCat(null);
    setDeleteCatError(null);
  }

  async function confirmDeleteCat() {
    if (!deleteCat || deletingCat) return;
    setDeletingCat(true);
    setDeleteCatError(null);
    try {
      await api(`/admin/categories/${deleteCat.id}`, { method: 'DELETE' });
      toast.success(`已删除分类「${deleteCat.name}」`);
      setDeleteCat(null);
      catRes.reload({ silent: true });
    } catch (err) {
      setDeleteCatError(errorMessage(err));
      handleAdminError(err, navigate);
      catRes.reload({ silent: true });
      if (err instanceof ApiError && err.status === 404) setDeleteCat(null);
    } finally {
      setDeletingCat(false);
    }
  }

  return (
    <div>
      <AdminPageHeader
        eyebrow="Operations / 运营配置"
        title="运营配置"
        description="维护首页公告与商品分类：公告决定首页传递什么信息，分类决定好物如何被找到。所有改动即时生效并写入审计日志。"
        actions={
          <Button
            variant="secondary"
            className="min-h-10"
            icon={<RefreshCw size={14} />}
            loading={busy}
            onClick={refreshAll}
          >
            刷新配置
          </Button>
        }
      />

      <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <Tabs
          items={[
            {
              value: 'announcements',
              label: '公告管理',
              icon: <Megaphone size={13} aria-hidden />,
              count: annRes.data ? announcements.length : undefined,
            },
            {
              value: 'categories',
              label: '分类管理',
              icon: <Tags size={13} aria-hidden />,
              count: catRes.data ? categories.length : undefined,
            },
          ]}
          value={tab}
          onChange={(value) => setTab(value as ContentTab)}
          className="w-fit max-w-full"
        />
        <p className="text-[11px] leading-relaxed text-muted">
          首页公告栏展示最新启用的 3 条公告；分类用于「逛闲置」与发布页。
        </p>
      </div>

      {tab === 'announcements' ? (
        <Panel bodyClassName="space-y-4">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="min-w-0">
              <h2 className="font-serif text-[19px] font-bold leading-snug text-ink">首页公告</h2>
              <p className="mt-1 text-[12px] leading-relaxed text-muted">
                启用后的公告会显示在首页公告栏，按发布时间展示最新 3 条；可随时停用或调整。
              </p>
            </div>
            <Button
              variant="primary"
              className="min-h-10 shrink-0 self-start sm:self-auto"
              icon={<Plus size={15} />}
              onClick={openAnnCreate}
            >
              新增公告
            </Button>
          </div>

          {annRes.data ? (
            <div className="flex flex-wrap items-center gap-2 text-[10.5px] text-muted">
              <span className="inline-flex items-center gap-1 rounded-full border border-line/80 bg-cream/60 px-2.5 py-1">
                共 <b className="font-semibold text-ink-soft">{announcements.length}</b> 条
              </span>
              <span className="inline-flex items-center gap-1 rounded-full border border-sage-soft bg-sage-soft/50 px-2.5 py-1 text-sage">
                <span className="h-1.5 w-1.5 rounded-full bg-sage" aria-hidden />
                启用中 <b className="font-semibold">{announcements.filter((item) => item.active).length}</b> 条
              </span>
              <span className="inline-flex items-center gap-1 rounded-full border border-line/80 bg-cream/60 px-2.5 py-1">
                已停用 <b className="font-semibold text-ink-soft">{announcements.filter((item) => !item.active).length}</b> 条
              </span>
            </div>
          ) : null}

          {annRes.loading ? (
            <div className="space-y-3" aria-busy="true" aria-label="正在加载公告">
              {[0, 1, 2].map((item) => (
                <div key={item} className="rounded-2xl border border-line/70 bg-cream/30 p-4">
                  <div className="flex items-start gap-3">
                    <Skeleton className="h-10 w-10 rounded-[13px]" />
                    <div className="flex-1 space-y-2.5">
                      <Skeleton className="h-3 w-40" />
                      <Skeleton className="h-4 w-2/3" />
                      <Skeleton className="h-3 w-full" />
                    </div>
                  </div>
                </div>
              ))}
            </div>
          ) : annRes.error ? (
            <ErrorState
              title="公告列表加载失败"
              message={annRes.error}
              onRetry={() => annRes.reload()}
            />
          ) : announcements.length === 0 ? (
            <QuietEmpty
              icon={<Megaphone size={18} />}
              title="还没有发布公告"
              description="发布第一条公告，把毕业季、平台活动或交易提醒告诉同学们。"
              action={
                <Button variant="primary" className="min-h-10" icon={<Plus size={14} />} onClick={openAnnCreate}>
                  发布第一条公告
                </Button>
              }
            />
          ) : (
            <div className="space-y-3">
              {announcements.map((announcement) => (
                <article
                  key={announcement.id}
                  className={cn(
                    'rounded-2xl border p-4 transition',
                    announcement.active
                      ? 'border-line/80 bg-cream/35'
                      : 'border-line/60 bg-cream/15',
                  )}
                >
                  <div className="flex items-start gap-3">
                    <span
                      className={cn(
                        'grid h-10 w-10 shrink-0 place-items-center rounded-[13px]',
                        announcement.active
                          ? 'bg-crimson-50 text-crimson-700'
                          : 'bg-cream text-muted',
                      )}
                    >
                      <Megaphone size={17} aria-hidden />
                    </span>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="rounded-full border border-line/70 bg-card px-2 py-0.5 text-[9.5px] font-medium text-ink-soft">
                          {announcement.tag || '公告'}
                        </span>
                        <Badge tone={announcement.active ? 'green' : 'neutral'}>
                          <span className="h-1.5 w-1.5 rounded-full bg-current" aria-hidden />
                          {announcement.active ? '启用中' : '已停用'}
                        </Badge>
                        <span className="font-mono text-[10px] text-muted">#{announcement.id}</span>
                        <span className="text-[10px] text-muted">
                          · 发布于 {formatDate(announcement.createdAt, 'YYYY年M月D日')}
                        </span>
                      </div>
                      <h3 className="mt-1.5 font-serif text-[17px] font-bold leading-snug text-ink">
                        {announcement.title}
                      </h3>
                      <p className="mt-1 line-clamp-2 whitespace-pre-line break-words text-[12.5px] leading-relaxed text-ink-soft">
                        {announcement.content}
                      </p>
                      <div className="mt-3 flex flex-wrap items-center gap-1.5">
                        <Button
                          variant="secondary"
                          size="sm"
                          className="min-h-10"
                          icon={<Pencil size={13} />}
                          onClick={() => openAnnEdit(announcement)}
                          aria-label={`编辑公告「${announcement.title}」`}
                        >
                          编辑
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          className="min-h-10"
                          icon={announcement.active ? <EyeOff size={13} /> : <Eye size={13} />}
                          loading={togglingAnnId === announcement.id}
                          disabled={togglingAnnId !== null && togglingAnnId !== announcement.id}
                          onClick={() => void toggleAnnouncement(announcement)}
                          aria-label={
                            announcement.active
                              ? `停用公告「${announcement.title}」`
                              : `启用公告「${announcement.title}」`
                          }
                        >
                          {announcement.active ? '停用' : '启用'}
                        </Button>
                        <button
                          type="button"
                          onClick={() => openDeleteAnn(announcement)}
                          aria-label={`删除公告「${announcement.title}」`}
                          className="inline-flex h-10 items-center gap-1.5 rounded-full px-3 text-[12px] font-medium text-crimson-700 transition hover:bg-crimson-50"
                        >
                          <Trash2 size={13} aria-hidden />
                          删除
                        </button>
                      </div>
                    </div>
                  </div>
                </article>
              ))}
            </div>
          )}
        </Panel>
      ) : (
        <Panel bodyClassName="space-y-4">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="min-w-0">
              <h2 className="font-serif text-[19px] font-bold leading-snug text-ink">商品分类</h2>
              <p className="mt-1 text-[12px] leading-relaxed text-muted">
                分类用于前台「逛闲置」筛选与发布页；图标名称需为 lucide-react 图标名。分类下仍有商品或求购帖时不可删除。
              </p>
            </div>
            <Button
              variant="primary"
              className="min-h-10 shrink-0 self-start sm:self-auto"
              icon={<Plus size={15} />}
              onClick={openCatCreate}
            >
              新增分类
            </Button>
          </div>

          {catRes.loading ? (
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3" aria-busy="true" aria-label="正在加载分类">
              {[0, 1, 2, 3, 4, 5].map((item) => (
                <div key={item} className="rounded-[22px] border border-line/70 bg-cream/25 p-4">
                  <div className="flex items-center gap-2.5">
                    <Skeleton className="h-11 w-11 rounded-[14px]" />
                    <div className="flex-1 space-y-2">
                      <Skeleton className="h-4 w-20" />
                      <Skeleton className="h-2.5 w-14" />
                    </div>
                  </div>
                  <Skeleton className="mt-4 h-3 w-full" />
                  <Skeleton className="mt-2 h-3 w-2/3" />
                  <Skeleton className="mt-4 h-8 w-full rounded-full" />
                </div>
              ))}
            </div>
          ) : catRes.error ? (
            <ErrorState
              title="分类列表加载失败"
              message={catRes.error}
              onRetry={() => catRes.reload()}
            />
          ) : categories.length === 0 ? (
            <QuietEmpty
              icon={<Tags size={18} />}
              title="还没有商品分类"
              description="先建立分类，同学们才能按类别浏览与发布闲置。"
              action={
                <Button variant="primary" className="min-h-10" icon={<Plus size={14} />} onClick={openCatCreate}>
                  新增第一个分类
                </Button>
              }
            />
          ) : (
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {categories.map((category) => (
                <article
                  key={category.id}
                  className="flex flex-col rounded-[22px] border border-line/80 bg-cream/30 p-4 transition duration-200 hover:-translate-y-0.5 hover:border-line-strong hover:bg-card hover:shadow-[0_22px_44px_-34px_rgba(62,39,23,.5)]"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex min-w-0 items-center gap-2.5">
                      <span className="grid h-11 w-11 shrink-0 place-items-center rounded-[14px] bg-crimson-50 text-crimson-700">
                        <CategoryGlyph icon={category.icon} size={19} />
                      </span>
                      <div className="min-w-0">
                        <h3 className="truncate font-serif text-[16px] font-bold leading-snug text-ink">
                          {category.name}
                        </h3>
                        <code className="mt-0.5 block truncate font-mono text-[10px] text-muted">
                          /{category.slug}
                        </code>
                      </div>
                    </div>
                    <span className="inline-flex shrink-0 items-center gap-1 rounded-full border border-line/80 bg-card px-2 py-1 text-[10px] font-medium tabular-nums text-ink-soft">
                      <span className="h-1.5 w-1.5 rounded-full bg-gold" aria-hidden />
                      {formatNumber(category.listingCount ?? 0)} 件在售
                    </span>
                  </div>

                  <p className="mt-3 line-clamp-2 min-h-[2.7em] text-[12px] leading-relaxed text-muted">
                    {category.description || '暂无分类描述。'}
                  </p>

                  <div className="mt-3 flex items-center justify-between gap-2 border-t border-line/60 pt-2.5">
                    <span className="truncate text-[10px] text-muted">
                      排序 {category.sortOrder ?? '—'}
                      <span className="mx-1 text-line-strong" aria-hidden>
                        ·
                      </span>
                      图标 {category.icon}
                    </span>
                    <div className="flex shrink-0 items-center gap-0.5">
                      <button
                        type="button"
                        onClick={() => openCatEdit(category)}
                        aria-label={`编辑分类「${category.name}」`}
                        className="inline-flex h-10 items-center gap-1 rounded-full px-2.5 text-[11.5px] font-medium text-ink-soft transition hover:bg-card hover:text-ink"
                      >
                        <Pencil size={13} aria-hidden />
                        编辑
                      </button>
                      <button
                        type="button"
                        onClick={() => openDeleteCat(category)}
                        aria-label={`删除分类「${category.name}」`}
                        className="inline-flex h-10 items-center gap-1 rounded-full px-2.5 text-[11.5px] font-medium text-crimson-700 transition hover:bg-crimson-50"
                      >
                        <Trash2 size={13} aria-hidden />
                        删除
                      </button>
                    </div>
                  </div>
                </article>
              ))}
            </div>
          )}
        </Panel>
      )}

      {/* Announcement create / edit */}
      <AnnouncementFormModal
        open={annFormOpen}
        announcement={annEditing}
        onClose={closeAnnForm}
        onSaved={() => annRes.reload({ silent: true })}
      />

      {/* Category create / edit */}
      <CategoryFormModal
        open={catFormOpen}
        category={catEditing}
        suggestedSortOrder={suggestedSortOrder}
        onClose={closeCatForm}
        onSaved={() => catRes.reload({ silent: true })}
      />

      {/* Delete announcement confirm */}
      <ConfirmModal
        open={deleteAnn !== null}
        onClose={closeDeleteAnn}
        onConfirm={() => void confirmDeleteAnn()}
        title="删除公告"
        description={deleteAnn ? `公告 #${deleteAnn.id} · ${deleteAnn.title}` : undefined}
        confirmLabel="确认删除"
        tone="danger"
        loading={deletingAnn}
        error={deleteAnnError}
      >
        {deleteAnn ? (
          <>
            <p>
              删除公告「<b className="font-semibold text-ink">{deleteAnn.title}</b>」后不可恢复，并将立即从首页公告栏移除。
            </p>
            <Alert tone="warning">
              如果只是暂时不想展示，可以在列表中「停用」；停用不会删除内容，之后可随时重新启用。
            </Alert>
          </>
        ) : null}
      </ConfirmModal>

      {/* Delete category confirm */}
      <ConfirmModal
        open={deleteCat !== null}
        onClose={closeDeleteCat}
        onConfirm={() => void confirmDeleteCat()}
        title="删除分类"
        description={deleteCat ? `分类 #${deleteCat.id} · ${deleteCat.name}（/${deleteCat.slug}）` : undefined}
        confirmLabel="确认删除"
        tone="danger"
        loading={deletingCat}
        error={deleteCatError}
      >
        {deleteCat ? (
          <>
            <p>
              确认删除分类「<b className="font-semibold text-ink">{deleteCat.name}</b>」？
              仅当该分类下没有商品和求购帖时可以删除，否则系统会拒绝并说明原因。
            </p>
            {(deleteCat.listingCount ?? 0) > 0 ? (
              <Alert tone="warning">
                该分类下当前有 {formatNumber(deleteCat.listingCount ?? 0)} 件在售商品，删除可能被拒绝；请先迁移或删除相关商品与求购帖。
              </Alert>
            ) : (
              <Alert tone="info">
                分类删除后不可恢复；历史商品与求购帖不会受影响（需先确保该分类下已无内容）。
              </Alert>
            )}
          </>
        ) : null}
      </ConfirmModal>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Announcement form modal                                                    */
/* -------------------------------------------------------------------------- */

function AnnouncementFormModal({
  open,
  announcement,
  onClose,
  onSaved,
}: {
  open: boolean;
  announcement: Announcement | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const navigate = useNavigate();
  const editing = announcement !== null;

  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [tag, setTag] = useState('公告');
  const [active, setActive] = useState(true);
  const [errors, setErrors] = useState<{ title?: string; content?: string; tag?: string }>({});
  const [serverError, setServerError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!open) return;
    setTitle(announcement?.title ?? '');
    setContent(announcement?.content ?? '');
    setTag(announcement?.tag ?? '公告');
    setActive(announcement ? announcement.active : true);
    setErrors({});
    setServerError(null);
    setSubmitting(false);
  }, [open, announcement]);

  function close() {
    if (submitting) return;
    onClose();
  }

  async function handleSubmit() {
    if (submitting) return;
    const nextErrors: { title?: string; content?: string; tag?: string } = {};
    const cleanTitle = title.trim();
    const cleanContent = content.trim();
    const cleanTag = tag.trim();

    if (cleanTitle.length === 0) nextErrors.title = '请填写公告标题';
    else if (cleanTitle.length > 80) nextErrors.title = '公告标题不能超过 80 个字';
    if (cleanContent.length === 0) nextErrors.content = '请填写公告内容';
    else if (cleanContent.length > 2000) nextErrors.content = '公告内容不能超过 2000 个字';
    if (cleanTag.length > 20) nextErrors.tag = '公告标签不能超过 20 个字';

    setErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) return;

    setServerError(null);
    setSubmitting(true);
    try {
      const body = {
        title: cleanTitle,
        content: cleanContent,
        tag: cleanTag || '公告',
        active,
      };
      if (editing && announcement) {
        await api(`/admin/announcements/${announcement.id}`, { method: 'PATCH', body });
      } else {
        await api('/admin/announcements', { method: 'POST', body });
      }
      toast.success(editing ? '公告已更新' : '公告已发布');
      onSaved();
      onClose();
    } catch (err) {
      setServerError(errorMessage(err));
      handleAdminError(err, navigate);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal
      open={open}
      onClose={close}
      title={editing ? '编辑公告' : '新增公告'}
      description={
        editing
          ? '修改公告内容与启用状态；保存后首页公告栏即时更新。'
          : '发布一条新的平台公告，启用后会展示在首页公告栏。'
      }
      size="md"
      footer={
        <>
          <Button
            variant="secondary"
            className="min-h-10 flex-1 sm:flex-none"
            onClick={close}
            disabled={submitting}
          >
            取消
          </Button>
          <Button
            variant="primary"
            className="min-h-10 flex-1 sm:flex-none"
            icon={<Save size={14} />}
            loading={submitting}
            onClick={() => void handleSubmit()}
          >
            {editing ? '保存修改' : '发布公告'}
          </Button>
        </>
      }
    >
      <div className="space-y-4 pb-1">
        <Field label="公告标题" htmlFor="announcement-title" required error={errors.title}>
          <Input
            id="announcement-title"
            value={title}
            onChange={(event) => {
              setTitle(event.target.value);
              if (errors.title) setErrors((prev) => ({ ...prev, title: undefined }));
            }}
            maxLength={80}
            placeholder="例如：毕业季闲置流转指南"
            aria-invalid={Boolean(errors.title)}
          />
        </Field>

        <div>
          <Field label="公告内容" htmlFor="announcement-content" required error={errors.content}>
            <Textarea
              id="announcement-content"
              value={content}
              onChange={(event) => {
                setContent(event.target.value);
                if (errors.content) setErrors((prev) => ({ ...prev, content: undefined }));
              }}
              maxLength={2000}
              placeholder="写清楚时间、地点与参与方式，让同学们一眼看懂。"
              aria-invalid={Boolean(errors.content)}
              style={{ minHeight: 160 }}
            />
          </Field>
          <CharCounter value={content} max={2000} />
        </div>

        <div>
          <Field
            label="公告标签"
            htmlFor="announcement-tag"
            error={errors.tag}
            hint="用于首页公告栏的小标签，留空时默认为「公告」。"
          >
            <Input
              id="announcement-tag"
              value={tag}
              onChange={(event) => {
                setTag(event.target.value);
                if (errors.tag) setErrors((prev) => ({ ...prev, tag: undefined }));
              }}
              maxLength={20}
              placeholder="公告 / 活动 / 提醒"
              aria-invalid={Boolean(errors.tag)}
            />
          </Field>
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            <span className="text-[10.5px] text-muted">常用标签</span>
            {ANNOUNCEMENT_TAGS.map((option) => (
              <button
                key={option}
                type="button"
                onClick={() => {
                  setTag(option);
                  if (errors.tag) setErrors((prev) => ({ ...prev, tag: undefined }));
                }}
                className={cn(
                  'inline-flex h-8 items-center rounded-full border px-2.5 text-[11px] transition',
                  tag === option
                    ? 'border-ink bg-ink text-cream'
                    : 'border-line bg-cream/60 text-ink-soft hover:border-line-strong hover:bg-card',
                )}
              >
                {option}
              </button>
            ))}
          </div>
        </div>

        <div className="flex items-center justify-between gap-4 rounded-2xl border border-line/75 bg-cream/45 p-3.5">
          <div className="min-w-0">
            <div className="text-[12.5px] font-medium text-ink">启用公告</div>
            <p className="mt-0.5 text-[11px] leading-relaxed text-muted">
              启用后会显示在首页公告栏；停用后不再展示，但内容仍保留在后台。
            </p>
          </div>
          <Toggle checked={active} onChange={setActive} label="是否启用公告" />
        </div>

        <Alert tone="info">
          首页公告栏按发布时间展示最新 3 条启用公告；较新的公告优先，发布后请留意首页展示效果。
        </Alert>

        {serverError ? <Alert tone="error">{serverError}</Alert> : null}
      </div>
    </Modal>
  );
}

/* -------------------------------------------------------------------------- */
/* Category form modal                                                        */
/* -------------------------------------------------------------------------- */

interface CategoryFormErrors {
  name?: string;
  slug?: string;
  icon?: string;
  description?: string;
  sortOrder?: string;
}

function CategoryFormModal({
  open,
  category,
  suggestedSortOrder,
  onClose,
  onSaved,
}: {
  open: boolean;
  category: Category | null;
  suggestedSortOrder: number;
  onClose: () => void;
  onSaved: () => void;
}) {
  const navigate = useNavigate();
  const editing = category !== null;

  const [name, setName] = useState('');
  const [slug, setSlug] = useState('');
  const [icon, setIcon] = useState('Package');
  const [iconTouched, setIconTouched] = useState(false);
  const [description, setDescription] = useState('');
  const [sortOrder, setSortOrder] = useState('');
  const [errors, setErrors] = useState<CategoryFormErrors>({});
  const [serverError, setServerError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!open) return;
    if (category) {
      setName(category.name);
      setSlug(category.slug);
      setIcon(category.icon || 'Package');
      setIconTouched(true);
      setDescription(category.description ?? '');
      setSortOrder(category.sortOrder != null ? String(category.sortOrder) : '');
    } else {
      setName('');
      setSlug('');
      setIcon('Package');
      setIconTouched(false);
      setDescription('');
      setSortOrder(suggestedSortOrder > 0 ? String(suggestedSortOrder) : '');
    }
    setErrors({});
    setServerError(null);
    setSubmitting(false);
    // `suggestedSortOrder` is only a starting value; it must not reset a form in progress.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, category]);

  function close() {
    if (submitting) return;
    onClose();
  }

  function handleSlugChange(value: string) {
    setSlug(value);
    if (errors.slug) setErrors((prev) => ({ ...prev, slug: undefined }));
    if (!iconTouched) {
      setIcon(CATEGORY_ICONS[value.trim().toLowerCase()] ?? 'Package');
    }
  }

  async function handleSubmit() {
    if (submitting) return;
    const nextErrors: CategoryFormErrors = {};
    const cleanName = name.trim();
    const cleanSlug = slug.trim();
    const cleanIcon = icon.trim();
    const cleanDescription = description.trim();
    const cleanSort = sortOrder.trim();

    if (cleanName.length === 0) nextErrors.name = '请填写分类名称';
    else if (cleanName.length > 30) nextErrors.name = '分类名称不能超过 30 个字';

    if (cleanSlug.length === 0) nextErrors.slug = '请填写分类标识';
    else if (!SLUG_PATTERN.test(cleanSlug)) {
      nextErrors.slug = '分类标识仅可包含字母、数字、连字符和下划线，且需以字母或数字开头（1–40 位）';
    }

    if (cleanIcon.length === 0) nextErrors.icon = '请选择或填写图标名称';
    else if (cleanIcon.length > 40) nextErrors.icon = '图标名称不能超过 40 个字符';

    if (cleanDescription.length > 300) nextErrors.description = '分类描述不能超过 300 个字';

    let sortValue: number | undefined;
    if (cleanSort !== '') {
      if (!/^\d+$/.test(cleanSort) || Number(cleanSort) > 9999) {
        nextErrors.sortOrder = '排序值需为 0–9999 的整数';
      } else {
        sortValue = Number(cleanSort);
      }
    }

    setErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) return;

    setServerError(null);
    setSubmitting(true);
    try {
      const payload: AdminCategoryInput = {
        name: cleanName,
        slug: cleanSlug,
        icon: cleanIcon,
        description: cleanDescription,
      };
      if (sortValue !== undefined) payload.sortOrder = sortValue;

      if (editing && category) {
        await api(`/admin/categories/${category.id}`, { method: 'PATCH', body: payload });
      } else {
        await api('/admin/categories', { method: 'POST', body: payload });
      }
      toast.success(editing ? '分类已更新' : '已新增分类');
      onSaved();
      onClose();
    } catch (err) {
      setServerError(errorMessage(err));
      handleAdminError(err, navigate);
    } finally {
      setSubmitting(false);
    }
  }

  const iconPreview = icon.trim() || 'Package';

  return (
    <Modal
      open={open}
      onClose={close}
      title={editing ? '编辑分类' : '新增分类'}
      description={
        editing
          ? '修改分类名称、标识、图标与展示顺序；保存后前台筛选与发布页即时生效。'
          : '新增一个商品分类，供同学们在「逛闲置」与发布页使用。'
      }
      size="lg"
      footer={
        <>
          <Button
            variant="secondary"
            className="min-h-10 flex-1 sm:flex-none"
            onClick={close}
            disabled={submitting}
          >
            取消
          </Button>
          <Button
            variant="primary"
            className="min-h-10 flex-1 sm:flex-none"
            icon={<Save size={14} />}
            loading={submitting}
            onClick={() => void handleSubmit()}
          >
            {editing ? '保存修改' : '创建分类'}
          </Button>
        </>
      }
    >
      <div className="space-y-4 pb-1">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="分类名称" htmlFor="category-name" required error={errors.name}>
            <Input
              id="category-name"
              value={name}
              onChange={(event) => {
                setName(event.target.value);
                if (errors.name) setErrors((prev) => ({ ...prev, name: undefined }));
              }}
              maxLength={30}
              placeholder="例如：教材书籍"
              aria-invalid={Boolean(errors.name)}
            />
          </Field>
          <Field
            label="分类标识（slug）"
            htmlFor="category-slug"
            required
            error={errors.slug}
            hint="用于 URL 与筛选，如 books、digital；创建后请谨慎修改。"
          >
            <Input
              id="category-slug"
              value={slug}
              onChange={(event) => handleSlugChange(event.target.value)}
              maxLength={40}
              placeholder="例如：books"
              aria-invalid={Boolean(errors.slug)}
              autoCapitalize="off"
              spellCheck={false}
            />
          </Field>
        </div>

        <Field
          label="分类图标"
          htmlFor="category-icon"
          required
          error={errors.icon}
          hint="从常用图标中选择，或填写其他 lucide-react 图标名（如 Gift、Camera）；未识别的名称将回退为默认图标。"
        >
          <div className="grid grid-cols-6 gap-1.5 sm:grid-cols-9" role="group" aria-label="常用分类图标">
            {CATEGORY_ICON_OPTIONS.map((option) => {
              const selected = icon === option.name;
              return (
                <button
                  key={option.name}
                  type="button"
                  title={`${option.name} · ${option.label}`}
                  aria-label={`选择图标 ${option.name}（${option.label}）`}
                  aria-pressed={selected}
                  onClick={() => {
                    setIcon(option.name);
                    setIconTouched(true);
                    if (errors.icon) setErrors((prev) => ({ ...prev, icon: undefined }));
                  }}
                  className={cn(
                    'flex flex-col items-center gap-1 rounded-xl border px-1 py-2 transition',
                    selected
                      ? 'border-crimson-600 bg-crimson-50 text-crimson-700 ring-2 ring-crimson-600/10'
                      : 'border-line/70 bg-cream/40 text-ink-soft hover:border-line-strong hover:bg-card',
                  )}
                >
                  <CategoryGlyph icon={option.name} size={17} />
                  <span className="text-[8.5px] leading-none">{option.label}</span>
                </button>
              );
            })}
          </div>
          <div className="mt-2.5 flex flex-wrap items-center gap-2">
            <Input
              id="category-icon"
              value={icon}
              onChange={(event) => {
                setIcon(event.target.value.replace(/\s+/g, ''));
                setIconTouched(true);
                if (errors.icon) setErrors((prev) => ({ ...prev, icon: undefined }));
              }}
              maxLength={40}
              placeholder="自定义图标名，例如 BookOpen"
              aria-invalid={Boolean(errors.icon)}
              className="max-w-[260px]"
              spellCheck={false}
            />
            <span className="inline-flex items-center gap-1.5 rounded-full border border-line/80 bg-cream/60 px-2.5 py-1.5 text-[10.5px] text-muted">
              <CategoryGlyph icon={iconPreview} size={14} />
              预览：{iconPreview}
            </span>
          </div>
        </Field>

        <div>
          <Field
            label="分类描述"
            htmlFor="category-description"
            error={errors.description}
            hint="会显示在分类入口或筛选说明中，建议一句话说清包含哪些好物。"
          >
            <Textarea
              id="category-description"
              value={description}
              onChange={(event) => {
                setDescription(event.target.value);
                if (errors.description) setErrors((prev) => ({ ...prev, description: undefined }));
              }}
              maxLength={300}
              placeholder="例如：教材、考研资料、课外读物与笔记。"
              aria-invalid={Boolean(errors.description)}
              style={{ minHeight: 84 }}
            />
          </Field>
          <CharCounter value={description} max={300} />
        </div>

        <Field
          label="排序值"
          htmlFor="category-sort"
          error={errors.sortOrder}
          hint="数字越小越靠前；留空时新增分类会自动排在末尾，编辑时留空则保持原排序。"
        >
          <Input
            id="category-sort"
            type="text"
            inputMode="numeric"
            value={sortOrder}
            onChange={(event) => {
              setSortOrder(event.target.value);
              if (errors.sortOrder) setErrors((prev) => ({ ...prev, sortOrder: undefined }));
            }}
            maxLength={4}
            placeholder="0–9999"
            aria-invalid={Boolean(errors.sortOrder)}
            className="max-w-[160px]"
          />
        </Field>

        {serverError ? <Alert tone="error">{serverError}</Alert> : null}
      </div>
    </Modal>
  );
}
