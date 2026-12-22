import { useEffect } from 'react';

/** Keep the browser tab title in sync with the current storefront page. */
export function useDocumentTitle(title: string) {
  useEffect(() => {
    document.title = title ? `${title} · 拾集 RUC` : '拾集 RUC · 校园二手交易';
  }, [title]);
}
