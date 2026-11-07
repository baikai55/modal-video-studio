export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

export async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !(options.body instanceof FormData)) headers.set('Content-Type', 'application/json');
  const timeoutController = new AbortController();
  const timeout = window.setTimeout(() => timeoutController.abort(), options.body instanceof FormData ? 120_000 : 30_000);
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      ...options,
      headers,
      signal: options.signal || timeoutController.signal,
      credentials: 'same-origin',
      cache: 'no-store',
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      if (options.signal?.aborted) throw error;
      throw new ApiError('请求超时。请先刷新任务列表确认结果，再继续操作。', 0);
    }
    throw new ApiError('暂时连接不到服务器，请检查网络后重试。', 0);
  } finally { window.clearTimeout(timeout); }
  if (!response.ok) {
    let message = response.status === 401 ? '登录已过期，请重新登录。' : `请求未完成（${response.status}），请稍后重试。`;
    try {
      const body = await response.json() as { detail?: unknown };
      if (typeof body.detail === 'string') message = body.detail;
      if (Array.isArray(body.detail)) message = '部分输入格式不正确，请检查后重试。';
    } catch { /* The proxy may return HTML; never render it. */ }
    if (response.status === 401 && path !== '/auth/login' && path !== '/auth/session') {
      window.dispatchEvent(new CustomEvent('studio:session-expired'));
    }
    throw new ApiError(message, response.status);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export const errorMessage = (error: unknown) => error instanceof Error ? error.message : '操作未完成，请重试。';
