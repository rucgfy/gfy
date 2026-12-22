import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { CircleAlert, Compass, Heart, RefreshCw } from 'lucide-react';
import type { Listing } from '@shared/types';
import { MePageHeading } from '@/components/account/PageHeading';
import { Button, EmptyState } from '@/components/ui';
import { ListingCard, ListingCardSkeleton } from '@/components/ListingCard';
import { api, errorMessage } from '@/lib/api';

interface FavoritesResponse {
  items: Listing[];
}

export default function FavoritesPage() {
  const [items, setItems] = useState<Listing[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setError('');
    (async () => {
      try {
        const res = await api<FavoritesResponse>('/me/favorites');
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

  const handleFavoriteChange = useCallback(
    (id: number, next: { isFavorite: boolean; favoriteCount: number }) => {
      setItems((prev) => {
        if (!prev) return prev;
        if (!next.isFavorite) return prev.filter((item) => item.id !== id);
        return prev.map((item) =>
          item.id === id ? { ...item, isFavorite: true, favoriteCount: next.favoriteCount } : item,
        );
      });
    },
    [],
  );

  const retry = () => setTick((value) => value + 1);
  const showSkeleton = loading && items === null;

  return (
    <div>
      <MePageHeading
        eyebrow="MY FAVORITES · 心愿清单"
        title="我的收藏"
        description="把心动的先放在这里，等一个合适的时机带走。取消收藏后，它会从这份清单里离开。"
        meta={
          !showSkeleton && items ? (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-line bg-card/80 px-2.5 py-1 text-[11px] text-ink-soft">
              <Heart size={12} className="text-crimson-600" aria-hidden /> 共 {items.length} 件
            </span>
          ) : undefined
        }
        action={
          <Link to="/browse" className="btn btn-secondary min-h-10">
            <Compass size={15} aria-hidden /> 继续去逛逛
          </Link>
        }
      />

      <div className="mt-6">
        {showSkeleton ? (
          <div
            className="grid grid-cols-2 gap-x-4 gap-y-7 sm:gap-x-5 md:grid-cols-3 xl:grid-cols-4"
            aria-label="正在加载收藏"
            aria-busy="true"
          >
            {[0, 1, 2, 3, 4, 5, 6, 7].map((index) => (
              <ListingCardSkeleton key={index} />
            ))}
          </div>
        ) : error && items === null ? (
          <EmptyState
            icon={<CircleAlert size={24} aria-hidden />}
            title="没能加载你的收藏"
            description={error}
            action={
              <Button variant="primary" icon={<RefreshCw size={15} />} onClick={retry} className="min-h-10">
                重新加载
              </Button>
            }
          />
        ) : items && items.length === 0 ? (
          <EmptyState
            icon={<Heart size={24} aria-hidden />}
            title="收藏夹还空着"
            description="遇到心动的教材、台灯或自行车，点一下爱心，它就会出现在这里，等你慢慢决定。"
            action={
              <div className="flex flex-wrap items-center justify-center gap-2">
                <Link to="/browse" className="btn btn-primary min-h-10">
                  <Compass size={15} aria-hidden /> 去逛逛好物
                </Link>
                <Link to="/wanted" className="btn btn-secondary min-h-10">
                  看看求购墙
                </Link>
              </div>
            }
          />
        ) : items ? (
          <>
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted">
              <span>已收藏的好物 · 售出或交易中的宝贝也会保留在这里</span>
              <span className="inline-flex items-center gap-1">
                <Heart size={11} aria-hidden /> 点击卡片右上角爱心即可取消收藏
              </span>
            </div>
            <div className="grid grid-cols-2 gap-x-4 gap-y-7 sm:gap-x-5 md:grid-cols-3 xl:grid-cols-4">
              {items.map((listing) => (
                <ListingCard
                  key={listing.id}
                  listing={listing}
                  onFavoriteChange={(next) => handleFavoriteChange(listing.id, next)}
                />
              ))}
            </div>
          </>
        ) : null}
      </div>
    </div>
  );
}
