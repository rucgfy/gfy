import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Ban,
  Coins,
  Inbox,
  MapPin,
  RefreshCw,
  ShieldCheck,
  UserCheck,
} from 'lucide-react';
import { toast } from 'sonner';
import type { AdminUser, AdminUserListResponse } from '@shared/types';
import { ApiError, api, errorMessage } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { formatDate, formatNumber } from '@/lib/format';
import {
  Alert,
  Badge,
  Button,
  Field,
  Input,
  Modal,
  PointCoin,
  Select,
  Tabs,
  Textarea,
} from '@/components/ui';
import {
  AdminAvatar,
  AdminPageHeader,
  CharCounter,
  DataTable,
  ErrorState,
  Panel,
  Pagination,
  QuietEmpty,
  SearchBox,
  type AdminTableColumn,
} from '@/components/admin/AdminKit';
import {
  handleAdminError,
  useAdminResource,
  useAdminTitle,
  useEnumParam,
} from '@/components/admin/hooks';
import { UserStatusBadge } from '@/components/admin/status';

const USER_STATUS_TABS = ['all', 'active', 'disabled'] as const;
type UserStatusTab = (typeof USER_STATUS_TABS)[number];

const STATUS_TAB_ITEMS: { value: UserStatusTab; label: string }[] = [
  { value: 'all', label: '全部用户' },
  { value: 'active', label: '正常' },
  { value: 'disabled', label: '已禁用' },
];

type RoleFilter = 'all' | 'student' | 'admin';

const PAGE_SIZE = 10;
const MAX_ADJUST = 9_999_999;
const QUICK_AMOUNTS = [50, 100, -50, -100];

type StatusChange = { user: AdminUser; next: 'active' | 'disabled' };

function UserSummaryCard({ user }: { user: AdminUser }) {
  return (
    <div className="flex items-center gap-3 rounded-2xl border border-line/70 bg-cream/45 p-3">
      <AdminAvatar user={user} size="md" />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="truncate text-[13px] font-medium text-ink">{user.nickname}</span>
          {user.role === 'admin' ? (
            <Badge tone="dark" className="px-2 py-0.5 text-[9.5px]">
              管理员
            </Badge>
          ) : null}
          <UserStatusBadge status={user.status} />
        </div>
        <div className="mt-1 truncate text-[11px] text-muted">
          {user.name} · {user.loginId}
        </div>
        <div className="mt-0.5 truncate text-[10.5px] text-muted">
          {[user.school, user.degree, user.campus].filter(Boolean).join(' · ') || '未填写院系信息'}
        </div>
      </div>
      <div className="hidden shrink-0 text-right sm:block">
        <div className="text-[9.5px] text-muted">可用积分</div>
        <div className="mt-0.5 font-serif text-[17px] font-bold tabular-nums text-ink">
          {formatNumber(user.available)}
        </div>
      </div>
    </div>
  );
}

export default function AdminUsersPage() {
  useAdminTitle('用户管理');
  const navigate = useNavigate();
  const { user: currentUser } = useAuth();

  const [status, setStatus] = useEnumParam<UserStatusTab>('status', USER_STATUS_TABS, 'all');
  const [role, setRole] = useState<RoleFilter>('all');
  const [qInput, setQInput] = useState('');
  const [q, setQ] = useState('');
  const [page, setPage] = useState(1);

  const { data, loading, refreshing, error, reload } = useAdminResource<AdminUserListResponse>(
    () =>
      api<AdminUserListResponse>('/admin/users', {
        query: { status, role, q, page, pageSize: PAGE_SIZE },
      }),
    [status, role, q, page],
  );

  // Status change dialog
  const [statusTarget, setStatusTarget] = useState<StatusChange | null>(null);
  const [statusReason, setStatusReason] = useState('');
  const [statusError, setStatusError] = useState<string | null>(null);
  const [statusSubmitting, setStatusSubmitting] = useState(false);

  // Points adjustment dialog
  const [pointsTarget, setPointsTarget] = useState<AdminUser | null>(null);
  const [pointsAmount, setPointsAmount] = useState('');
  const [pointsReason, setPointsReason] = useState('');
  const [pointsErrors, setPointsErrors] = useState<{ amount?: string; reason?: string }>({});
  const [pointsServerError, setPointsServerError] = useState<string | null>(null);
  const [pointsSubmitting, setPointsSubmitting] = useState(false);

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
    setRole('all');
    setStatus('all');
    setPage(1);
  }

  function changeRole(next: RoleFilter) {
    if (next === role) return;
    setRole(next);
    setPage(1);
  }

  /* ----------------------------- Status dialog ----------------------------- */

  function openStatus(user: AdminUser, next: 'active' | 'disabled') {
    setStatusTarget({ user, next });
    setStatusReason('');
    setStatusError(null);
  }

  function closeStatus() {
    if (statusSubmitting) return;
    setStatusTarget(null);
    setStatusReason('');
    setStatusError(null);
  }

  async function submitStatus() {
    if (!statusTarget || statusSubmitting) return;
    const { user, next } = statusTarget;
    const reason = statusReason.trim();
    if (reason.length < 2) {
      setStatusError('请填写至少 2 个字的操作原因，便于审计与通知用户');
      return;
    }
    if (reason.length > 200) {
      setStatusError('操作原因不能超过 200 个字');
      return;
    }
    setStatusError(null);
    setStatusSubmitting(true);
    try {
      await api(`/admin/users/${user.id}/status`, {
        method: 'POST',
        body: { status: next, reason },
      });
      toast.success(
        next === 'disabled'
          ? `已禁用「${user.nickname}」，其相关商品已下架`
          : `已启用「${user.nickname}」，账号恢复正常`,
      );
      setStatusTarget(null);
      setStatusReason('');

      const leavesCurrentTab =
        (status === 'active' && next === 'disabled') ||
        (status === 'disabled' && next === 'active');
      if (leavesCurrentTab && data && data.items.length <= 1 && page > 1) {
        setPage(page - 1);
      } else {
        reload({ silent: true });
      }
    } catch (err) {
      handleAdminError(err, navigate);
      if (err instanceof ApiError && (err.status === 404 || err.status === 409)) {
        setStatusTarget(null);
        reload({ silent: true });
      }
    } finally {
      setStatusSubmitting(false);
    }
  }

  /* ----------------------------- Points dialog ----------------------------- */

  function openPoints(user: AdminUser) {
    setPointsTarget(user);
    setPointsAmount('');
    setPointsReason('');
    setPointsErrors({});
    setPointsServerError(null);
  }

  function closePoints() {
    if (pointsSubmitting) return;
    setPointsTarget(null);
    setPointsErrors({});
    setPointsServerError(null);
  }

  function setQuickAmount(value: number) {
    setPointsAmount(String(value));
    setPointsErrors((prev) => ({ ...prev, amount: undefined }));
    setPointsServerError(null);
  }

  async function submitPoints() {
    if (!pointsTarget || pointsSubmitting) return;
    const normalized = pointsAmount.trim().replace(/^\+/, '');
    const amount = Number(normalized);
    const nextErrors: { amount?: string; reason?: string } = {};

    if (!/^-?\d+$/.test(normalized)) {
      nextErrors.amount = '请输入非零整数，例如 100 或 -50';
    } else if (!Number.isSafeInteger(amount) || amount === 0) {
      nextErrors.amount = '调整数量必须是非零整数';
    } else if (Math.abs(amount) > MAX_ADJUST) {
      nextErrors.amount = `单次调整绝对值不能超过 ${formatNumber(MAX_ADJUST)} 积分`;
    } else if (amount < 0 && pointsTarget.available + amount < 0) {
      nextErrors.amount = `扣除后可用积分不能为负（当前可用 ${formatNumber(pointsTarget.available)} 积分）`;
    }

    const reason = pointsReason.trim();
    if (reason.length < 2) nextErrors.reason = '请填写至少 2 个字的调整原因';
    else if (reason.length > 100) nextErrors.reason = '调整原因不能超过 100 个字';

    setPointsErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) return;

    setPointsServerError(null);
    setPointsSubmitting(true);
    try {
      await api(`/admin/users/${pointsTarget.id}/points`, {
        method: 'POST',
        body: { amount, reason },
      });
      toast.success(
        `已为「${pointsTarget.nickname}」${amount > 0 ? '发放' : '扣除'} ${formatNumber(Math.abs(amount))} 积分`,
      );
      setPointsTarget(null);
      reload({ silent: true });
    } catch (err) {
      setPointsServerError(errorMessage(err));
      handleAdminError(err, navigate);
      if (err instanceof ApiError && (err.status === 404 || err.status === 409)) {
        setPointsTarget(null);
        reload({ silent: true });
      }
    } finally {
      setPointsSubmitting(false);
    }
  }

  /* ------------------------------- Table defs ------------------------------- */

  const columns: AdminTableColumn<AdminUser>[] = [
    {
      key: 'user',
      header: '用户',
      mobile: 'title',
      cell: (user) => (
        <div className="flex items-center gap-2.5">
          <AdminAvatar user={user} size="md" />
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="truncate text-[12.5px] font-medium text-ink">
                {user.nickname}
              </span>
              {user.role === 'admin' ? (
                <Badge tone="dark" className="px-2 py-0.5 text-[9.5px]">
                  管理员
                </Badge>
              ) : null}
              {user.id === currentUser?.id ? (
                <Badge tone="gold" className="px-2 py-0.5 text-[9.5px]">
                  当前账号
                </Badge>
              ) : null}
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-x-1.5 text-[10.5px] text-muted">
              <span className="truncate">{user.name}</span>
              <span className="text-line-strong" aria-hidden>
                ·
              </span>
              <span className="font-mono">{user.loginId}</span>
            </div>
          </div>
        </div>
      ),
    },
    {
      key: 'school',
      header: '学院 / 学段 / 校区',
      mobileLabel: '学院 / 校区',
      cell: (user) => (
        <div className="min-w-0 text-[11.5px] leading-relaxed">
          <div className="max-w-[150px] truncate text-ink-soft" title={user.school}>
            {user.school || '—'}
          </div>
          <div className="mt-0.5 truncate text-[10.5px] text-muted">
            {[user.degree, user.grade].filter(Boolean).join(' · ') || '—'}
          </div>
          <div className="mt-0.5 flex items-center gap-1 text-[10.5px] text-muted">
            <MapPin size={10.5} aria-hidden />
            <span className="truncate">{user.campus || '—'}</span>
          </div>
        </div>
      ),
    },
    {
      key: 'points',
      header: '积分',
      mobileLabel: '积分',
      cell: (user) => (
        <div className="whitespace-nowrap">
          <div className="flex items-center gap-1.5">
            <PointCoin className="text-[13px]" />
            <span className="font-serif text-[15px] font-bold tabular-nums text-ink">
              {formatNumber(user.available)}
            </span>
            <span className="text-[9.5px] text-muted">可用</span>
          </div>
          <div className="mt-1 text-[10px] tabular-nums text-muted">
            冻结 {formatNumber(user.frozen)}
          </div>
        </div>
      ),
    },
    {
      key: 'activity',
      header: '发布 · 订单',
      mobileLabel: '发布 / 订单',
      cell: (user) => (
        <div className="whitespace-nowrap text-[11.5px] tabular-nums text-ink-soft">
          <div>
            发布 <span className="font-semibold text-ink">{user.listingsCount}</span> 件
          </div>
          <div className="mt-0.5 text-[10.5px] text-muted">订单 {user.ordersCount} 笔</div>
        </div>
      ),
    },
    {
      key: 'status',
      header: '状态',
      mobile: 'badge',
      tdClassName: 'whitespace-nowrap',
      cell: (user) => <UserStatusBadge status={user.status} />,
    },
    {
      key: 'createdAt',
      header: '注册时间',
      mobileLabel: '注册时间',
      tdClassName: 'whitespace-nowrap text-[11.5px] text-muted',
      cell: (user) => (
        <span title={formatDate(user.createdAt, 'YYYY年M月D日 HH:mm')}>
          {formatDate(user.createdAt, 'YYYY-MM-DD')}
        </span>
      ),
    },
    {
      key: 'actions',
      header: '操作',
      mobile: 'actions',
      thClassName: 'text-right',
      tdClassName: 'text-right',
      cell: (user) => {
        if (user.role === 'admin') {
          return (
            <span className="inline-flex items-center justify-end gap-1 text-[10.5px] text-muted">
              <ShieldCheck size={11} aria-hidden />
              {user.id === currentUser?.id ? '当前登录账号' : '管理员账号'} · 不可操作
            </span>
          );
        }
        return (
          <div className="flex flex-wrap items-center justify-end gap-1.5">
            <Button
              variant="secondary"
              size="sm"
              className="min-h-10"
              icon={<Coins size={13} />}
              onClick={() => openPoints(user)}
              aria-label={`调整用户「${user.nickname}」的积分`}
            >
              调整积分
            </Button>
            {user.status === 'active' ? (
              <Button
                variant="outline"
                size="sm"
                className="min-h-10"
                icon={<Ban size={13} />}
                onClick={() => openStatus(user, 'disabled')}
                aria-label={`禁用用户「${user.nickname}」`}
              >
                禁用
              </Button>
            ) : (
              <Button
                variant="success"
                size="sm"
                className="min-h-10"
                icon={<UserCheck size={13} />}
                onClick={() => openStatus(user, 'active')}
                aria-label={`启用用户「${user.nickname}」`}
              >
                启用
              </Button>
            )}
          </div>
        );
      },
    },
  ];

  const hasFilter = q.length > 0 || status !== 'all' || role !== 'all';

  return (
    <div>
      <AdminPageHeader
        eyebrow="Users / 用户管理"
        title="用户管理"
        description="管理学生与管理员账号，处理账号状态和积分调整。禁用与积分变动都会记录原因、通知用户并写入审计日志。"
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
          <div className="flex flex-wrap items-center gap-2.5">
            <Tabs
              items={STATUS_TAB_ITEMS.map((tab) => ({ value: tab.value, label: tab.label }))}
              value={status}
              onChange={(value) => setStatus(value as UserStatusTab)}
              className="w-fit max-w-full"
            />
            <div className="w-[124px] shrink-0">
              <Select
                value={role}
                onChange={(event) => changeRole(event.target.value as RoleFilter)}
                className="select-sm min-h-10"
                aria-label="按角色筛选"
              >
                <option value="all">全部角色</option>
                <option value="student">学生</option>
                <option value="admin">管理员</option>
              </Select>
            </div>
          </div>
          <SearchBox
            value={qInput}
            onChange={setQInput}
            onSubmit={submitSearch}
            onClear={() => {
              setQInput('');
              setQ('');
              setPage(1);
            }}
            placeholder="搜索昵称 / 姓名 / 学号 / 学院"
            label="搜索用户昵称、姓名、学号、登录账号或学院"
            className="xl:w-[300px]"
          />
        </div>

        {loading ? (
          <DataTable
            columns={columns}
            rows={[]}
            rowKey={(user) => user.id}
            loading
            skeletonRows={5}
            minWidthClass="min-w-[1000px]"
          />
        ) : error ? (
          <ErrorState title="用户列表加载失败" message={error} onRetry={() => reload()} />
        ) : data ? (
          <>
            <DataTable
              columns={columns}
              rows={data.items}
              rowKey={(user) => user.id}
              minWidthClass="min-w-[1000px]"
              empty={
                <QuietEmpty
                  icon={<Inbox size={18} />}
                  title={q ? `没有找到与「${q}」匹配的用户` : '这里还没有用户'}
                  description={
                    q
                      ? '可以尝试姓名、昵称、学号或学院等关键词。'
                      : '新注册的同学会出现在这里。'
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
                  unit="位用户"
                />
              </div>
            ) : null}
          </>
        ) : null}

      </Panel>

      {/* --------------------------- Disable / enable dialog --------------------------- */}
      <Modal
        open={statusTarget !== null}
        onClose={closeStatus}
        title={statusTarget?.next === 'disabled' ? '禁用用户' : '启用用户'}
        description={
          statusTarget
            ? statusTarget.next === 'disabled'
              ? `禁用「${statusTarget.user.nickname}」后，该用户将立即退出登录并无法继续使用平台。`
              : `恢复「${statusTarget.user.nickname}」的账号访问权限。`
            : undefined
        }
        size="md"
        footer={
          <>
            <Button
              variant="secondary"
              className="min-h-10 flex-1 sm:flex-none"
              onClick={closeStatus}
              disabled={statusSubmitting}
            >
              取消
            </Button>
            <Button
              variant={statusTarget?.next === 'disabled' ? 'danger' : 'success'}
              className="min-h-10 flex-1 sm:flex-none"
              icon={statusTarget?.next === 'disabled' ? <Ban size={14} /> : <UserCheck size={14} />}
              loading={statusSubmitting}
              onClick={() => void submitStatus()}
            >
              {statusTarget?.next === 'disabled' ? '确认禁用' : '确认启用'}
            </Button>
          </>
        }
      >
        {statusTarget ? (
          <div className="space-y-4 pb-1">
            <UserSummaryCard user={statusTarget.user} />

            {statusTarget.next === 'disabled' ? (
              <Alert tone="warning">
                <span className="font-semibold">禁用后的影响：</span>
                该用户的所有登录会话会立即失效；其名下「在售」「审核中」的商品会被自动下架，「交易中」与「已售出」的商品不受影响。恢复账号后，已下架商品不会自动重新上架，需用户自行重新上架。
              </Alert>
            ) : (
              <Alert tone="info">
                启用后该用户可重新登录。此前被下架的商品不会自动恢复上架，需要用户自行在「我的发布」中重新上架；历史订单与积分不受影响。
              </Alert>
            )}

            <Field
              label="操作原因"
              htmlFor="user-status-reason"
              required
              error={statusError ?? undefined}
              hint="2–200 字。将记录到审计日志，并随站内通知发送给用户。"
            >
              <Textarea
                id="user-status-reason"
                value={statusReason}
                onChange={(event) => {
                  setStatusReason(event.target.value);
                  if (statusError) setStatusError(null);
                }}
                maxLength={200}
                placeholder={
                  statusTarget.next === 'disabled'
                    ? '例如：多次发布违规商品，核实后暂停账号使用。'
                    : '例如：申诉核实通过，恢复账号正常使用。'
                }
                aria-invalid={Boolean(statusError)}
                style={{ minHeight: 100 }}
              />
            </Field>
            <CharCounter value={statusReason} max={200} />
          </div>
        ) : null}
      </Modal>

      {/* ------------------------------- Points dialog ------------------------------- */}
      <Modal
        open={pointsTarget !== null}
        onClose={closePoints}
        title="调整用户积分"
        description={
          pointsTarget
            ? `为「${pointsTarget.nickname}」发放或扣除积分，变动将实时计入可用余额并写入积分流水。`
            : undefined
        }
        size="md"
        footer={
          <>
            <Button
              variant="secondary"
              className="min-h-10 flex-1 sm:flex-none"
              onClick={closePoints}
              disabled={pointsSubmitting}
            >
              取消
            </Button>
            <Button
              variant="primary"
              className="min-h-10 flex-1 sm:flex-none"
              icon={<Coins size={14} />}
              loading={pointsSubmitting}
              onClick={() => void submitPoints()}
            >
              确认调整
            </Button>
          </>
        }
      >
        {pointsTarget ? (
          <PointsForm
            user={pointsTarget}
            amount={pointsAmount}
            setAmount={(value) => {
              setPointsAmount(value);
              setPointsErrors((prev) => ({ ...prev, amount: undefined }));
              setPointsServerError(null);
            }}
            onQuickAmount={setQuickAmount}
            reason={pointsReason}
            setReason={(value) => {
              setPointsReason(value);
              setPointsErrors((prev) => ({ ...prev, reason: undefined }));
              setPointsServerError(null);
            }}
            errors={pointsErrors}
            serverError={pointsServerError}
          />
        ) : null}
      </Modal>
    </div>
  );
}

function PointsForm({
  user,
  amount,
  setAmount,
  onQuickAmount,
  reason,
  setReason,
  errors,
  serverError,
}: {
  user: AdminUser;
  amount: string;
  setAmount: (value: string) => void;
  onQuickAmount: (value: number) => void;
  reason: string;
  setReason: (value: string) => void;
  errors: { amount?: string; reason?: string };
  serverError: string | null;
}) {
  const normalized = amount.trim().replace(/^\+/, '');
  const numeric = /^-?\d+$/.test(normalized) ? Number(normalized) : NaN;
  const validPreview = Number.isSafeInteger(numeric) && numeric !== 0;
  const after = validPreview ? user.available + numeric : user.available;
  const willOverdraw = validPreview && after < 0;
  const willDeduct = validPreview && numeric < 0 && !willOverdraw;

  return (
    <div className="space-y-4 pb-1">
      <UserSummaryCard user={user} />

      <div>
        <Field
          label="调整数量"
          htmlFor="user-points-amount"
          required
          error={errors.amount}
          hint="正数为发放，负数为扣除；必须是非零整数。"
        >
          <Input
            id="user-points-amount"
            type="text"
            inputMode="numeric"
            autoComplete="off"
            value={amount}
            onChange={(event) => setAmount(event.target.value)}
            placeholder="例如 100 或 -50"
            aria-invalid={Boolean(errors.amount)}
          />
        </Field>
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <span className="text-[10.5px] text-muted">快捷金额</span>
          {QUICK_AMOUNTS.map((value) => (
            <button
              key={value}
              type="button"
              onClick={() => onQuickAmount(value)}
              className={
                amount.trim() === String(value)
                  ? 'inline-flex h-10 items-center rounded-full border border-ink bg-ink px-3.5 text-[11px] font-semibold tabular-nums text-cream transition'
                  : 'inline-flex h-10 items-center rounded-full border border-line bg-cream/60 px-3.5 text-[11px] font-medium tabular-nums text-ink-soft transition hover:border-line-strong hover:bg-card'
              }
            >
              {value > 0 ? '+' : ''}
              {value}
            </button>
          ))}
          <button
            type="button"
            onClick={() => setAmount('')}
            className="inline-flex h-10 items-center rounded-full px-3 text-[10.5px] text-muted transition hover:bg-ink/5 hover:text-ink"
          >
            清空
          </button>
        </div>
      </div>

      <div
        className={
          willOverdraw
            ? 'flex items-center justify-between gap-4 rounded-2xl border border-crimson-200 bg-crimson-50/60 p-3.5'
            : 'flex items-center justify-between gap-4 rounded-2xl border border-line/70 bg-cream/45 p-3.5'
        }
      >
        <div>
          <div className="text-[10px] text-muted">当前可用积分</div>
          <div className="mt-1 flex items-center gap-1.5">
            <PointCoin className="text-[13px]" />
            <span className="font-serif text-[19px] font-bold tabular-nums text-ink">
              {formatNumber(user.available)}
            </span>
          </div>
        </div>
        <span className="text-[16px] text-muted" aria-hidden>
          →
        </span>
        <div className="text-right">
          <div className="text-[10px] text-muted">调整后可用积分</div>
          <div className="mt-1 flex items-center justify-end gap-1.5">
            <PointCoin className="text-[13px]" />
            <span
              className={
                willOverdraw || willDeduct
                  ? 'font-serif text-[19px] font-bold tabular-nums text-crimson-700'
                  : 'font-serif text-[19px] font-bold tabular-nums text-sage'
              }
            >
              {formatNumber(after)}
            </span>
          </div>
        </div>
      </div>

      {validPreview ? (
        willOverdraw ? (
          <Alert tone="error">调整后可用积分将为负数，无法提交。请减少扣除数量。</Alert>
        ) : (
          <Alert tone={numeric > 0 ? 'info' : 'warning'}>
            {numeric > 0
              ? `本次将向「${user.nickname}」发放 ${formatNumber(numeric)} 积分，由系统增发并计入可用余额。`
              : `本次将从「${user.nickname}」的可用余额中扣除 ${formatNumber(Math.abs(numeric))} 积分；余额不足时无法扣减。`}
            操作会立即生效、通知用户并写入审计日志。
          </Alert>
        )
      ) : (
        <Alert tone="info">
          积分调整会立即计入用户可用余额，并写入积分流水；请确认数量与原因无误。
        </Alert>
      )}

      <div>
        <Field
          label="调整原因"
          htmlFor="user-points-reason"
          required
          error={errors.reason}
          hint="2–100 字。将写入积分流水备注、审计日志，并随站内通知发送给用户。"
        >
          <Textarea
            id="user-points-reason"
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            maxLength={100}
            placeholder="例如：校园活动志愿服务奖励；或：误操作补扣，已与用户确认。"
            aria-invalid={Boolean(errors.reason)}
            style={{ minHeight: 92 }}
          />
        </Field>
        <CharCounter value={reason} max={100} />
      </div>

      {serverError ? <Alert tone="error">{serverError}</Alert> : null}
    </div>
  );
}
