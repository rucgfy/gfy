import { Link } from 'react-router-dom';
import {
  CheckCircle2,
  Coins,
  MapPin,
  Pencil,
  RotateCcw,
  Trash2,
  XCircle,
} from 'lucide-react';
import type { WantedStatus } from '@shared/constants';
import type { WantedPost } from '@shared/types';
import { Avatar, Badge, Button, VerifiedMark, WantedStatusBadge } from '@/components/ui';
import { cn } from '@/lib/cn';
import { timeAgo } from '@/lib/format';
import { wantedBudgetLong } from './catalog';

export interface WantedCardProps {
  post: WantedPost;
  index: number;
  isOwn: boolean;
  busy: boolean;
  onEdit: (post: WantedPost) => void;
  onStatus: (post: WantedPost, status: WantedStatus) => void;
  onDelete: (post: WantedPost) => void;
}

export function WantedCard({ post, index, isOwn, busy, onEdit, onStatus, onDelete }: WantedCardProps) {
  const open = post.status === 'open';

  return (
    <article
      className={cn(
        'group relative flex min-w-0 flex-col overflow-hidden rounded-[26px] border border-line/80 bg-card p-5 transition-all duration-300 hover:-translate-y-0.5 hover:border-line-strong hover:shadow-[0_28px_52px_-38px_rgba(62,39,23,.65)] sm:p-6',
        post.status === 'closed' && 'bg-cream/55',
      )}
    >
      {/* corner mark */}
      <span
        aria-hidden
        className="pointer-events-none absolute -right-10 -top-12 h-32 w-32 rounded-full bg-[radial-gradient(circle,rgba(174,133,71,.14),transparent_68%)]"
      />

      <div className="relative flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-line/70 bg-cream/70 px-2.5 py-1 text-[10.5px] font-medium leading-none text-muted">
            <span className="font-serif text-[11px] italic text-crimson-700/70">寻</span>
            No.{String(index).padStart(2, '0')}
          </span>
          <span className="inline-flex items-center rounded-full border border-line/70 bg-cream/70 px-2.5 py-1 text-[10.5px] leading-none text-ink-soft">
            {post.category.name}
          </span>
          <WantedStatusBadge status={post.status} />
        </div>
        {isOwn ? (
          <Badge tone="dark" className="gap-1">
            我的求购
          </Badge>
        ) : null}
      </div>

      <h3 className="relative mt-4 break-words font-serif text-[21px] font-bold leading-[1.42] tracking-tight text-ink sm:text-[23px]">
        {post.title}
      </h3>
      {post.description ? (
        <p className="clamp-3 relative mt-2.5 whitespace-pre-line text-[13px] leading-[1.85] text-ink-soft/85">
          {post.description}
        </p>
      ) : (
        <p className="mt-2.5 text-[12.5px] italic text-muted">这位同学没有留下更多描述，欢迎点进主页聊聊。</p>
      )}

      <div className="relative mt-5 flex flex-wrap items-center gap-2">
        <span className="inline-flex items-center gap-1.5 rounded-full bg-gold-soft/60 px-3 py-1.5 text-[12px] font-semibold leading-none text-[#775522]">
          <Coins size={13} aria-hidden /> {wantedBudgetLong(post)}
        </span>
        {post.campus ? (
          <span className="inline-flex items-center gap-1 rounded-full border border-line bg-cream/60 px-3 py-1.5 text-[11.5px] leading-none text-ink-soft">
            <MapPin size={12} aria-hidden /> {post.campus}
          </span>
        ) : (
          <span className="inline-flex items-center gap-1 rounded-full border border-line bg-cream/60 px-3 py-1.5 text-[11.5px] leading-none text-muted">
            <MapPin size={12} aria-hidden /> 校区不限
          </span>
        )}
        <span className="ml-auto text-[10.5px] text-muted">发布于 {timeAgo(post.createdAt)}</span>
      </div>

      <div className="relative mt-5 flex min-w-0 items-center gap-2 border-t border-line/70 pt-4">
        <Link
          to={`/user/${post.userId}`}
          className="flex min-w-0 items-center gap-2 transition hover:text-crimson-700"
          aria-label={`查看 ${post.user.nickname} 的主页`}
        >
          <Avatar user={post.user} size="sm" />
          <span className="truncate text-[12.5px] font-semibold text-ink-soft">{post.user.nickname}</span>
        </Link>
        {post.user.verified ? <VerifiedMark className="shrink-0" /> : null}
        <span className="hidden truncate text-[11px] text-muted sm:inline">· {post.user.school}</span>
        {post.status !== 'open' ? (
          <span className="ml-auto hidden shrink-0 text-[10.5px] text-muted sm:inline">
            {post.status === 'fulfilled' ? '已找到心仪好物' : '已关闭'}
          </span>
        ) : null}
      </div>

      {isOwn ? (
        <div className="relative mt-3.5 flex flex-wrap items-center gap-1.5 rounded-2xl border border-line/60 bg-cream/50 p-2">
          {open ? (
            <Button
              variant="soft"
              size="sm"
              className="h-10 text-[12px] sm:h-8"
              onClick={() => onStatus(post, 'fulfilled')}
              loading={busy}
              icon={<CheckCircle2 size={14} />}
            >
              标记已收到
            </Button>
          ) : (
            <Button
              variant="secondary"
              size="sm"
              className="h-10 text-[12px] sm:h-8"
              onClick={() => onStatus(post, 'open')}
              loading={busy}
              icon={<RotateCcw size={13} />}
            >
              重新开启
            </Button>
          )}
          <Button
            variant="ghost"
            size="sm"
            className="h-10 px-2.5 text-[12px] sm:h-8"
            onClick={() => onEdit(post)}
            disabled={busy}
            icon={<Pencil size={13} />}
          >
            编辑
          </Button>
          {open ? (
            <Button
              variant="ghost"
              size="sm"
              className="h-10 px-2.5 text-[12px] sm:h-8"
              onClick={() => onStatus(post, 'closed')}
              disabled={busy}
              icon={<XCircle size={13} />}
            >
              关闭
            </Button>
          ) : null}
          <button
            type="button"
            onClick={() => onDelete(post)}
            disabled={busy}
            aria-label={`删除求购：${post.title}`}
            title="删除求购"
            className="ml-auto grid h-10 w-10 place-items-center rounded-full text-muted transition hover:bg-crimson-50 hover:text-crimson-700 disabled:opacity-40 sm:h-8 sm:w-8"
          >
            <Trash2 size={14} aria-hidden />
          </button>
        </div>
      ) : null}
    </article>
  );
}
