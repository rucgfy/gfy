import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Check, Clock3, Eye, Heart, X } from 'lucide-react';
import type { ListingDetail, ListingDetailResponse } from '@shared/types';
import { api, errorMessage } from '@/lib/api';
import { formatDate, formatPoints } from '@/lib/format';
import {
  Alert,
  Button,
  ListingStatusBadge,
  Modal,
  Points,
  Skeleton,
  VerifiedMark,
} from '@/components/ui';
import { AdminAvatar, DetailRow, ErrorState, SafeImage } from './AdminKit';
import { handleAdminError } from './hooks';

function ListingModalSkeleton() {
  return (
    <div className="space-y-4 py-1" aria-busy="true" aria-label="正在加载商品详情">
      <div className="grid gap-4 lg:grid-cols-2">
        <Skeleton className="aspect-[4/3] w-full rounded-[20px]" />
        <div className="space-y-3">
          <Skeleton className="h-5 w-20 rounded-full" />
          <Skeleton className="h-7 w-4/5" />
          <Skeleton className="h-7 w-32" />
          <Skeleton className="h-3 w-full" />
          <Skeleton className="h-3 w-2/3" />
          <Skeleton className="h-28 w-full rounded-2xl" />
        </div>
      </div>
      <Skeleton className="h-28 w-full rounded-2xl" />
      <Skeleton className="h-24 w-full rounded-2xl" />
    </div>
  );
}

export function ListingDetailModal({
  listingId,
  open,
  onClose,
  onApprove,
  onReject,
  approving = false,
}: {
  listingId: number | null;
  open: boolean;
  onClose: () => void;
  onApprove?: (listing: ListingDetail) => void;
  onReject?: (listing: ListingDetail) => void;
  approving?: boolean;
}) {
  const [listing, setListing] = useState<ListingDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [nonce, setNonce] = useState(0);
  const [imageIndex, setImageIndex] = useState(0);
  const navigate = useNavigate();

  useEffect(() => {
    if (!open || listingId === null) return;
    let active = true;
    setLoading(true);
    setError(null);
    setListing(null);
    setImageIndex(0);

    void (async () => {
      try {
        const res = await api<ListingDetailResponse>(`/listings/${listingId}`);
        if (!active) return;
        setListing(res.listing);
      } catch (err) {
        if (!active) return;
        setError(errorMessage(err));
        handleAdminError(err, navigate);
      } finally {
        if (active) setLoading(false);
      }
    })();

    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, listingId, nonce]);

  const close = () => {
    setListing(null);
    setError(null);
    onClose();
  };

  const shown = listing && listingId !== null && listing.id === listingId ? listing : null;
  const showSkeleton = loading || (!shown && !error);
  const images = shown && shown.images.length > 0 ? shown.images : ['/images/placeholder.svg'];
  const safeIndex = Math.min(Math.max(imageIndex, 0), images.length - 1);
  const isPending = shown?.status === 'pending';

  return (
    <Modal
      open={open}
      onClose={close}
      title="商品详情"
      description={
        shown
          ? `#${shown.id} · ${shown.seller.nickname} 提交于 ${formatDate(shown.createdAt, 'YYYY年M月D日 HH:mm')}`
          : '查看商品图文、卖家信息与审核记录'
      }
      size="xl"
      footer={
        <>
          <Button variant="secondary" className="min-h-10" onClick={close} disabled={approving}>
            {isPending && onApprove ? '取消' : '关闭'}
          </Button>
          {isPending && onReject ? (
            <Button
              variant="outline"
              className="min-h-10"
              icon={<X size={14} />}
              onClick={() => onReject(shown!)}
              disabled={approving}
            >
              驳回
            </Button>
          ) : null}
          {isPending && onApprove && shown ? (
            <Button
              variant="success"
              className="min-h-10"
              icon={<Check size={14} />}
              loading={approving}
              onClick={() => onApprove(shown)}
            >
              通过并上架
            </Button>
          ) : null}
        </>
      }
    >
      {showSkeleton ? (
        <ListingModalSkeleton />
      ) : error ? (
        <div className="py-2">
          <ErrorState
            title="商品详情加载失败"
            message={error}
            onRetry={() => setNonce((value) => value + 1)}
          />
        </div>
      ) : shown ? (
        <div className="space-y-5 pb-1">
          <div className="grid gap-5 lg:grid-cols-[minmax(0,1.02fr)_minmax(0,0.98fr)]">
            {/* Gallery */}
            <div>
              <div className="aspect-[4/3] overflow-hidden rounded-[20px] border border-line/70 bg-cream">
                <SafeImage
                  src={images[safeIndex]}
                  alt={`商品图片 ${safeIndex + 1}：${shown.title}`}
                  className="h-full w-full"
                />
              </div>
              {images.length > 1 ? (
                <div className="no-scrollbar mt-3 flex gap-2 overflow-x-auto pb-1" role="tablist" aria-label="商品图片">
                  {images.map((image, index) => (
                    <button
                      key={`${image}-${index}`}
                      type="button"
                      role="tab"
                      aria-selected={index === safeIndex}
                      aria-label={`查看第 ${index + 1} 张图片`}
                      onClick={() => setImageIndex(index)}
                      className={
                        index === safeIndex
                          ? 'h-14 w-14 shrink-0 overflow-hidden rounded-[13px] ring-2 ring-crimson-600 ring-offset-2 ring-offset-card'
                          : 'h-14 w-14 shrink-0 overflow-hidden rounded-[13px] opacity-70 transition hover:opacity-100'
                      }
                    >
                      <SafeImage
                        src={image}
                        alt={`${shown.title} 缩略图 ${index + 1}`}
                        className="h-full w-full"
                      />
                    </button>
                  ))}
                </div>
              ) : null}
              <div className="mt-3 flex items-center gap-4 text-[11px] text-muted">
                <span className="inline-flex items-center gap-1.5">
                  <Eye size={13} aria-hidden />
                  {formatPoints(shown.viewCount)} 次浏览
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <Heart size={13} aria-hidden />
                  {formatPoints(shown.favoriteCount)} 人收藏
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <Clock3 size={13} aria-hidden />
                  更新于 {formatDate(shown.updatedAt, 'M月D日 HH:mm')}
                </span>
              </div>
            </div>

            {/* Info */}
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <ListingStatusBadge status={shown.status} />
                <span className="text-[10.5px] uppercase tracking-[0.14em] text-muted">
                  {shown.category?.name || '未分类'}
                </span>
              </div>
              <h3 className="mt-2.5 font-serif text-[22px] font-bold leading-snug text-ink sm:text-[25px]">
                {shown.title}
              </h3>
              <div className="mt-3 flex flex-wrap items-center gap-3">
                <Points
                  value={shown.pricePoints}
                  originalPrice={shown.originalPrice}
                  size="lg"
                />
                {shown.negotiable ? (
                  <span className="rounded-full border border-line bg-cream/60 px-2.5 py-1 text-[10.5px] text-muted">
                    可小刀
                  </span>
                ) : null}
              </div>

              {shown.tags.length > 0 ? (
                <div className="mt-3 flex flex-wrap gap-1.5">
                  {shown.tags.map((tag) => (
                    <span
                      key={tag}
                      className="rounded-full bg-cream px-2.5 py-1 text-[10.5px] text-ink-soft"
                    >
                      #{tag}
                    </span>
                  ))}
                </div>
              ) : null}

              <div className="mt-4 rounded-2xl border border-line/70 bg-cream/35 px-3.5 py-1">
                <DetailRow label="成色">{shown.condition}</DetailRow>
                <DetailRow label="校区">{shown.campus}</DetailRow>
                <DetailRow label="交易方式">
                  {shown.tradeMethod === 'meetup'
                    ? '仅面交'
                    : shown.tradeMethod === 'express'
                      ? '仅快递'
                      : '面交 / 快递'}
                </DetailRow>
                <DetailRow label="面交点">{shown.pickupLocation || '未填写'}</DetailRow>
              </div>

              <div className="mt-3 flex items-center gap-3 rounded-2xl border border-line/70 bg-cream/35 p-3">
                <AdminAvatar user={shown.seller} size="md" />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-1.5">
                    <span className="truncate text-[13px] font-medium text-ink">
                      {shown.seller.nickname}
                    </span>
                    {shown.seller.verified ? <VerifiedMark /> : null}
                    <span className="text-[10px] text-muted">卖家 #{shown.seller.id}</span>
                  </div>
                  <div className="mt-0.5 truncate text-[11px] text-muted">
                    {[shown.seller.school, shown.seller.degree, shown.seller.grade]
                      .filter(Boolean)
                      .join(' · ') || '未填写院系信息'}
                  </div>
                </div>
              </div>
            </div>
          </div>

          {/* Description */}
          <section>
            <h3 className="mb-2 text-[10.5px] font-semibold uppercase tracking-[0.15em] text-muted">
              商品描述
            </h3>
            <div className="whitespace-pre-wrap break-words rounded-2xl border border-line/70 bg-cream/35 p-4 text-[13px] leading-[1.9] text-ink-soft">
              {shown.description || '卖家没有填写商品描述。'}
            </div>
          </section>

          {/* Moderation info */}
          <section>
            <h3 className="mb-2 text-[10.5px] font-semibold uppercase tracking-[0.15em] text-muted">
              审核信息
            </h3>
            {shown.status === 'pending' ? (
              <Alert tone="warning" className="mb-3">
                该商品正在等待审核。通过后将立即上架并对全校同学可见；驳回后需卖家修改并重新提交。
              </Alert>
            ) : null}
            {shown.status === 'rejected' && shown.rejectReason ? (
              <Alert tone="error" className="mb-3">
                <span className="font-semibold">未通过原因：</span>
                {shown.rejectReason}
              </Alert>
            ) : null}
            <div className="rounded-2xl border border-line/70 bg-cream/35 px-3.5 py-1">
              <DetailRow label="当前状态">
                <ListingStatusBadge status={shown.status} />
              </DetailRow>
              <DetailRow label="提交时间">
                {formatDate(shown.createdAt, 'YYYY年M月D日 HH:mm')}
              </DetailRow>
              <DetailRow label="上架时间">
                {shown.publishedAt
                  ? formatDate(shown.publishedAt, 'YYYY年M月D日 HH:mm')
                  : '尚未上架'}
              </DetailRow>
              <DetailRow label="最近更新">
                {formatDate(shown.updatedAt, 'YYYY年M月D日 HH:mm')}
              </DetailRow>
              {shown.rejectReason && shown.status !== 'rejected' ? (
                <DetailRow label="历史驳回原因">{shown.rejectReason}</DetailRow>
              ) : null}
            </div>
          </section>
        </div>
      ) : null}
    </Modal>
  );
}
