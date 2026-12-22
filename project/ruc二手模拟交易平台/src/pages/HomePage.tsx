import { useCallback, useEffect, useState } from 'react';
import type { HomeResponse, Listing } from '@shared/types';
import { api, errorMessage } from '@/lib/api';
import { HomeHero } from '@/components/storefront/home-hero';
import {
  AnnouncementBar,
  CategorySection,
  FeaturedSection,
  GraduationSection,
  HomeError,
  HomeSkeleton,
  LatestSection,
  PublishCta,
  TrustSection,
  WantedWallSection,
} from '@/components/storefront/home-sections';
import { useDocumentTitle } from '@/components/storefront/use-document-title';

export default function HomePage() {
  const [data, setData] = useState<HomeResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useDocumentTitle('');

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await api<HomeResponse>('/home');
      setData(res);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleFavorite = useCallback(
    (id: number, next: { isFavorite: boolean; favoriteCount: number }) => {
      setData((prev) => {
        if (!prev) return prev;
        const patch = (list: Listing[]) =>
          list.map((item) => (item.id === id ? { ...item, isFavorite: next.isFavorite, favoriteCount: next.favoriteCount } : item));
        return {
          ...prev,
          featured: patch(prev.featured ?? []),
          latest: patch(prev.latest ?? []),
          graduation: patch(prev.graduation ?? []),
        };
      });
    },
    [],
  );

  if (loading && !data) return <HomeSkeleton />;
  if (error && !data) return <HomeError message={error} onRetry={() => void load()} />;
  if (!data) return <HomeError message="首页暂时没有内容" onRetry={() => void load()} />;

  return (
    <div className="pb-6 pt-1 sm:pt-2">
      <div className="shell">
        <AnnouncementBar announcements={data.announcements ?? []} />
        <HomeHero home={data} />
        <CategorySection categories={data.categories ?? []} />
        <FeaturedSection listings={data.featured ?? []} onFavoriteChange={handleFavorite} />
        <GraduationSection listings={data.graduation ?? []} />
        <WantedWallSection wanted={data.wanted ?? []} />
        <LatestSection listings={data.latest ?? []} onFavoriteChange={handleFavorite} />
        <TrustSection />
        <PublishCta />
      </div>
    </div>
  );
}
