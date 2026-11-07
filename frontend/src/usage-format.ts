export function usd(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—';
  if (value > 0 && value < 10 ** -digits) return `< $${(10 ** -digits).toFixed(digits)}`;
  return new Intl.NumberFormat('en-US', {
    style: 'currency', currency: 'USD', minimumFractionDigits: digits, maximumFractionDigits: digits,
  }).format(value);
}

export function duration(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '未记录';
  if (value < 1) return `${value.toFixed(2)} 秒`;
  if (value < 60) return `${value.toFixed(1).replace(/\.0$/, '')} 秒`;
  const seconds = Math.round(value);
  if (seconds < 3600) return `${Math.floor(seconds / 60)} 分 ${seconds % 60} 秒`;
  return `${Math.floor(seconds / 3600)} 小时 ${Math.floor(seconds % 3600 / 60)} 分`;
}

export function timestamp(value: string | null | undefined): string {
  if (!value) return '未记录';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '未记录';
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Hong_Kong', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  }).format(date);
}

export function currentMonth(): string {
  const now = new Date();
  return `${now.getUTCFullYear()}-${String(now.getUTCMonth() + 1).padStart(2, '0')}`;
}

export function monthName(month: string): string {
  const [year, number] = month.split('-');
  return `${year} 年 ${Number(number)} 月`;
}

export function modalUrl(value: string | null | undefined, fallback = 'https://modal.com/settings'): string {
  try {
    const url = new URL(value || '');
    if (url.protocol === 'https:' && url.hostname === 'modal.com') return url.href;
  } catch { /* A missing URL uses the official Modal entry. */ }
  return fallback;
}
