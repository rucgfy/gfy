export class ApiError extends Error {
  status: number;
  code?: string;
  details?: unknown;

  constructor(message: string, status = 500, code?: string, details?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

type QueryValue = string | number | boolean | null | undefined;

export interface ApiOptions extends Omit<RequestInit, 'body'> {
  body?: any;
  query?: Record<string, QueryValue>;
}

export function buildQuery(query?: Record<string, QueryValue>): string {
  if (!query) return '';
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === '') continue;
    params.set(key, String(value));
  }
  const s = params.toString();
  return s ? `?${s}` : '';
}

/**
 * Fetch wrapper for the 拾集 RUC API.
 * `api('/auth/me')` and `api('/api/auth/me')` are both accepted.
 */
export async function api<T = unknown>(path: string, options: ApiOptions = {}): Promise<T> {
  const { body, query, headers, ...init } = options;
  const url = `${path.startsWith('/api') ? path : `/api${path.startsWith('/') ? path : `/${path}`}`}${buildQuery(query)}`;

  const finalHeaders = new Headers(headers);
  if (!finalHeaders.has('Accept')) finalHeaders.set('Accept', 'application/json');

  let payload: BodyInit | undefined;
  if (body instanceof FormData) {
    payload = body;
  } else if (body !== undefined) {
    finalHeaders.set('Content-Type', 'application/json');
    payload = JSON.stringify(body);
  }

  let response: Response;
  try {
    response = await fetch(url, {
      credentials: 'same-origin',
      ...init,
      headers: finalHeaders,
      body: payload,
    });
  } catch {
    throw new ApiError('网络连接失败，请检查服务是否已启动后重试', 0, 'NETWORK_ERROR');
  }

  const contentType = response.headers.get('content-type') || '';
  let data: any = null;
  if (response.status !== 204 && contentType.includes('application/json')) {
    try {
      data = await response.json();
    } catch {
      data = null;
    }
  }

  if (!response.ok) {
    const message = data?.error || (response.status === 413 ? '内容过大，请压缩后重试' : `请求失败（${response.status}）`);
    throw new ApiError(message, response.status, data?.code, data?.details);
  }

  if (!contentType.includes('application/json')) {
    throw new ApiError('服务器返回了无法识别的内容，请稍后重试', response.status, 'INVALID_RESPONSE');
  }
  return data as T;
}

export async function uploadImage(file: File): Promise<string> {
  const form = new FormData();
  form.append('file', file);
  const res = await api<{ url: string }>('/upload', { method: 'POST', body: form });
  return res.url;
}

export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return '操作失败，请稍后重试';
}
