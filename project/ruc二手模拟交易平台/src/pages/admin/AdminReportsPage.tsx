import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  CheckCircle2,
  CircleSlash,
  CircleX,
  ExternalLink,
  Flag,
  ImageOff,
  RefreshCw,
} from 'lucide-react';
import { toast } from 'sonner';
import type { AdminReport, AdminReportListResponse } from '@shared/types';
import { LISTING_STATUS_LABELS } from '@shared/constants';
import { ApiError, api, errorMessage } from '@/lib/api';
import { cn } from '@/lib/cn';
import { formatDate, formatNumber } from '@/lib/format';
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
  ADMIN_PANEL,
  AdminAvatar,
  AdminPageHeader,
  CharCounter,
  ErrorState,
  Pagination,
  QuietEmpty,
  SafeImage,
} from '@/components/admin/AdminKit';
import {
  handleAdminError,
  useAdminResource,
  useAdminTitle,
  useEnumParam,
} from '@/components/admin/hooks';
import { ReportStatusBadge } from '@/components/admin/status';

const REPORT_TABS = ['pending', 'resolved', 'dismissed', 'all'] as const;
type ReportTab = (typeof REPORT_TABS)[number];

const TAB_ITEMS: { value: ReportTab; label: string }[] = [
  { value: 'pending', label: '待处理' },
  { value: 'resolved', label: '已处理' },
  { value: 'dismissed', label: '已驳回' },
  { value: 'all', label: '全部' },
];

const EMPTY_COPY: Record<ReportTab, { title: string; description: string }> = {
  pending: {
    title: '暂无待处理的举报',
    description: '平台目前秩序良好；新的举报会出现在这里，等待核实处理。',
  },
  resolved: {
    title: '暂无已处理的举报',
    description: '经核实处理并记录的举报会归档在这里。',
  },
  dismissed: {
    title: '暂无已驳回的举报',
    description: '经核实不成立而驳回的举报会归档在这里。',
  },
  all: {
    title: '还没有举报记录',
    description: '当同学举报违规商品或用户时，记录会出现在这里。',
  },
};

const PAGE_SIZE = 10;

type ResolveState = { report: AdminReport; action: 'resolve' | 'dismiss' };

function ReportSkeleton() {
  return (
    <div className="space-y-3.5" aria-busy="true" aria-label="正在加载举报列表">
      {[0, 1, 2].map((item) => (
        <div key={item} className={cn(ADMIN_PANEL, 'p-4 sm:p-5')}>
          <div className="flex items-center gap-3">
            <div className="skeleton h-8 w-8 rounded-full" />
            <div className="space-y-2">
              <div className="skeleton h-3 w-36" />
              <div className="skeleton h-2.5 w-48" />
            </div>
            <div className="skeleton ml-auto h-6 w-16 rounded-full" />
          </div>
          <div className="mt-4 grid gap-4 xl:grid-cols-2">
            <div className="skeleton h-28 w-full rounded-2xl" />
            <div className="space-y-2.5">
              <div className="skeleton h-2.5 w-16" />
              <div className="skeleton h-5 w-2/3" />
              <div className="skeleton h-3 w-full" />
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

function TargetBlock({ report }: { report: AdminReport }) {
  if (report.targetType === 'listing') {
    const listing = report.targetListing;
    if (!listing) {
      return (
        <div className="flex items-center gap-3 rounded-2xl border border-dashed border-line-strong/80 bg-cream/35 p-3.5">
          <span className="grid h-11 w-11 shrink-0 place-items-center rounded-[13px] bg-cream text-muted">
            <ImageOff size={18} aria-hidden />
          </span>
          <div className="min-w-0">
            <div className="text-[12.5px] font-medium text-ink">
              商品 #{report.targetId} 已不存在
            </div>
            <div className="mt-0.5 text-[10.5px] leading-relaxed text-muted">
              商品可能已被删除，无法查看详情或下架。
            </div>
          </div>
        </div>
      );
    }
    return (
      <div className="rounded-2xl border border-line/70 bg-cream/45 p-3">
        <div className="flex items-start gap-3">
          <SafeImage
            src={listing.images?.[0]}
            alt={listing.title}
            className="h-12 w-12 rounded-[12px]"
          />
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="rounded-full bg-card px-2 py-0.5 text-[9.5px] text-muted">
                被举报商品
              </span>
              <ListingStatusBadge status={listing.status} />
            </div>
            <p className="mt-1 line-clamp-2 text-[12.5px] font-medium leading-snug text-ink">
              {listing.title}
            </p>
            <p className="mt-1 truncate text-[10.5px] text-muted">
              卖家 {listing.seller.nickname} · {listing.category?.name || '未分类'} ·{' '}
              {formatNumber(listing.pricePoints)} 积分
            </p>
          </div>
        </div>
        <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-line/60 pt-2.5">
          <span className="font-mono text-[10px] text-muted">商品 #{listing.id}</span>
          <a
            href={`/item/${listing.id}`}
            target="_blank"
            rel="noreferrer"
            className="admin-link inline-flex items-center gap-1 rounded-full px-2 py-1 text-[10.5px] font-semibold transition hover:bg-crimson-50"
          >
            查看商品主页
            <ExternalLink size={11} aria-hidden />
          </a>
        </div>
      </div>
    );
  }

  const user = report.targetUser;
  if (!user) {
    return (
      <div className="flex items-center gap-3 rounded-2xl border border-dashed border-line-strong/80 bg-cream/35 p-3.5">
        <span className="grid h-11 w-11 shrink-0 place-items-center rounded-[13px] bg-cream text-muted">
          <ImageOff size={18} aria-hidden />
        </span>
        <div className="min-w-0">
          <div className="text-[12.5px] font-medium text-ink">用户 #{report.targetId} 已不存在</div>
          <div className="mt-0.5 text-[10.5px] leading-relaxed text-muted">
            该账号可能已被删除，无法查看主页。
          </div>
        </div>
      </div>
    );
  }
  return (
    <div className="rounded-2xl border border-line/70 bg-cream/45 p-3">
      <div className="flex items-start gap-3">
        <AdminAvatar user={user} size="md" />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="rounded-full bg-card px-2 py-0.5 text-[9.5px] text-muted">
              被举报用户
            </span>
          </div>
          <p className="mt-1 truncate text-[12.5px] font-medium text-ink">{user.nickname}</p>
          <p className="mt-0.5 truncate text-[10.5px] text-muted">
            {[user.school, user.degree, user.campus].filter(Boolean).join(' · ') ||
              '未填写院系信息'}
          </p>
        </div>
      </div>
      <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-line/60 pt-2.5">
        <span className="font-mono text-[10px] text-muted">用户 #{user.id}</span>
        <a
          href={`/user/${user.id}`}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-1 rounded-full px-2 py-1 text-[10.5px] font-semibold text-crimson-700 transition hover:bg-crimson-50"
        >
          查看用户主页
          <ExternalLink size={11} aria-hidden />
        </a>
      </div>
    </div>
  );
}

export default function AdminReportsPage() {
  useAdminTitle('举报中心');
  const navigate = useNavigate();
  const [status, setStatus] = useEnumParam<ReportTab>('status', REPORT_TABS, 'pending');
  const [page, setPage] = useState(1);

  const { data, loading, refreshing, error, reload } =
    useAdminResource<AdminReportListResponse>(
      () =>
        api<AdminReportListResponse>('/admin/reports', {
          query: { status, page, pageSize: PAGE_SIZE },
        }),
      [status, page],
    );

  const [resolveState, setResolveState] = useState<ResolveState | null>(null);
  const [note, setNote] = useState('');
  const [takedown, setTakedown] = useState(false);
  const [fieldError, setFieldError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  function changeTab(next: ReportTab) {
    if (next === status) return;
    setStatus(next);
    setPage(1);
  }

  function openResolve(report: AdminReport, action: 'resolve' | 'dismiss') {
    setResolveState({ report, action });
    setNote('');
    setTakedown(false);
    setFieldError(null);
  }

  function closeResolve() {
    if (submitting) return;
    setResolveState(null);
    setNote('');
    setTakedown(false);
    setFieldError(null);
  }

  /** Drop back a page when the last pending row on a filtered page was handled. */
  function refreshAfterLeave() {
    if (status === 'pending' && data && data.items.length <= 1 && page > 1) {
      setPage(page - 1);
    } else {
      reload({ silent: true });
    }
  }

  async function submitResolve() {
    if (!resolveState || submitting) return;
    const { report, action } = resolveState;
    const trimmed = note.trim();
    if (trimmed.length < 2) {
      setFieldError('请填写至少 2 个字的处理说明，便于告知举报人与留档');
      return;
    }
    if (trimmed.length > 300) {
      setFieldError('处理说明不能超过 300 个字');
      return;
    }
    setFieldError(null);
    setSubmitting(true);

    const canTakedown = Boolean(
      report.targetType === 'listing' &&
        report.targetListing &&
        (report.targetListing.status === 'active' || report.targetListing.status === 'pending'),
    );
    const effectiveTakedown = action === 'resolve' && canTakedown && takedown;

    try {
      await api(`/admin/reports/${report.id}/resolve`, {
        method: 'POST',
        body:
          action === 'resolve'
            ? { action, note: trimmed, takedown: report.targetType === 'listing' ? effectiveTakedown : false }
            : { action, note: trimmed },
      });
      toast.success(
        action === 'dismiss'
          ? '已驳回该举报，并通知举报人'
          : effectiveTakedown
            ? '举报已处理，相关商品已下架并通知卖家'
            : '举报已处理，并通知举报人',
      );
      setResolveState(null);
      setNote('');
      setTakedown(false);
      refreshAfterLeave();
    } catch (err) {
      const message = errorMessage(err);
      handleAdminError(err, navigate);
      if (err instanceof ApiError && (err.status === 404 || err.status === 409)) {
        setResolveState(null);
        reload({ silent: true });
      } else {
        setFieldError(message);
      }
    } finally {
      setSubmitting(false);
    }
  }

  const resolveReport = resolveState?.report ?? null;
  const resolveAction = resolveState?.action ?? 'resolve';
  const canTakedown = Boolean(
    resolveReport &&
      resolveReport.targetType === 'listing' &&
      resolveReport.targetListing &&
      (resolveReport.targetListing.status === 'active' ||
        resolveReport.targetListing.status === 'pending'),
  );
  const emptyCopy = EMPTY_COPY[status];

  return (
    <div>
      <AdminPageHeader
        eyebrow="Reports / 举报中心"
        title="举报中心"
        description="核实同学提交的举报，对违规商品或用户作出处理。处理与驳回都会通知举报人并写入审计日志；商品举报可在处理时一并下架。"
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
          items={TAB_ITEMS.map((tab) => ({ value: tab.value, label: tab.label }))}
          value={status}
          onChange={(value) => changeTab(value as ReportTab)}
          className="w-fit max-w-full"
        />
        <p className="text-[11px] text-muted">
          {data ? (
            <>
              当前筛选共 <span className="font-semibold text-ink-soft">{formatNumber(data.total)}</span>{' '}
              条举报
            </>
          ) : (
            '核实后请在「处理」或「驳回」中填写说明'
          )}
        </p>
      </div>

      {loading ? (
        <ReportSkeleton />
      ) : error ? (
        <ErrorState title="举报列表加载失败" message={error} onRetry={() => reload()} />
      ) : data && data.items.length === 0 ? (
        <QuietEmpty
          icon={<Flag size={20} />}
          title={emptyCopy.title}
          description={emptyCopy.description}
          className="py-16"
          action={
            status !== 'pending' ? (
              <Button
                variant="secondary"
                className="min-h-10"
                onClick={() => {
                  setStatus('pending');
                  setPage(1);
                }}
              >
                查看待处理举报
              </Button>
            ) : undefined
          }
        />
      ) : data ? (
        <>
          <div className="space-y-3.5">
            {data.items.map((report) => (
              <ReportCard
                key={report.id}
                report={report}
                onResolve={() => openResolve(report, 'resolve')}
                onDismiss={() => openResolve(report, 'dismiss')}
              />
            ))}
          </div>
          {data.total > 0 ? (
            <div className="mt-4 rounded-[20px] border border-line/70 bg-card/70 px-4 py-3.5 sm:px-5">
              <Pagination
                page={page}
                pageSize={data.pageSize}
                total={data.total}
                onChange={setPage}
                unit="条举报"
              />
            </div>
          ) : null}
        </>
      ) : null}

      {/* Resolve / dismiss modal */}
      <Modal
        open={resolveState !== null}
        onClose={closeResolve}
        title={resolveAction === 'resolve' ? '处理举报' : '驳回举报'}
        description={
          resolveReport
            ? `举报 #${resolveReport.id} · 举报人 ${resolveReport.reporter.nickname} · ${formatDate(resolveReport.createdAt, 'M月D日 HH:mm')} 提交`
            : undefined
        }
        size="md"
        footer={
          <>
            <Button
              variant="secondary"
              className="min-h-10 flex-1 sm:flex-none"
              onClick={closeResolve}
              disabled={submitting}
            >
              取消
            </Button>
            <Button
              variant={resolveAction === 'resolve' ? 'primary' : 'dark'}
              className="min-h-10 flex-1 sm:flex-none"
              icon={
                resolveAction === 'resolve' ? (
                  <CheckCircle2 size={14} />
                ) : (
                  <CircleX size={14} />
                )
              }
              loading={submitting}
              onClick={() => void submitResolve()}
            >
              {resolveAction === 'resolve' ? '确认处理' : '确认驳回'}
            </Button>
          </>
        }
      >
        {resolveReport ? (
          <div className="space-y-4 pb-1">
            <TargetBlock report={resolveReport} />

            <div className="rounded-2xl border border-line/70 bg-cream/45 p-3.5">
              <div className="text-[9.5px] font-semibold uppercase tracking-[0.16em] text-muted">
                举报原因
              </div>
              <div className="mt-1 text-[13px] font-medium text-ink">{resolveReport.reason}</div>
              {resolveReport.description ? (
                <p className="mt-1.5 whitespace-pre-wrap break-words text-[12px] leading-relaxed text-ink-soft">
                  {resolveReport.description}
                </p>
              ) : null}
            </div>

            {resolveAction === 'resolve' ? (
              <Alert tone="info">
                确认后该举报将标记为「已处理」，并通知举报人。如核实商品违规，可勾选下方选项同时下架；下架后商品会通知卖家，且不会自动恢复上架。
              </Alert>
            ) : (
              <Alert tone="warning">
                驳回后举报将标记为「已驳回」，不会对目标商品或用户采取措施；举报人会收到处理结果通知。请确认已核实举报不成立。
              </Alert>
            )}

            {resolveAction === 'resolve' && resolveReport.targetType === 'listing' ? (
              <label
                className={cn(
                  'flex items-start gap-3 rounded-2xl border p-3.5 transition',
                  canTakedown
                    ? 'cursor-pointer border-line bg-cream/45 hover:border-line-strong'
                    : 'border-line/70 bg-cream/25 opacity-75',
                )}
              >
                <input
                  type="checkbox"
                  className="mt-0.5 h-4 w-4 shrink-0 accent-[#9b1c2c]"
                  checked={canTakedown && takedown}
                  disabled={!canTakedown || submitting}
                  onChange={(event) => setTakedown(event.target.checked)}
                />
                <span className="min-w-0">
                  <span className="block text-[12.5px] font-medium text-ink">
                    同时下架该商品
                  </span>
                  <span className="mt-0.5 block text-[11px] leading-relaxed text-muted">
                    {canTakedown
                      ? '商品将变为「已下架」并通知卖家；仅对「在售」或「审核中」的商品生效。'
                      : resolveReport.targetListing
                        ? `商品当前状态为「${LISTING_STATUS_LABELS[resolveReport.targetListing.status]}」，无需或无法再下架。`
                        : '商品已不存在，无法下架。'}
                  </span>
                </span>
              </label>
            ) : null}

            <div>
              <Field
                label="处理说明"
                htmlFor="report-resolution-note"
                required
                error={fieldError ?? undefined}
                hint="2–300 字。将随处理结果通知举报人，并记录到审计日志。"
              >
                <Textarea
                  id="report-resolution-note"
                  value={note}
                  onChange={(event) => {
                    setNote(event.target.value);
                    if (fieldError) setFieldError(null);
                  }}
                  maxLength={300}
                  placeholder={
                    resolveAction === 'resolve'
                      ? '例如：经核实商品描述与实物不符，已下架商品并提醒卖家规范发布。'
                      : '例如：经核实举报内容与商品实际情况不符，举报不成立，予以驳回。'
                  }
                  aria-invalid={Boolean(fieldError)}
                  style={{ minHeight: 104 }}
                />
              </Field>
              <CharCounter value={note} max={300} />
            </div>
          </div>
        ) : null}
      </Modal>
    </div>
  );
}

function ReportCard({
  report,
  onResolve,
  onDismiss,
}: {
  report: AdminReport;
  onResolve: () => void;
  onDismiss: () => void;
}) {
  const isPending = report.status === 'pending';
  const isResolved = report.status === 'resolved';

  return (
    <article className={cn(ADMIN_PANEL, 'overflow-hidden')}>
      <div className="p-4 sm:p-5">
        {/* Reporter + status */}
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex min-w-0 items-center gap-2.5">
            <AdminAvatar user={report.reporter} size="sm" />
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <span className="truncate text-[12.5px] font-medium text-ink">
                  {report.reporter.nickname}
                </span>
                <span className="rounded-full bg-cream px-2 py-0.5 text-[9.5px] text-muted">
                  举报人
                </span>
                <span className="text-[10.5px] text-muted">
                  提交于 {formatDate(report.createdAt, 'M月D日 HH:mm')}
                </span>
              </div>
              <div className="mt-0.5 truncate text-[10.5px] text-muted">
                {[report.reporter.school, report.reporter.degree].filter(Boolean).join(' · ') ||
                  '未填写院系信息'}
              </div>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <span className="font-mono text-[10px] text-muted">举报 #{report.id}</span>
            <ReportStatusBadge status={report.status} />
          </div>
        </div>

        <div className="mt-4 grid gap-4 xl:grid-cols-[minmax(0,0.94fr)_minmax(0,1.06fr)]">
          <div className="min-w-0">
            <div className="mb-2 text-[9.5px] font-semibold uppercase tracking-[0.16em] text-muted">
              举报对象
            </div>
            <TargetBlock report={report} />
          </div>
          <div className="min-w-0">
            <div className="text-[9.5px] font-semibold uppercase tracking-[0.16em] text-muted">
              举报原因
            </div>
            <h3 className="mt-1.5 font-serif text-[19px] font-bold leading-snug text-ink">
              {report.reason}
            </h3>
            <p className="mt-1.5 line-clamp-3 whitespace-pre-line break-words text-[12.5px] leading-relaxed text-ink-soft">
              {report.description || '举报人未填写补充说明。'}
            </p>
          </div>
        </div>

        {/* Footer: resolution or actions */}
        <div className="mt-4 flex flex-col gap-3 border-t border-line/60 pt-3.5 sm:flex-row sm:items-center sm:justify-between">
          {isPending ? (
            <>
              <p className="flex items-center gap-1.5 text-[10.5px] leading-relaxed text-muted">
                <Flag size={12} aria-hidden />
                请核实举报内容后选择处理或驳回；处理商品举报时可一并下架。
              </p>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  variant="primary"
                  size="sm"
                  className="min-h-10"
                  icon={<CheckCircle2 size={13} />}
                  onClick={onResolve}
                  aria-label={`处理举报 #${report.id}`}
                >
                  处理
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  className="min-h-10"
                  icon={<CircleX size={13} />}
                  onClick={onDismiss}
                  aria-label={`驳回举报 #${report.id}`}
                >
                  驳回
                </Button>
              </div>
            </>
          ) : (
            <div className="flex min-w-0 flex-1 items-start gap-2.5">
              <span
                className={cn(
                  'mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-lg',
                  isResolved ? 'bg-sage-soft text-sage' : 'bg-[#f0ebe2] text-muted',
                )}
              >
                {isResolved ? (
                  <CheckCircle2 size={14} aria-hidden />
                ) : (
                  <CircleSlash size={14} aria-hidden />
                )}
              </span>
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11.5px] font-medium text-ink">
                  <span>{isResolved ? '已处理' : '已驳回'}</span>
                  <span className="text-[10.5px] font-normal text-muted">
                    · {formatDate(report.handledAt, 'M月D日 HH:mm')}
                    {report.handledBy ? ` · 管理员 #${report.handledBy}` : ''}
                  </span>
                </div>
                <p className="mt-0.5 whitespace-pre-wrap break-words text-[12px] leading-relaxed text-ink-soft">
                  {report.resolutionNote || '管理员未填写处理说明。'}
                </p>
              </div>
            </div>
          )}
        </div>
      </div>
    </article>
  );
}
