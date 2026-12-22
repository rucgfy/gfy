import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type RefObject,
} from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  ArrowDown,
  ArrowRight,
  ChevronLeft,
  ExternalLink,
  MessageCircle,
  MessagesSquare,
  RefreshCw,
  Send,
  Sparkles,
  WifiOff,
} from 'lucide-react';
import { toast } from 'sonner';
import type { ConversationDetail, ConversationSummary, Message } from '@shared/types';
import { QUICK_REPLIES } from '@shared/constants';
import {
  Avatar,
  Button,
  EmptyState,
  ListingStatusBadge,
  Points,
  Skeleton,
  VerifiedMark,
} from '@/components/ui';
import { api, errorMessage } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { cn } from '@/lib/cn';
import { formatDate, timeAgo } from '@/lib/format';
import { RefreshButton, SafeImage, TradeErrorState } from '@/components/trade/shared';

/* -------------------------------------------------------------------------- */
/* Helpers                                                                    */
/* -------------------------------------------------------------------------- */

function mergeMessages(current: Message[], incoming: Message[]): Message[] {
  const map = new Map<number, Message>();
  for (const message of current) map.set(message.id, message);
  for (const message of incoming) map.set(message.id, message);
  return [...map.values()].sort((a, b) => a.id - b.id);
}

function dayDividerLabel(iso: string, todayKey: string, yesterdayKey: string): string {
  const key = formatDate(iso, 'YYYY-MM-DD');
  if (key === todayKey) return '今天';
  if (key === yesterdayKey) return '昨天';
  const year = formatDate(iso, 'YYYY');
  return year === todayKey.slice(0, 4) ? formatDate(iso, 'M月D日') : formatDate(iso, 'YYYY年M月D日');
}

/* -------------------------------------------------------------------------- */
/* Conversation list item                                                     */
/* -------------------------------------------------------------------------- */

function ConversationItem({
  conversation,
  active,
}: {
  conversation: ConversationSummary;
  active: boolean;
}) {
  const last = conversation.lastMessage;
  const hasUnread = conversation.unreadCount > 0;

  return (
    <li>
      <Link
        to={`/messages/${conversation.id}`}
        aria-current={active ? 'page' : undefined}
        className={cn(
          'group relative flex gap-3 rounded-2xl px-3 py-3 transition-colors',
          active ? 'bg-crimson-50/75' : 'hover:bg-cream/70',
        )}
      >
        {active ? (
          <span className="absolute bottom-3 left-0 top-3 w-[3px] rounded-full bg-crimson-600" aria-hidden />
        ) : null}
        <div className="relative shrink-0">
          <Avatar user={conversation.otherUser} size="md" />
          {hasUnread ? (
            <span className="absolute -right-1 -top-1 grid min-w-[17px] place-items-center rounded-full border-2 border-card bg-crimson-600 px-1 text-[9px] font-bold leading-[15px] text-white">
              {conversation.unreadCount > 99 ? '99+' : conversation.unreadCount}
            </span>
          ) : null}
        </div>

        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <span
              className={cn(
                'truncate text-[13px] font-semibold',
                active ? 'text-crimson-800' : 'text-ink',
              )}
            >
              {conversation.otherUser.nickname}
            </span>
            {conversation.otherUser.verified ? <VerifiedMark className="shrink-0 scale-90" /> : null}
            <span className="ml-auto shrink-0 text-[10px] tabular-nums text-muted">
              {timeAgo(last?.createdAt ?? conversation.updatedAt)}
            </span>
          </div>

          <div className="mt-1 flex items-center gap-1.5 text-[11px] text-muted">
            <SafeImage
              src={conversation.listing.images[0]}
              alt={conversation.listing.title}
              className="h-4 w-4 shrink-0 rounded-[4px] object-cover"
            />
            <span className="truncate">{conversation.listing.title}</span>
          </div>

          <p
            className={cn(
              'mt-1 truncate text-[11.5px] leading-relaxed',
              hasUnread ? 'font-medium text-ink-soft' : 'text-muted',
            )}
          >
            {last
              ? `${last.isMine ? '我：' : ''}${last.kind === 'system' ? '[系统消息] ' : ''}${last.content}`
              : '还没有消息，打个招呼吧'}
          </p>
        </div>
      </Link>
    </li>
  );
}

/* -------------------------------------------------------------------------- */
/* Chat pane (only rendered with a loaded conversation)                       */
/* -------------------------------------------------------------------------- */

interface ChatPaneProps {
  detail: ConversationDetail;
  input: string;
  sending: boolean;
  hasNewBelow: boolean;
  scrollRef: RefObject<HTMLDivElement | null>;
  inputRef: RefObject<HTMLTextAreaElement | null>;
  onInputChange: (value: string) => void;
  onKeyDown: (event: ReactKeyboardEvent<HTMLTextAreaElement>) => void;
  onSend: () => void;
  onScroll: () => void;
  onScrollToBottom: () => void;
  onQuickReply: (text: string) => void;
  onBack: () => void;
}

function ChatPane({
  detail,
  input,
  sending,
  hasNewBelow,
  scrollRef,
  inputRef,
  onInputChange,
  onKeyDown,
  onSend,
  onScroll,
  onScrollToBottom,
  onQuickReply,
  onBack,
}: ChatPaneProps) {
  const todayKey = formatDate(new Date().toISOString(), 'YYYY-MM-DD');
  const yesterdayKey = formatDate(new Date(Date.now() - 86400000).toISOString(), 'YYYY-MM-DD');
  const messages = detail.messages;

  return (
    <>
      {/* Header */}
      <header className="shrink-0 border-b border-line/70 bg-card">
        <div className="flex items-center gap-2.5 px-3 py-3 sm:gap-3 sm:px-5">
          <button
            type="button"
            onClick={onBack}
            aria-label="返回会话列表"
            className="grid h-10 w-10 shrink-0 place-items-center rounded-full text-ink-soft transition hover:bg-cream md:hidden"
          >
            <ChevronLeft size={20} aria-hidden />
          </button>
          <Link
            to={`/user/${detail.otherUser.id}`}
            className="flex min-w-0 items-center gap-2.5 rounded-2xl transition hover:opacity-90"
            title="查看对方主页"
          >
            <Avatar user={detail.otherUser} size="md" />
            <div className="min-w-0">
              <div className="flex items-center gap-1.5">
                <span className="truncate font-serif text-[16px] font-bold text-ink">
                  {detail.otherUser.nickname}
                </span>
                {detail.otherUser.verified ? <VerifiedMark /> : null}
              </div>
              <p className="mt-0.5 truncate text-[10.5px] text-muted">
                {[detail.otherUser.school, detail.otherUser.degree, detail.otherUser.campus]
                  .filter(Boolean)
                  .join(' · ') || '中国人民大学'}
              </p>
            </div>
          </Link>
          <Link
            to={`/user/${detail.otherUser.id}`}
            className="ml-auto inline-flex min-h-[36px] shrink-0 items-center gap-1 rounded-full px-2.5 text-[11.5px] font-medium text-ink-soft transition hover:bg-cream hover:text-crimson-700"
          >
            主页
            <ExternalLink size={12} aria-hidden />
          </Link>
        </div>

        <div className="flex items-center gap-3 border-t border-line/60 bg-cream/50 px-4 py-2.5 sm:px-5">
          <Link
            to={`/item/${detail.listing.id}`}
            className="flex min-w-0 flex-1 items-center gap-2.5 rounded-xl transition hover:opacity-90"
            title="查看商品详情"
          >
            <SafeImage
              src={detail.listing.images[0]}
              alt={detail.listing.title}
              className="h-10 w-10 shrink-0 rounded-[11px] object-cover"
            />
            <div className="min-w-0">
              <p className="clamp-1 font-serif text-[13px] font-semibold text-ink">
                {detail.listing.title}
              </p>
              <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5">
                <Points value={detail.listing.pricePoints} size="sm" />
                <ListingStatusBadge status={detail.listing.status} />
              </div>
            </div>
          </Link>
          <span className="hidden shrink-0 sm:inline-flex">
            <Link
              to={`/item/${detail.listing.id}`}
              className="btn btn-secondary btn-sm min-h-[36px]"
            >
              查看商品
              <ExternalLink size={12} aria-hidden />
            </Link>
          </span>
        </div>
      </header>

      {/* Messages */}
      <div className="relative min-h-0 flex-1 bg-cream/35">
        <div
          ref={scrollRef}
          onScroll={onScroll}
          role="log"
          aria-live="polite"
          aria-label={`与 ${detail.otherUser.nickname} 的聊天记录`}
          className="h-full overflow-y-auto px-4 py-4 sm:px-6 sm:py-5"
          style={{
            backgroundImage:
              'radial-gradient(circle at 12% 0%, rgba(240,226,200,.42), transparent 42%), radial-gradient(circle at 100% 100%, rgba(155,28,44,.045), transparent 42%)',
          }}
        >
          {messages.length === 0 ? (
            <div className="flex h-full min-h-[220px] flex-col items-center justify-center gap-2 px-6 text-center">
              <span className="grid h-12 w-12 place-items-center rounded-2xl border border-line bg-card text-crimson-600 shadow-[0_10px_24px_-18px_rgba(62,39,23,.5)]">
                <MessageCircle size={20} aria-hidden />
              </span>
              <p className="mt-1 font-serif text-[16px] font-bold text-ink">还没有消息，打个招呼吧</p>
              <p className="max-w-xs text-xs leading-relaxed text-muted">
                问问成色、约个面交时间，或者点下方的快捷回复开始对话。
              </p>
            </div>
          ) : (
            <div className="space-y-2.5">
              {messages.map((message, index) => {
                const previous = messages[index - 1];
                const showDay =
                  !previous ||
                  formatDate(previous.createdAt, 'YYYY-MM-DD') !==
                    formatDate(message.createdAt, 'YYYY-MM-DD');

                if (message.kind === 'system') {
                  return (
                    <div key={message.id}>
                      {showDay ? (
                        <div className="my-4 flex items-center gap-3">
                          <span className="h-px flex-1 bg-line/60" aria-hidden />
                          <span className="text-[10px] font-medium tracking-wide text-muted">
                            {dayDividerLabel(message.createdAt, todayKey, yesterdayKey)}
                          </span>
                          <span className="h-px flex-1 bg-line/60" aria-hidden />
                        </div>
                      ) : null}
                      <div className="my-2 flex justify-center">
                        <span className="rounded-full bg-[#f0ebe2] px-3 py-1 text-[10.5px] text-muted">
                          {message.content}
                        </span>
                      </div>
                    </div>
                  );
                }

                const mine = Boolean(message.isMine);
                const gapMs = previous
                  ? new Date(message.createdAt).getTime() - new Date(previous.createdAt).getTime()
                  : Infinity;
                const showAvatar =
                  !mine && (!previous || previous.senderId !== message.senderId || showDay || gapMs > 5 * 60 * 1000);

                return (
                  <div key={message.id}>
                    {showDay ? (
                      <div className="my-4 flex items-center gap-3">
                        <span className="h-px flex-1 bg-line/60" aria-hidden />
                        <span className="text-[10px] font-medium tracking-wide text-muted">
                          {dayDividerLabel(message.createdAt, todayKey, yesterdayKey)}
                        </span>
                        <span className="h-px flex-1 bg-line/60" aria-hidden />
                      </div>
                    ) : null}
                    <div className={cn('flex gap-2.5', mine ? 'justify-end' : 'justify-start')}>
                      {!mine ? (
                        showAvatar ? (
                          <Avatar user={detail.otherUser} size={30} className="mt-auto shrink-0" />
                        ) : (
                          <span className="w-[30px] shrink-0" aria-hidden />
                        )
                      ) : null}
                      <div
                        className={cn(
                          'flex max-w-[82%] flex-col sm:max-w-[72%]',
                          mine ? 'items-end' : 'items-start',
                        )}
                      >
                        <div
                          className={cn(
                            'whitespace-pre-wrap break-words px-4 py-2.5 text-[13.5px] leading-[1.7] [overflow-wrap:anywhere]',
                            mine
                              ? 'rounded-[18px] rounded-br-[6px] bg-gradient-to-br from-crimson-600 to-crimson-800 text-[#fffaf2] shadow-[0_14px_26px_-18px_rgba(126,21,35,.85)]'
                              : 'rounded-[18px] rounded-bl-[6px] border border-line/80 bg-card text-ink shadow-[0_14px_26px_-22px_rgba(62,39,23,.45)]',
                          )}
                        >
                          {message.content}
                        </div>
                        <span
                          className="mt-1 px-1 text-[10px] tabular-nums text-muted"
                          title={formatDate(message.createdAt, 'YYYY年M月D日 HH:mm:ss')}
                        >
                          {formatDate(message.createdAt, 'HH:mm')}
                          {mine ? (message.readAt ? ' · 已读' : ' · 已发送') : ''}
                        </span>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {hasNewBelow ? (
          <button
            type="button"
            onClick={onScrollToBottom}
            className="absolute bottom-3 right-4 inline-flex h-9 items-center gap-1.5 rounded-full bg-ink px-3.5 text-[11.5px] font-medium text-cream shadow-[0_14px_26px_-16px_rgba(34,28,23,.9)] transition hover:bg-[#332a22]"
          >
            <ArrowDown size={13} aria-hidden />
            有新消息
          </button>
        ) : null}
      </div>

      {/* Composer */}
      <div className="shrink-0 border-t border-line/70 bg-card px-3 pb-3 pt-2.5 sm:px-5 sm:pb-4">
        <div className="no-scrollbar -mx-1 mb-2.5 flex items-center gap-1.5 overflow-x-auto px-1">
          <span className="hidden shrink-0 items-center gap-1 text-[10.5px] text-muted sm:inline-flex">
            <Sparkles size={11.5} aria-hidden />
            快捷回复
          </span>
          {QUICK_REPLIES.map((reply) => (
            <button
              key={reply}
              type="button"
              onClick={() => onQuickReply(reply)}
              className="inline-flex h-9 shrink-0 items-center rounded-full border border-line bg-cream/60 px-3 text-[11.5px] text-ink-soft transition hover:border-line-strong hover:bg-card hover:text-ink"
            >
              {reply}
            </button>
          ))}
        </div>

        <div className="flex items-end gap-2 rounded-[20px] border border-line bg-cream/50 p-1.5 pl-2.5 transition focus-within:border-crimson-300 focus-within:bg-card focus-within:ring-4 focus-within:ring-crimson-600/[0.06]">
          <textarea
            ref={inputRef}
            value={input}
            onChange={(event) => onInputChange(event.target.value)}
            onKeyDown={onKeyDown}
            rows={1}
            maxLength={1000}
            placeholder={`给 ${detail.otherUser.nickname} 发消息…`}
            aria-label="输入消息"
            className="max-h-[120px] min-h-[42px] min-w-0 flex-1 resize-none bg-transparent px-1 py-2.5 text-[13.5px] leading-relaxed text-ink outline-none placeholder:text-muted/70"
          />
          <Button
            onClick={onSend}
            disabled={!input.trim()}
            loading={sending}
            size="icon"
            aria-label="发送消息"
            className="h-11 w-11 shrink-0"
          >
            <Send size={17} aria-hidden />
          </Button>
        </div>
        <div className="mt-1.5 flex items-center justify-between gap-2 px-1 text-[10px] text-muted">
          <span>Enter 发送 · Shift + Enter 换行</span>
          <span className={cn('tabular-nums', input.length > 900 && 'text-crimson-700')}>
            {input.length}/1000
          </span>
        </div>
      </div>
    </>
  );
}

/* -------------------------------------------------------------------------- */
/* Skeletons                                                                  */
/* -------------------------------------------------------------------------- */

function PanelSkeleton() {
  return (
    <div className="mt-6 flex h-[calc(100dvh-250px)] max-h-[760px] min-h-[460px] flex-col overflow-hidden rounded-[26px] border border-line bg-card sm:min-h-[540px] md:grid md:grid-cols-[304px_minmax(0,1fr)] lg:grid-cols-[330px_minmax(0,1fr)]">
      <div className="flex flex-col border-line/70 md:border-r">
        <div className="border-b border-line/70 px-4 py-4">
          <Skeleton className="h-4 w-20" />
          <Skeleton className="mt-2 h-3 w-28" />
        </div>
        <div className="space-y-4 p-4">
          {[0, 1, 2, 3, 4].map((item) => (
            <div key={item} className="flex gap-3">
              <Skeleton className="h-10 w-10 shrink-0 rounded-full" />
              <div className="min-w-0 flex-1 space-y-2">
                <Skeleton className="h-3.5 w-2/5" />
                <Skeleton className="h-3 w-4/5" />
                <Skeleton className="h-3 w-3/5" />
              </div>
            </div>
          ))}
        </div>
      </div>
      <div className="hidden min-w-0 flex-col md:flex">
        <div className="flex items-center gap-3 border-b border-line/70 px-5 py-4">
          <Skeleton className="h-10 w-10 rounded-full" />
          <div className="space-y-2">
            <Skeleton className="h-4 w-28" />
            <Skeleton className="h-3 w-40" />
          </div>
        </div>
        <div className="flex-1 space-y-4 p-5">
          <Skeleton className="ml-auto h-12 w-2/5 rounded-[18px]" />
          <Skeleton className="h-14 w-1/2 rounded-[18px]" />
          <Skeleton className="ml-auto h-10 w-1/3 rounded-[18px]" />
        </div>
        <div className="border-t border-line/70 p-4">
          <Skeleton className="h-11 w-full rounded-full" />
        </div>
      </div>
    </div>
  );
}

function ChatPaneSkeleton() {
  return (
    <div className="flex h-full min-h-0 flex-col" aria-busy="true" aria-label="正在加载聊天记录">
      <div className="flex items-center gap-3 border-b border-line/70 px-4 py-4 sm:px-5">
        <Skeleton className="h-10 w-10 rounded-full" />
        <div className="space-y-2">
          <Skeleton className="h-4 w-28" />
          <Skeleton className="h-3 w-40" />
        </div>
      </div>
      <div className="flex-1 space-y-4 px-5 py-5">
        <Skeleton className="ml-auto h-12 w-2/5 rounded-[18px]" />
        <Skeleton className="h-14 w-1/2 rounded-[18px]" />
        <Skeleton className="ml-auto h-10 w-1/3 rounded-[18px]" />
        <Skeleton className="h-10 w-2/5 rounded-[18px]" />
      </div>
      <div className="border-t border-line/70 p-4">
        <Skeleton className="h-11 w-full rounded-full" />
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Page                                                                       */
/* -------------------------------------------------------------------------- */

export default function MessagesPage() {
  const params = useParams<{ conversationId?: string }>();
  const rawId = params.conversationId;
  const numericId = rawId && /^\d+$/.test(rawId) ? Number(rawId) : NaN;
  const activeId = Number.isInteger(numericId) && numericId > 0 ? numericId : null;
  const badParam = Boolean(rawId) && activeId === null;
  const navigate = useNavigate();
  const { refreshBadges } = useAuth();

  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [listLoading, setListLoading] = useState(true);
  const [listError, setListError] = useState<string | null>(null);
  const [listRefreshing, setListRefreshing] = useState(false);

  const [detail, setDetail] = useState<ConversationDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [hasNewBelow, setHasNewBelow] = useState(false);

  const activeIdRef = useRef<number | null>(activeId);
  activeIdRef.current = activeId;
  const detailSeqRef = useRef(0);
  const scrollRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const atBottomRef = useRef(true);
  const prevLastIdRef = useRef(0);
  const forceScrollRef = useRef(true);

  /* ------------------------------ conversation list ------------------------------ */

  const loadConversations = useCallback(async (silent = false): Promise<void> => {
    if (!silent) {
      setListLoading(true);
      setListError(null);
    }
    try {
      const data = await api<{ items: ConversationSummary[] }>('/conversations');
      setConversations(
        data.items.map((item) =>
          activeIdRef.current === item.id ? { ...item, unreadCount: 0 } : item,
        ),
      );
      setListError(null);
    } catch (err) {
      if (!silent) setListError(errorMessage(err));
    } finally {
      if (!silent) setListLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadConversations();
  }, [loadConversations]);

  /* --------------------------------- detail load -------------------------------- */

  const loadDetail = useCallback(
    async (conversationId: number, mode: 'initial' | 'silent'): Promise<void> => {
      const seq = ++detailSeqRef.current;
      if (mode === 'initial') {
        setDetailLoading(true);
        setDetailError(null);
      }
      try {
        const data = await api<{ conversation: ConversationDetail }>(`/conversations/${conversationId}`);
        if (seq !== detailSeqRef.current || activeIdRef.current !== conversationId) return;
        setDetail((prev) => {
          if (prev && prev.id === data.conversation.id) {
            return {
              ...data.conversation,
              messages: mergeMessages(prev.messages, data.conversation.messages),
            };
          }
          return data.conversation;
        });
        setDetailError(null);
        setConversations((prev) =>
          prev.map((item) => (item.id === conversationId ? { ...item, unreadCount: 0 } : item)),
        );
        void refreshBadges();
      } catch (err) {
        if (seq !== detailSeqRef.current) return;
        if (mode === 'initial') {
          setDetail(null);
          setDetailError(errorMessage(err));
        }
      } finally {
        if (mode === 'initial' && seq === detailSeqRef.current) setDetailLoading(false);
      }
    },
    [refreshBadges],
  );

  /* Reset local state whenever the active conversation changes */
  useEffect(() => {
    activeIdRef.current = activeId;
    forceScrollRef.current = true;
    prevLastIdRef.current = 0;
    atBottomRef.current = true;
    setHasNewBelow(false);
    setInput('');
    setSending(false);
    setDetail(null);
    setDetailError(null);
    if (activeId === null) {
      setDetailLoading(false);
      if (badParam) setDetailError('会话编号不正确，请返回消息列表重新选择。');
      return;
    }
    void loadDetail(activeId, 'initial');
  }, [activeId, badParam, loadDetail]);

  /* Poll the open conversation every 4.5s while the tab is visible */
  useEffect(() => {
    if (activeId === null) return;
    let cancelled = false;
    const tick = async () => {
      if (document.visibilityState !== 'visible') return;
      try {
        const data = await api<{ conversation: ConversationDetail }>(`/conversations/${activeId}`);
        if (cancelled || activeIdRef.current !== activeId) return;
        setDetail((prev) => {
          if (!prev || prev.id !== data.conversation.id) return prev;
          return {
            ...data.conversation,
            messages: mergeMessages(prev.messages, data.conversation.messages),
          };
        });
        const last = data.conversation.messages[data.conversation.messages.length - 1] ?? null;
        setConversations((prev) =>
          prev.map((item) =>
            item.id === activeId
              ? {
                  ...item,
                  unreadCount: 0,
                  ...(last ? { lastMessage: last, updatedAt: last.createdAt } : {}),
                }
              : item,
          ),
        );
        void refreshBadges();
      } catch {
        // Silent polling failure: keep the current view and retry on the next tick.
      }
    };
    const timer = window.setInterval(tick, 4500);
    const onVisible = () => {
      if (document.visibilityState === 'visible') void tick();
    };
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, [activeId, refreshBadges]);

  /* Poll the conversation list less often (keeps previews & unread counts fresh) */
  useEffect(() => {
    let cancelled = false;
    const tick = async () => {
      if (document.visibilityState !== 'visible') return;
      try {
        const data = await api<{ items: ConversationSummary[] }>('/conversations');
        if (cancelled) return;
        setConversations(
          data.items.map((item) =>
            activeIdRef.current === item.id ? { ...item, unreadCount: 0 } : item,
          ),
        );
      } catch {
        // Keep the current list on silent failure.
      }
    };
    const timer = window.setInterval(tick, 9000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, []);

  /* Auto-grow the textarea */
  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 120)}px`;
  }, [input]);

  /* Scroll handling */
  const activeDetail = detail && detail.id === activeId ? detail : null;
  const lastId = activeDetail?.messages.length
    ? activeDetail.messages[activeDetail.messages.length - 1].id
    : 0;

  useLayoutEffect(() => {
    if (!activeDetail) return;
    if (forceScrollRef.current) {
      forceScrollRef.current = false;
      prevLastIdRef.current = lastId;
      const el = scrollRef.current;
      if (el) el.scrollTop = el.scrollHeight;
      atBottomRef.current = true;
      setHasNewBelow(false);
      return;
    }
    if (lastId !== prevLastIdRef.current) {
      prevLastIdRef.current = lastId;
      const last = activeDetail.messages[activeDetail.messages.length - 1];
      const el = scrollRef.current;
      if (last?.isMine || atBottomRef.current) {
        if (el) el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
        atBottomRef.current = true;
        setHasNewBelow(false);
      } else {
        setHasNewBelow(true);
      }
    }
  }, [activeDetail, lastId]);

  function handleScroll() {
    const el = scrollRef.current;
    if (!el) return;
    const near = el.scrollHeight - el.scrollTop - el.clientHeight < 90;
    atBottomRef.current = near;
    if (near) setHasNewBelow(false);
  }

  function scrollToBottom() {
    const el = scrollRef.current;
    if (!el) return;
    el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
    atBottomRef.current = true;
    setHasNewBelow(false);
  }

  /* ---------------------------------- sending ---------------------------------- */

  async function handleSend() {
    if (activeId === null || sending) return;
    const content = input.trim();
    if (!content) return;
    if (content.length > 1000) {
      toast.error('消息不能超过 1000 个字，请精简后再发送');
      return;
    }
    const targetId = activeId;
    setSending(true);
    try {
      const res = await api<{ message: Message }>(`/conversations/${targetId}/messages`, {
        method: 'POST',
        body: { content },
      });
      if (activeIdRef.current !== targetId) return;
      setDetail((prev) =>
        prev && prev.id === targetId
          ? { ...prev, messages: mergeMessages(prev.messages, [res.message]) }
          : prev,
      );
      setConversations((prev) => {
        const target = prev.find((item) => item.id === targetId);
        if (!target) return prev;
        return [
          {
            ...target,
            lastMessage: res.message,
            updatedAt: res.message.createdAt,
            unreadCount: 0,
          },
          ...prev.filter((item) => item.id !== targetId),
        ];
      });
      setInput('');
      window.requestAnimationFrame(() => inputRef.current?.focus());
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setSending(false);
    }
  }

  function handleInputKeyDown(event: ReactKeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey) {
      if (event.nativeEvent.isComposing) return;
      event.preventDefault();
      void handleSend();
    }
  }

  function applyQuickReply(text: string) {
    setInput(text);
    window.requestAnimationFrame(() => {
      const el = inputRef.current;
      if (!el) return;
      el.focus();
      el.setSelectionRange(text.length, text.length);
    });
  }

  async function handleRefreshAll() {
    if (listRefreshing) return;
    setListRefreshing(true);
    await loadConversations(true);
    if (activeId !== null) await loadDetail(activeId, 'silent');
    setListRefreshing(false);
  }

  const unreadTotal = conversations.reduce((sum, item) => sum + (item.unreadCount || 0), 0);

  /* ---------------------------------- render ---------------------------------- */

  return (
    <div className={cn('pb-10', activeId ? 'pt-4 md:pt-10' : 'pt-7 sm:pt-10')}>
      <div className="shell">
        <header
          className={cn(
            'flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between',
            activeId !== null && 'hidden md:flex',
          )}
        >
          <div className="min-w-0">
            <p className="eyebrow mb-2.5">MESSAGES · 消息</p>
            <h1 className="text-balance font-serif text-[28px] font-bold leading-tight tracking-tight text-ink sm:text-[36px]">
              把话说开，把好物交接好
            </h1>
            <p className="mt-2.5 max-w-xl text-[13px] leading-relaxed text-muted sm:text-sm">
              关于商品、面交和细节，都在这里慢慢说。会话每隔几秒自动同步，未读提醒会出现在右上角的小铃铛。
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            {unreadTotal > 0 ? (
              <span className="inline-flex h-10 items-center gap-1.5 rounded-full border border-crimson-100 bg-crimson-50 px-3.5 text-[11.5px] font-medium text-crimson-700">
                <MessageCircle size={13.5} aria-hidden />
                未读 {unreadTotal} 条
              </span>
            ) : (
              <span className="hidden items-center gap-1.5 text-[11px] text-muted lg:inline-flex">
                <span className="h-1.5 w-1.5 rounded-full bg-sage" aria-hidden />
                实时同步中
              </span>
            )}
            <RefreshButton onClick={() => void handleRefreshAll()} loading={listRefreshing} label="刷新消息" />
          </div>
        </header>

        {listLoading ? (
          <PanelSkeleton />
        ) : listError ? (
          <div className="mt-6">
            <TradeErrorState
              title="会话列表暂时没有加载出来"
              description={listError}
              onRetry={() => void loadConversations()}
            />
          </div>
        ) : conversations.length === 0 && activeId === null ? (
          <div className="mt-6">
            <EmptyState
              icon={<MessagesSquare size={22} />}
              title="还没有对话，从一句问候开始吧"
              description="在商品详情页点「聊一聊」，或从订单里联系对方，会话就会出现在这里。问清成色、约好面交，再安心完成一笔流转。"
              action={
                <Link to="/browse" className="btn btn-primary min-h-[44px]">
                  去逛闲置
                  <ArrowRight size={14} aria-hidden />
                </Link>
              }
            />
          </div>
        ) : (
          <div className="mt-4 flex h-[calc(100dvh-250px)] max-h-[760px] min-h-[460px] flex-col overflow-hidden rounded-[26px] border border-line bg-card shadow-[0_28px_60px_-42px_rgba(62,39,23,.5)] sm:mt-6 sm:min-h-[540px] md:grid md:grid-cols-[304px_minmax(0,1fr)] lg:grid-cols-[330px_minmax(0,1fr)]">
            {/* Conversation list */}
            <aside
              className={cn(
                'min-h-0 flex-col border-line/70 md:flex md:border-r',
                activeId ? 'hidden' : 'flex',
              )}
              aria-label="会话列表"
            >
              <div className="flex shrink-0 items-center justify-between gap-2 border-b border-line/70 px-4 py-3.5">
                <div>
                  <p className="text-[12.5px] font-semibold text-ink">全部会话</p>
                  <p className="mt-0.5 text-[10.5px] text-muted">
                    {conversations.length} 段对话
                    {unreadTotal > 0 ? ` · ${unreadTotal} 条未读` : ''}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => void handleRefreshAll()}
                  disabled={listRefreshing}
                  aria-label="刷新会话"
                  className="grid h-9 w-9 place-items-center rounded-full text-muted transition hover:bg-cream hover:text-ink disabled:opacity-50"
                >
                  <RefreshCw size={14} className={listRefreshing ? 'animate-spin' : ''} aria-hidden />
                </button>
              </div>
              <ul className="min-h-0 flex-1 space-y-1 overflow-y-auto p-2">
                {conversations.length === 0 ? (
                  <li className="px-4 py-10 text-center text-xs leading-relaxed text-muted">
                    暂时没有其他会话
                  </li>
                ) : (
                  conversations.map((conversation) => (
                    <ConversationItem
                      key={conversation.id}
                      conversation={conversation}
                      active={conversation.id === activeId}
                    />
                  ))
                )}
              </ul>
              <div className="shrink-0 border-t border-line/60 px-4 py-2.5 text-[10px] leading-relaxed text-muted">
                请勿脱离平台转账或泄露个人信息；面交请选择校内公共场所。
              </div>
            </aside>

            {/* Chat area */}
            <section
              className={cn(
                'min-h-0 min-w-0 flex-col bg-card',
                activeId ? 'flex' : 'hidden md:flex',
              )}
              aria-label="聊天窗口"
            >
              {activeId === null ? (
                <div className="flex h-full flex-col items-center justify-center px-6 py-10 text-center">
                  <span className="relative grid h-16 w-16 place-items-center rounded-[22px] border border-line bg-cream text-crimson-600 shadow-[0_14px_28px_-20px_rgba(62,39,23,.5)]">
                    <MessageCircle size={26} strokeWidth={1.6} aria-hidden />
                    <span className="absolute -right-1.5 -top-1.5 h-3 w-3 rounded-full border-2 border-card bg-gold" aria-hidden />
                  </span>
                  <p className="mt-4 font-serif text-[22px] font-bold text-ink">从一段对话开始</p>
                  <p className="mt-2 max-w-xs text-[12.5px] leading-relaxed text-muted">
                    从左侧选择一段会话，或去商品详情页点「聊一聊」，问问成色、约个面交时间。
                  </p>
                  <Link to="/browse" className="btn btn-secondary mt-5 min-h-[42px]">
                    去逛闲置
                    <ArrowRight size={14} aria-hidden />
                  </Link>
                </div>
              ) : detailError || badParam ? (
                <div className="flex h-full flex-col items-center justify-center px-6 py-10 text-center">
                  <span className="grid h-14 w-14 place-items-center rounded-2xl bg-cream text-crimson-600">
                    <WifiOff size={24} aria-hidden />
                  </span>
                  <p className="mt-3.5 font-serif text-[20px] font-bold text-ink">会话不存在或你无权查看</p>
                  <p className="mt-1.5 max-w-xs text-xs leading-relaxed text-muted">
                    {detailError || '这段会话可能已被移除，或不属于当前账号。'}
                  </p>
                  <div className="mt-5 flex flex-wrap items-center justify-center gap-2.5">
                    {activeId !== null ? (
                      <Button
                        variant="secondary"
                        onClick={() => void loadDetail(activeId, 'initial')}
                        icon={<RefreshCw size={14} />}
                      >
                        重新加载
                      </Button>
                    ) : null}
                    <Button variant="primary" onClick={() => navigate('/messages')} icon={<ChevronLeft size={15} />}>
                      返回消息列表
                    </Button>
                  </div>
                </div>
              ) : detailLoading || !activeDetail ? (
                <ChatPaneSkeleton />
              ) : (
                <ChatPane
                  detail={activeDetail}
                  input={input}
                  sending={sending}
                  hasNewBelow={hasNewBelow}
                  scrollRef={scrollRef}
                  inputRef={inputRef}
                  onInputChange={setInput}
                  onKeyDown={handleInputKeyDown}
                  onSend={() => void handleSend()}
                  onScroll={handleScroll}
                  onScrollToBottom={scrollToBottom}
                  onQuickReply={applyQuickReply}
                  onBack={() => navigate('/messages')}
                />
              )}
            </section>
          </div>
        )}
      </div>
    </div>
  );
}
