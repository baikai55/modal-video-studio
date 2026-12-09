export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

const REQUEST_TIMEOUT_MS = 30_000;
const FORM_REQUEST_TIMEOUT_MS = 120_000;
const READ_REQUEST_LABELS: Record<string, string> = {
  '/auth/session': '登录状态',
  '/status': '服务状态',
  '/presets': '生成规格',
  '/jobs': '作品列表',
  '/usage': '用量记录',
  '/usage/billing': '账单数据',
  '/share-keys': '分享管理',
};

export async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !(options.body instanceof FormData)) headers.set('Content-Type', 'application/json');
  const timeoutController = new AbortController();
  const timeout = window.setTimeout(() => timeoutController.abort(), options.body instanceof FormData ? FORM_REQUEST_TIMEOUT_MS : REQUEST_TIMEOUT_MS);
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
      const method = (options.method || 'GET').toUpperCase();
      if (method === 'GET' || method === 'HEAD') {
        const label = READ_REQUEST_LABELS[path.split('?')[0]] || '页面数据';
        throw new ApiError(`${label}读取超时，请检查网络后重试。`, 0);
      }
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

export function uploadMedia<T>(path: string, file: File, onProgress: (percent: number | null) => void, signal: AbortSignal): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const abort = () => xhr.abort();
    const cleanup = () => signal.removeEventListener('abort', abort);
    if (signal.aborted) { reject(new DOMException('Upload cancelled', 'AbortError')); return; }
    xhr.open('POST', `/api${path}`);
    xhr.withCredentials = true;
    xhr.responseType = 'json';
    xhr.timeout = 240_000;
    xhr.upload.onprogress = event => onProgress(event.lengthComputable ? Math.min(100, Math.floor(event.loaded / event.total * 100)) : null);
    xhr.upload.onload = () => onProgress(100);
    xhr.onload = () => {
      cleanup();
      if (xhr.status >= 200 && xhr.status < 300) { resolve(xhr.response as T); return; }
      if (xhr.status === 401) window.dispatchEvent(new CustomEvent('studio:session-expired'));
      const detail = xhr.response?.detail;
      reject(new ApiError(typeof detail === 'string' ? detail : xhr.status === 401 ? '登录已过期，请重新登录。' : `素材上传失败（${xhr.status}），请检查格式后重试。`, xhr.status));
    };
    xhr.onerror = () => { cleanup(); reject(new ApiError('素材上传中断，请检查网络后重试。', 0)); };
    xhr.ontimeout = () => { cleanup(); reject(new ApiError('素材上传或处理超时，请稍后重试。', 0)); };
    xhr.onabort = () => { cleanup(); reject(new DOMException('Upload cancelled', 'AbortError')); };
    signal.addEventListener('abort', abort, { once: true });
    const body = new FormData();
    body.append('file', file);
    xhr.send(body);
  });
}
