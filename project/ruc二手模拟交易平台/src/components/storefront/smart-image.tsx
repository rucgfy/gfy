import { useEffect, useState, type ImgHTMLAttributes } from 'react';

const FALLBACK_IMAGE = '/images/placeholder.svg';

/**
 * An <img> that gracefully falls back to the local placeholder when a seeded
 * editorial / item image is missing or fails to load.
 */
export function SmartImage({
  src,
  alt = '',
  fallback = FALLBACK_IMAGE,
  ...rest
}: ImgHTMLAttributes<HTMLImageElement> & { fallback?: string }) {
  const [current, setCurrent] = useState(src || fallback);

  useEffect(() => {
    setCurrent(src || fallback);
  }, [src, fallback]);

  return (
    <img
      {...rest}
      alt={alt}
      src={current}
      onError={() => {
        if (current !== fallback) setCurrent(fallback);
      }}
    />
  );
}
