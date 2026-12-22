import type { ReactNode } from 'react';
import type { DisputeStatus, ReportStatus } from '@shared/constants';
import type { UserStatus } from '@shared/types';
import { cn } from '@/lib/cn';
import { Badge } from '@/components/ui';

type Tone = 'neutral' | 'red' | 'green' | 'gold' | 'blue' | 'dark' | 'outline';

function Dot() {
  return <span className="h-1.5 w-1.5 rounded-full bg-current opacity-80" aria-hidden />;
}

const DISPUTE_META: Record<DisputeStatus, { label: string; tone: Tone }> = {
  open: { label: '待处理', tone: 'gold' },
  resolved_refund: { label: '已退款', tone: 'blue' },
  resolved_release: { label: '已放款', tone: 'green' },
};

export function DisputeStatusBadge({ status }: { status: DisputeStatus }) {
  const meta = DISPUTE_META[status] ?? { label: status, tone: 'neutral' as Tone };
  return (
    <Badge tone={meta.tone}>
      <Dot />
      {meta.label}
    </Badge>
  );
}

const REPORT_META: Record<ReportStatus, { label: string; tone: Tone }> = {
  pending: { label: '待处理', tone: 'gold' },
  resolved: { label: '已处理', tone: 'green' },
  dismissed: { label: '已驳回', tone: 'neutral' },
};

export function ReportStatusBadge({ status }: { status: ReportStatus }) {
  const meta = REPORT_META[status] ?? { label: status, tone: 'neutral' as Tone };
  return (
    <Badge tone={meta.tone}>
      <Dot />
      {meta.label}
    </Badge>
  );
}

const USER_META: Record<UserStatus, { label: string; tone: Tone }> = {
  active: { label: '正常', tone: 'green' },
  disabled: { label: '已禁用', tone: 'red' },
};

export function UserStatusBadge({ status }: { status: UserStatus }) {
  const meta = USER_META[status] ?? { label: status, tone: 'neutral' as Tone };
  return (
    <Badge tone={meta.tone}>
      <Dot />
      {meta.label}
    </Badge>
  );
}

/** Tiny inline note chip used inside cards/modals. */
export function NoteChip({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-full border border-line/80 bg-cream/70 px-2 py-1 text-[10px] font-medium leading-none text-muted',
        className,
      )}
    >
      {children}
    </span>
  );
}
