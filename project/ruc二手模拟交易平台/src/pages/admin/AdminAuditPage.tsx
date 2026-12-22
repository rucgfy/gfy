import { useEffect, useMemo, useState } from 'react';
import { RefreshCw, ScrollText } from 'lucide-react';
import type { AdminAuditResponse, AuditLog } from '@shared/types';
import { api } from '@/lib/api';
import { cn } from '@/lib/cn';
import { formatDate, formatNumber } from '@/lib/format';
import { Button, Tabs } from '@/components/ui';
import {
  AdminAvatar,
  AdminPageHeader,
  DataTable,
  ErrorState,
  Panel,
  Pagination,
  QuietEmpty,
  SearchBox,
  type AdminTableColumn,
} from '@/components/admin/AdminKit';
import {
  AUDIT_CATEGORIES,
  auditMeta,
  auditTargetLabel,
  type AuditBadgeTone,
  type AuditCategory,
} from '@/components/admin/audit-meta';
import { useAdminResource, useAdminTitle } from '@/components/admin/hooks';

const PAGE_SIZE = 12;

const TONE_DOT: Record<AuditBadgeTone, string> = {
  green: 'bg-sage',
  red: 'bg-crimson-600',
  gold: 'bg-gold',
  blue: 'bg-sky',
  neutral: 'bg-muted',
  outline: 'bg-line-strong',
};

export default function AdminAuditPage() {
  useAdminTitle('审计日志');
  const [qInput, setQInput] = useState('');
  const [q, setQ] = useState('');
  const [category, setCategory] = useState<AuditCategory>('all');
  const [page, setPage] = useState(1);

  const { data, loading, refreshing, error, reload } = useAdminResource<AdminAuditResponse>(
    () => api<AdminAuditResponse>('/admin/audit-logs', { query: { limit: 200 } }),
    [],
  );

  const items = useMemo(() => data?.items ?? [], [data]);

  const categoryCounts = useMemo(() => {
    const counts: Record<AuditCategory, number> = {
      all: items.length,
      listing: 0,
      user: 0,
      trade: 0,
      report: 0,
      content: 0,
      other: 0,
    };
    for (const log of items) counts[auditMeta(log.action).category] += 1;
    return counts;
  }, [items]);

  const filtered = useMemo(() => {
    const keyword = q.trim().toLowerCase();
    return items.filter((log) => {
      const meta = auditMeta(log.action);
      if (category !== 'all' && meta.category !== category) return false;
      if (!keyword) return true;
      const haystack = [
        log.adminName,
        log.action,
        meta.label,
        auditTargetLabel(log.targetType),
        log.targetId == null ? '' : String(log.targetId),
        log.detail,
      ]
        .join(' ')
        .toLowerCase();
      return haystack.includes(keyword);
    });
  }, [items, q, category]);

  useEffect(() => {
    setPage(1);
  }, [q, category]);

  const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const safePage = Math.min(Math.max(1, page), totalPages);
  const pageRows = filtered.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE);
  const hasFilter = q.length > 0 || category !== 'all';

  function submitSearch() {
    setQ(qInput.trim());
    setPage(1);
  }

  function clearFilters() {
    setQInput('');
    setQ('');
    setCategory('all');
    setPage(1);
  }

  const categoryTabs = AUDIT_CATEGORIES.filter(
    (item) => item.value !== 'other' || categoryCounts.other > 0,
  ).map((item) => ({
    value: item.value,
    label: item.label,
    count: data ? categoryCounts[item.value] : undefined,
  }));

  const columns: AdminTableColumn<AuditLog>[] = [
    {
      key: 'createdAt',
      header: '时间',
      mobileLabel: '时间',
      tdClassName: 'whitespace-nowrap text-[11.5px] tabular-nums text-muted',
      cell: (log) => (
        <span title={formatDate(log.createdAt, 'YYYY年M月D日 HH:mm:ss')}>
          {formatDate(log.createdAt, 'YYYY-MM-DD HH:mm:ss')}
        </span>
      ),
    },
    {
      key: 'admin',
      header: '管理员',
      mobileLabel: '管理员',
      tdClassName: 'whitespace-nowrap',
      cell: (log) => (
        <span className="inline-flex items-center gap-2">
          <AdminAvatar user={{ id: log.adminId, nickname: log.adminName }} size="xs" />
          <span className="max-w-[96px] truncate text-[12px] text-ink-soft">{log.adminName}</span>
        </span>
      ),
    },
    {
      key: 'action',
      header: '动作',
      mobile: 'title',
      cell: (log) => {
        const meta = auditMeta(log.action);
        return (
          <div className="flex flex-col items-start gap-1">
            <span className="inline-flex items-center gap-1.5 text-[12.5px] font-medium text-ink">
              <span
                className={cn('h-1.5 w-1.5 shrink-0 rounded-full', TONE_DOT[meta.tone])}
                aria-hidden
              />
              {meta.label}
            </span>
            <code className="rounded-md border border-line/70 bg-cream/70 px-1.5 py-0.5 font-mono text-[9.5px] leading-none text-muted">
              {log.action}
            </code>
          </div>
        );
      },
    },
    {
      key: 'target',
      header: '对象',
      mobileLabel: '对象',
      tdClassName: 'whitespace-nowrap',
      cell: (log) => (
        <span className="inline-flex items-center gap-1.5 text-[11.5px] text-ink-soft">
          <span className="rounded-md border border-line/70 bg-cream/70 px-1.5 py-0.5 text-[10px] leading-none text-muted">
            {auditTargetLabel(log.targetType)}
          </span>
          {log.targetId != null ? (
            <span className="font-mono text-[10.5px] tabular-nums text-muted">#{log.targetId}</span>
          ) : (
            <span className="text-[10.5px] text-muted">—</span>
          )}
        </span>
      ),
    },
    {
      key: 'detail',
      header: '详情',
      mobile: 'stack',
      mobileLabel: '详情',
      tdClassName: 'max-w-[400px] whitespace-normal break-words text-[12px] leading-relaxed text-ink-soft',
      cell: (log) => <span>{log.detail || '—'}</span>,
    },
  ];

  const emptyState = hasFilter ? (
    <QuietEmpty
      icon={<ScrollText size={18} />}
      title="没有找到匹配的审计记录"
      description={
        q
          ? `没有包含「${q}」的记录，可以换一个关键词或清除筛选。`
          : '当前操作类别下暂无记录，切换其他类别试试。'
      }
      action={
        <Button variant="secondary" className="min-h-10" onClick={clearFilters}>
          清除筛选条件
        </Button>
      }
    />
  ) : (
    <QuietEmpty
      icon={<ScrollText size={18} />}
      title="暂无审计记录"
      description="审核、用户管理、纠纷仲裁与运营配置等管理操作都会记录在这里。"
    />
  );

  return (
    <div>
      <AdminPageHeader
        eyebrow="Audit / 审计日志"
        title="审计日志"
        description="记录每一次后台管理操作：谁在什么时间、对哪个对象做了什么。审核、用户与积分、纠纷仲裁、举报处理及运营配置均会留痕。"
        actions={
          <Button
            variant="secondary"
            className="min-h-10"
            icon={<RefreshCw size={14} />}
            loading={refreshing}
            onClick={() => reload({ silent: true })}
          >
            刷新日志
          </Button>
        }
      />

      <Panel bodyClassName="space-y-4">
        <div className="flex flex-col gap-3 xl:flex-row xl:items-center xl:justify-between">
          <Tabs
            items={categoryTabs}
            value={category}
            onChange={(value) => {
              setCategory(value as AuditCategory);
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
            placeholder="搜索管理员 / 动作 / 对象 / 详情"
            label="搜索管理员、动作、对象或详情关键字"
            className="xl:w-[292px]"
          />
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 text-[10.5px] text-muted">
          <span>
            {data ? (
              <>
                最近 <span className="font-semibold text-ink-soft">{formatNumber(items.length)}</span>{' '}
                条操作记录
                {hasFilter ? (
                  <>
                    {' '}
                    · 当前筛选 <span className="font-semibold text-ink-soft">{formatNumber(filtered.length)}</span> 条
                  </>
                ) : null}
              </>
            ) : (
              '正在读取最近的操作记录…'
            )}
          </span>
          <span className="inline-flex items-center gap-1.5">
            <ScrollText size={12} aria-hidden />
            按时间倒序 · 操作留痕不可修改
          </span>
        </div>

        {loading ? (
          <DataTable
            columns={columns}
            rows={[]}
            rowKey={(log) => log.id}
            loading
            skeletonRows={6}
            minWidthClass="min-w-[960px]"
          />
        ) : error ? (
          <ErrorState title="审计日志加载失败" message={error} onRetry={() => reload()} />
        ) : (
          <>
            <DataTable
              columns={columns}
              rows={pageRows}
              rowKey={(log) => log.id}
              minWidthClass="min-w-[960px]"
              empty={emptyState}
            />
            {filtered.length > 0 ? (
              <div className="border-t border-line/60 pt-4">
                <Pagination
                  page={safePage}
                  pageSize={PAGE_SIZE}
                  total={filtered.length}
                  onChange={setPage}
                  unit="条记录"
                />
              </div>
            ) : null}
          </>
        )}
      </Panel>
    </div>
  );
}
