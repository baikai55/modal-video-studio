import {
  Aperture, ArrowDownToLine, ArrowRight, ArrowUpRight, Check, CheckCircle2,
  ChevronDown, CircleAlert, Clock3, Clapperboard, Cloud, Copy, Film,
  ImagePlus, Info, LayoutDashboard, LoaderCircle, LockKeyhole, LogOut, Play, Plus,
  RefreshCw, Settings2, ShieldCheck, Sparkles, Trash2, WalletCards, WandSparkles, X,
} from 'lucide-react';
import {
  useCallback, useEffect, useRef, useState,
  type ChangeEvent, type DragEvent, type FormEvent, type ReactNode,
} from 'react';
import { errorMessage, request } from './api';
import UsagePage from './UsagePage';
import type { Job, JobStatus, Preset, StudioStatus, Upload } from './types';

const activeStatuses: JobStatus[] = ['queued', 'starting', 'running'];
const statusLabels: Record<JobStatus, string> = {
  queued: '排队中', starting: '任务启动中', running: '处理中',
  succeeded: '已完成', failed: '生成失败', cancelled: '已取消',
};

function formatDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '—' : new Intl.DateTimeFormat('zh-CN', {
    month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false,
  }).format(date);
}

function formatDuration(seconds: number) {
  if (!Number.isFinite(seconds) || seconds < 0) return '—';
  const rounded = Math.round(seconds);
  return rounded < 60 ? `${rounded} 秒` : `${Math.floor(rounded / 60)} 分 ${rounded % 60} 秒`;
}

function clipDuration(job: Pick<Job, 'num_frames' | 'fps'>) {
  return `${(job.num_frames / (job.fps || 24)).toFixed(1).replace(/\.0$/, '')} 秒`;
}

function fileSize(bytes: number) {
  return bytes >= 1024 ** 3 ? `${(bytes / 1024 ** 3).toFixed(1)} GB` : `${(bytes / 1024 ** 2).toFixed(1)} MB`;
}

function Brand({ compact = false }: { compact?: boolean }) {
  return <div className={`brand ${compact ? 'brand-compact' : ''}`}>
    <span className="brand-symbol"><Aperture size={23} strokeWidth={1.6} /></span>
    <span className="brand-name">映作<span>VIDEO STUDIO</span></span>
  </div>;
}

export default function App() {
  const [auth, setAuth] = useState<'loading' | 'anonymous' | 'authenticated' | 'unavailable'>('loading');
  const [sessionError, setSessionError] = useState('');

  const checkSession = useCallback(async () => {
    setAuth('loading');
    setSessionError('');
    try {
      const result = await request<{ authenticated: boolean }>('/auth/session');
      setAuth(result.authenticated ? 'authenticated' : 'anonymous');
    } catch (error) {
      setSessionError(errorMessage(error));
      setAuth('unavailable');
    }
  }, []);

  useEffect(() => {
    void checkSession();
    const expired = () => {
      setSessionError('登录已过期，请重新输入访问密码。');
      setAuth('anonymous');
    };
    window.addEventListener('studio:session-expired', expired);
    return () => window.removeEventListener('studio:session-expired', expired);
  }, [checkSession]);

  if (auth === 'loading') return <div className="boot-screen"><Brand /><LoaderCircle className="spin" size={22} /><p>正在打开工作台</p></div>;
  if (auth !== 'authenticated') return <Login
    initialError={sessionError}
    unavailable={auth === 'unavailable'}
    onRetry={checkSession}
    onSuccess={() => { setSessionError(''); setAuth('authenticated'); }}
  />;
  return <Workbench onLogout={() => setAuth('anonymous')} />;
}

function Login({ initialError, unavailable, onRetry, onSuccess }: {
  initialError: string; unavailable: boolean; onRetry: () => Promise<void>; onSuccess: () => void;
}) {
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(initialError);
  useEffect(() => setError(initialError), [initialError]);

  async function login(event: FormEvent) {
    event.preventDefault();
    if (!password || busy) return;
    setBusy(true);
    setError('');
    try {
      await request('/auth/login', { method: 'POST', body: JSON.stringify({ password }) });
      setPassword('');
      onSuccess();
    } catch (issue) { setError(errorMessage(issue)); }
    finally { setBusy(false); }
  }

  return <main className="login-page">
    <div className="login-top"><Brand /><span className="private-note"><LockKeyhole size={13} /> 私人创作空间</span></div>
    <div className="login-layout">
      <section className="login-story" aria-label="欢迎来到映作">
        <span className="eyebrow"><span /> YOUR NEXT FRAME</span>
        <h1>想象，<br />从这一帧开始<span className="red-dot">。</span></h1>
        <p>把文字里的灵感、照片里的瞬间，<br className="desktop-break" />变成会动的故事。</p>
        <div className="story-mark" aria-hidden="true">
          <span className="frame-corner corner-tl" /><span className="frame-corner corner-tr" />
          <span className="frame-corner corner-bl" /><span className="frame-corner corner-br" />
          <Aperture size={76} strokeWidth={0.8} />
          <span className="frame-note">A SPACE FOR YOUR IDEAS</span>
        </div>
      </section>
      <section className="login-card">
        <span className="login-lock"><LockKeyhole size={23} strokeWidth={1.5} /></span>
        <h2>进入工作台</h2>
        <p className="muted">用访问密码打开你的私人视频空间。</p>
        <form onSubmit={login}>
          <label htmlFor="password">访问密码</label>
          <input id="password" name="password" type="password" autoComplete="current-password"
            placeholder="输入访问密码" value={password} onChange={event => setPassword(event.target.value)}
            disabled={busy || unavailable} autoFocus required />
          {error && <div className="form-error" role="alert"><CircleAlert size={16} /><span>{error}</span></div>}
          {unavailable ? <button type="button" className="primary-button" onClick={() => void onRetry()}><RefreshCw size={17} /> 重新连接</button>
            : <button className="primary-button" disabled={!password || busy}>
              {busy ? <LoaderCircle className="spin" size={17} /> : <ArrowRight size={17} />}
              {busy ? '正在进入…' : '进入创作空间'}
            </button>}
        </form>
        <div className="login-footnote"><ShieldCheck size={14} /> 作品与素材仅在登录后可见</div>
      </section>
    </div>
    <footer className="login-footer"><span>映作 · PRIVATE VIDEO STUDIO</span><span>让灵感有迹可循</span></footer>
  </main>;
}

function Workbench({ onLogout }: { onLogout: () => void }) {
  const [page, setPage] = useState<'studio' | 'usage'>('studio');
  const [status, setStatus] = useState<StudioStatus | null>(null);
  const [presets, setPresets] = useState<Preset[]>([]);
  const [model, setModel] = useState('MiniMax H3');
  const [jobs, setJobs] = useState<Job[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [toast, setToast] = useState('');
  const [mode, setMode] = useState<'text' | 'image'>('text');
  const [prompt, setPrompt] = useState('');
  const [presetId, setPresetId] = useState('preview');
  const [seed, setSeed] = useState('');
  const [upload, setUpload] = useState<Upload | null>(null);
  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState('');
  const [filter, setFilter] = useState<'all' | 'active' | 'succeeded'>('all');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [deleteJob, setDeleteJob] = useState<Job | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [loggingOut, setLoggingOut] = useState(false);
  const [now, setNow] = useState(Date.now());
  const fileInput = useRef<HTMLInputElement>(null);
  const promptInput = useRef<HTMLTextAreaElement>(null);
  const jobsRef = useRef<Job[]>([]);
  const requestBusy = useRef(false);
  const refreshPending = useRef(false);
  const dataRevision = useRef(0);
  const lastRefresh = useRef(0);
  const mounted = useRef(true);

  const refresh = useCallback(async function refreshWorkspace(visible = false): Promise<void> {
    if (requestBusy.current) { refreshPending.current = true; return; }
    requestBusy.current = true;
    const revision = dataRevision.current;
    if (visible) setRefreshing(true);
    const results = await Promise.allSettled([
      request<StudioStatus>('/status'),
      request<{ presets: Preset[]; model: string }>('/presets'),
      request<{ jobs: Job[] }>('/jobs?limit=30'),
    ]);
    if (mounted.current && revision === dataRevision.current) {
      const [statusResult, presetsResult, jobsResult] = results;
      if (statusResult.status === 'fulfilled') setStatus(statusResult.value);
      if (presetsResult.status === 'fulfilled') {
        setPresets(presetsResult.value.presets);
        setModel(presetsResult.value.model || 'MiniMax H3');
        setPresetId(current => presetsResult.value.presets.some(item => item.id === current)
          ? current : presetsResult.value.presets[0]?.id || 'preview');
      }
      if (jobsResult.status === 'fulfilled') {
        setJobs(jobsResult.value.jobs);
        jobsRef.current = jobsResult.value.jobs;
      }
      const failed = results.find(result => result.status === 'rejected');
      setLoadError(failed?.status === 'rejected' ? errorMessage(failed.reason) : '');
      setLoading(false);
      setRefreshing(false);
    }
    if (revision !== dataRevision.current) refreshPending.current = true;
    lastRefresh.current = Date.now();
    requestBusy.current = false;
    if (mounted.current && refreshPending.current) {
      refreshPending.current = false;
      void refreshWorkspace(visible);
    }
  }, []);

  useEffect(() => {
    mounted.current = true;
    void refresh();
    const poll = window.setInterval(() => {
      const hasActive = jobsRef.current.some(job => activeStatuses.includes(job.status));
      if (hasActive || Date.now() - lastRefresh.current >= 30_000) void refresh();
    }, 3000);
    const clock = window.setInterval(() => setNow(Date.now()), 1000);
    const onFocus = () => void refresh();
    window.addEventListener('focus', onFocus);
    return () => {
      mounted.current = false;
      window.clearInterval(poll);
      window.clearInterval(clock);
      window.removeEventListener('focus', onFocus);
    };
  }, [refresh]);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(''), 5000);
    return () => window.clearTimeout(timer);
  }, [toast]);

  async function acceptFile(file?: File) {
    if (!file || uploading || submitting) return;
    setFormError('');
    if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) {
      setFormError('请选择 JPG、PNG 或 WebP 图片。');
      return;
    }
    if (file.size > 10 * 1024 * 1024) {
      setFormError('图片不能超过 10 MB，请压缩后重试。');
      return;
    }
    setUploading(true);
    const body = new FormData();
    body.append('file', file);
    try {
      const result = await request<Upload>('/uploads', { method: 'POST', body });
      setUpload(result);
      setMode('image');
    } catch (error) { setFormError(errorMessage(error)); }
    finally {
      setUploading(false);
      if (fileInput.current) fileInput.current.value = '';
    }
  }

  function onFileChange(event: ChangeEvent<HTMLInputElement>) { void acceptFile(event.target.files?.[0]); }
  function onDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragging(false);
    void acceptFile(event.dataTransfer.files[0]);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (submitting || uploading) return;
    setFormError('');
    if (!prompt.trim()) { setFormError('先描述一下想生成的画面。'); promptInput.current?.focus(); return; }
    if (mode === 'image' && !upload) { setFormError('请先上传一张参考图片。'); return; }
    const seedNumber = seed.trim() === '' ? null : Number(seed);
    if (seedNumber !== null && (!Number.isSafeInteger(seedNumber) || seedNumber < 0 || seedNumber > 2147483647)) {
      setFormError('随机种子应为 0 至 2147483647 之间的整数。');
      return;
    }
    setSubmitting(true);
    try {
      const job = await request<Job>('/jobs', { method: 'POST', body: JSON.stringify({
        prompt: prompt.trim(), preset_id: presetId, seed: seedNumber,
        input_id: mode === 'image' ? upload?.id : null,
      }) });
      dataRevision.current += 1;
      setJobs(previous => [job, ...previous.filter(item => item.id !== job.id)].slice(0, 30));
      jobsRef.current = [job, ...jobsRef.current.filter(item => item.id !== job.id)].slice(0, 30);
      setFilter('all');
      setToast('任务已加入队列，可以留在这里查看进度。');
      void refresh();
    } catch (error) { setFormError(errorMessage(error)); }
    finally { setSubmitting(false); }
  }

  async function cancel(job: Job) {
    setBusyId(job.id);
    try {
      const updated = await request<Job>(`/jobs/${encodeURIComponent(job.id)}/cancel`, { method: 'POST' });
      dataRevision.current += 1;
      setJobs(previous => previous.map(item => item.id === updated.id ? updated : item));
      jobsRef.current = jobsRef.current.map(item => item.id === updated.id ? updated : item);
      setToast('已取消排队任务。');
      void refresh();
    } catch (error) { setToast(errorMessage(error)); }
    finally { setBusyId(null); }
  }

  async function remove() {
    if (!deleteJob) return;
    setBusyId(deleteJob.id);
    try {
      await request(`/jobs/${encodeURIComponent(deleteJob.id)}`, { method: 'DELETE' });
      dataRevision.current += 1;
      setJobs(previous => previous.filter(item => item.id !== deleteJob.id));
      jobsRef.current = jobsRef.current.filter(item => item.id !== deleteJob.id);
      if (selectedId === deleteJob.id) setSelectedId(null);
      setDeleteJob(null);
      setToast('作品已删除，已记录的用量会继续保留。');
      void refresh();
    } catch (error) { setToast(errorMessage(error)); }
    finally { setBusyId(null); }
  }

  function reuse(job: Job) {
    setPrompt(job.prompt);
    setPresetId(presets.some(preset => preset.id === job.preset_id) ? job.preset_id : presets[0]?.id || 'preview');
    setSeed(String(job.seed));
    setMode(job.input_id ? 'image' : 'text');
    setUpload(job.input_id ? { id: job.input_id, url: `/api/uploads/${encodeURIComponent(job.input_id)}`, width: 0, height: 0 } : null);
    setSelectedId(null);
    setFormError('');
    promptInput.current?.focus();
    document.getElementById('composer')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    setToast('已填入这条作品的参数，修改后可再次生成。');
  }

  async function logout() {
    setLoggingOut(true);
    try { await request('/auth/logout', { method: 'POST' }); onLogout(); }
    catch (error) { setToast(errorMessage(error)); }
    finally { setLoggingOut(false); }
  }

  const activeCount = jobs.filter(job => activeStatuses.includes(job.status)).length;
  const completedCount = jobs.filter(job => job.status === 'succeeded').length;
  const filteredJobs = jobs.filter(job => filter === 'all' || (filter === 'active' ? activeStatuses.includes(job.status) : job.status === 'succeeded'));
  const selected = jobs.find(job => job.id === selectedId);
  const currentPreset = presets.find(preset => preset.id === presetId);
  const ready = status?.configured === true && presets.length > 0;

  return <div className="studio-shell">
    <header className="topbar">
      <Brand />
      <nav className="workspace-navigation" aria-label="工作台导航">
        <button type="button" className={page === 'studio' ? 'active' : ''} aria-pressed={page === 'studio'} aria-controls="studio-panel" onClick={() => setPage('studio')}><LayoutDashboard size={16} /> 工作台</button>
        <button type="button" className={page === 'usage' ? 'active' : ''} aria-pressed={page === 'usage'} aria-controls="usage-panel" onClick={() => setPage('usage')}><WalletCards size={16} /> 余额与用量</button>
      </nav>
      <div className="topbar-right">
        <span className={`connection-pill ${status?.configured ? 'connected' : ''}`} title={status?.message || '正在读取连接状态'}>
          <span className="status-dot" />{status?.configured ? '推理已配置' : loading ? '正在连接' : '等待配置'}
        </span>
        <span className="header-divider" />
        <button type="button" className="icon-button" onClick={() => void logout()} disabled={loggingOut} title="退出登录" aria-label="退出登录">
          {loggingOut ? <LoaderCircle className="spin" size={18} /> : <LogOut size={18} />}
        </button>
      </div>
    </header>

    <main className="studio-main">
      <div id="studio-panel" hidden={page !== 'studio'}>
      <section className="workspace-intro">
        <div><span className="eyebrow"><span /> YOUR CREATIVE SPACE</span><h1>让想象，开始流动。</h1><p>写下一段描述，或上传一张照片。下一段故事，从这里开始。</p></div>
        <div className="model-tag"><span className="model-icon"><Sparkles size={19} strokeWidth={1.5} /></span><div><span className="model-label">当前生成模型</span><strong>{status?.model || model}</strong></div></div>
      </section>

      {status?.provider === 'fake' && <div className="notice-banner demo-banner" role="status"><Info size={18} /><span><strong>本地演示模式</strong> · 当前使用测试执行器，不会调用 GPU，也不代表真实模型生成效果。</span></div>}
      {!loading && status && !status.configured && <div className="notice-banner" role="status"><Settings2 size={18} /><span><strong>生成服务尚未就绪</strong><br />{status.message || '完成推理服务配置后，即可提交生成任务。你可以先准备描述和素材。'}</span></div>}
      {loadError && <div className="notice-banner error-banner" role="alert"><CircleAlert size={18} /><span>{loadError} 现有内容会保留。</span><button className="text-button" onClick={() => void refresh(true)} disabled={refreshing}>重新连接<RefreshCw size={14} className={refreshing ? 'spin' : ''} /></button></div>}

      <div className="workspace-layout">
        <aside className="composer-panel" id="composer">
          <div className="section-heading"><h2><WandSparkles size={18} /> 新建视频</h2><span className="section-overline">CREATE</span></div>
          <form onSubmit={submit}>
            <div className="mode-switch" role="group" aria-label="生成方式">
              <button type="button" className={mode === 'text' ? 'selected' : ''} onClick={() => { setMode('text'); setFormError(''); }} aria-pressed={mode === 'text'}><Sparkles size={16} /> 文生视频</button>
              <button type="button" className={mode === 'image' ? 'selected' : ''} onClick={() => { setMode('image'); setFormError(''); }} aria-pressed={mode === 'image'}><ImagePlus size={16} /> 图生视频</button>
            </div>

            {mode === 'image' && <div className="form-field image-field">
              <div className="field-label"><label htmlFor="source-image">起始画面</label><span>JPG / PNG / WebP</span></div>
              <input ref={fileInput} id="source-image" type="file" accept="image/jpeg,image/png,image/webp" className="sr-only" onChange={onFileChange} disabled={uploading || submitting} />
              <div className={`upload-area ${dragging ? 'dragging' : ''} ${upload ? 'has-image' : ''}`}
                onDragOver={event => { event.preventDefault(); if (!uploading) setDragging(true); }}
                onDragLeave={() => setDragging(false)} onDrop={onDrop}>
                {upload ? <>
                  <img src={upload.url} alt="已上传的起始画面" onError={() => setFormError('参考图片无法加载，请重新上传。')} />
                  <div className="upload-image-footer"><span>{upload.width > 0 ? `${upload.width} × ${upload.height}` : '已选起始画面'}</span><button type="button" onClick={() => fileInput.current?.click()} disabled={uploading}>更换图片</button></div>
                  <button type="button" className="remove-upload" onClick={() => setUpload(null)} aria-label="移除参考图片" disabled={uploading}><X size={15} /></button>
                </> : <button type="button" className="upload-prompt" onClick={() => fileInput.current?.click()} disabled={uploading || submitting}>
                  {uploading ? <LoaderCircle className="spin" size={24} /> : <ImagePlus size={26} strokeWidth={1.3} />}
                  <strong>{uploading ? '正在上传图片…' : '点击上传，或拖入图片'}</strong><span>单张图片不超过 10 MB</span>
                </button>}
                {upload && uploading && <div className="upload-overlay"><LoaderCircle className="spin" size={22} /><span>正在替换图片</span></div>}
              </div>
            </div>}

            <div className="form-field prompt-field">
              <div className="field-label"><label htmlFor="prompt">{mode === 'image' ? '让画面如何动起来？' : '描述你想看到的画面'}</label><span>{prompt.length}<span className="muted-divider"> / </span>2000</span></div>
              <textarea id="prompt" ref={promptInput} value={prompt} maxLength={2000} onChange={event => setPrompt(event.target.value)}
                placeholder={mode === 'image' ? '描述主体的动作、镜头运动，以及希望听到的声音…' : '例如：雨后的街角，一只橘猫从咖啡店门口走过。镜头缓缓跟随，暖黄色灯光映在水面上，远处传来轻轻的雨声。'}
                rows={7} disabled={submitting} />
              <p className="input-hint"><Sparkles size={12} /> 描述主体、动作、镜头和声音，会让画面更接近想象。</p>
            </div>

            <fieldset className="preset-fieldset"><legend>生成规格</legend>
              <div className="preset-grid">
                {presets.length ? presets.map(preset => <label key={preset.id} className={`preset-option ${presetId === preset.id ? 'selected' : ''}`}>
                  <input type="radio" name="preset" value={preset.id} checked={presetId === preset.id} onChange={() => setPresetId(preset.id)} disabled={submitting} />
                  <span className="preset-title">{preset.label}<span className="radio-dot">{presetId === preset.id && <Check size={10} strokeWidth={3} />}</span></span>
                  <span className="preset-spec">{preset.width} × {preset.height}<span>约 {clipDuration(preset)}</span></span>
                </label>) : <div className="preset-placeholder">{loading ? '正在载入生成规格…' : '连接恢复后可选择规格'}</div>}
              </div>
              {currentPreset?.description && <p className="preset-description">{currentPreset.description}</p>}
            </fieldset>

            <details className="advanced-options"><summary><span><Settings2 size={15} /> 更多设置</span><ChevronDown size={15} /></summary>
              <div className="advanced-content"><label htmlFor="seed">随机种子 <span>可选</span></label><input id="seed" type="number" inputMode="numeric" min="0" max="2147483647" step="1" value={seed} onChange={event => setSeed(event.target.value)} placeholder="留空，每次随机" disabled={submitting} /><p>固定种子，方便对比不同描述带来的变化。</p></div>
            </details>

            {formError && <div className="form-error" role="alert"><CircleAlert size={16} /><span>{formError}</span></div>}
            <button type="submit" className="primary-button generate-button" disabled={!ready || !prompt.trim() || submitting || uploading || (mode === 'image' && !upload)}>
              {submitting ? <LoaderCircle size={18} className="spin" /> : <Sparkles size={18} />}
              {submitting ? '正在提交…' : '生成视频'}<ArrowUpRight size={17} className="button-tail" />
            </button>
            <div className="generation-note"><Cloud size={14} /><span>按需启动 · 任务依次生成<br /><span>首次启动可能需要等待，提交后可关闭页面。</span></span></div>
          </form>
        </aside>

        <section className="gallery-panel" aria-label="视频作品与生成任务">
          <div className="gallery-heading"><div><h2>我的作品<span className="count-label">{jobs.length}</span></h2><p>保存每一次灵感成形的瞬间。</p></div><button type="button" className="icon-button refresh-button" aria-label="刷新作品" title="刷新作品" onClick={() => void refresh(true)} disabled={refreshing}><RefreshCw size={17} className={refreshing ? 'spin' : ''} /></button></div>
          <div className="gallery-toolbar"><div className="filter-tabs" role="group" aria-label="筛选作品">
            <button className={filter === 'all' ? 'active' : ''} aria-pressed={filter === 'all'} onClick={() => setFilter('all')}>全部</button>
            <button className={filter === 'active' ? 'active' : ''} aria-pressed={filter === 'active'} onClick={() => setFilter('active')}>进行中{activeCount > 0 && <span>{activeCount}</span>}</button>
            <button className={filter === 'succeeded' ? 'active' : ''} aria-pressed={filter === 'succeeded'} onClick={() => setFilter('succeeded')}>已完成{completedCount > 0 && <span>{completedCount}</span>}</button>
          </div><span className="gallery-sort">最近 30 条</span></div>

          {loading ? <div className="gallery-empty"><LoaderCircle size={27} className="spin" /><h3>正在载入作品</h3><p>稍等片刻，工作台马上就绪。</p></div>
            : filteredJobs.length === 0 ? <EmptyGallery filter={filter} hasJobs={jobs.length > 0} onCreate={() => { setFilter('all'); promptInput.current?.focus(); document.getElementById('composer')?.scrollIntoView({ behavior: 'smooth', block: 'start' }); }} />
            : <div className="works-grid">{filteredJobs.map(job => <JobCard key={job.id} job={job} now={now} busy={busyId === job.id}
              onOpen={() => setSelectedId(job.id)} onCancel={() => void cancel(job)} onReuse={() => reuse(job)} onDelete={() => setDeleteJob(job)} />)}</div>}

          {activeCount > 0 && <div className="queue-note"><Clock3 size={14} /><span>任务状态自动更新。等待模型启动和生成期间，无需一直停留在此页面。</span></div>}
          {!loading && jobs.length > 0 && <div className="gallery-footnote"><span>作品仅自己可见</span>{status && status.output_bytes > 0 && <span>已保存 {fileSize(status.output_bytes)}</span>}</div>}
        </section>
      </div>

      </div>
      <div id="usage-panel" hidden={page !== 'usage'}>
        <UsagePage active={page === 'usage'} provider={status?.provider} activityKey={jobs.map(job => `${job.id}:${job.status}:${job.completed_at || ''}`).join('|')} />
      </div>

      <footer className="studio-footer"><span><Aperture size={13} /> 映作 · 每一帧，都由你开始</span><span>PRIVATE VIDEO STUDIO</span></footer>
    </main>

    {toast && <div className="toast" role="status"><Info size={17} /><span>{toast}</span><button aria-label="关闭提示" onClick={() => setToast('')}><X size={15} /></button></div>}
    {selected && <Modal label="作品详情" onClose={() => setSelectedId(null)} wide><JobDetail job={selected} now={now} onReuse={() => reuse(selected)} /></Modal>}
    {deleteJob && <Modal label="删除作品" onClose={() => { if (!busyId) setDeleteJob(null); }}>
      <div className="delete-dialog"><span className="delete-icon"><Trash2 size={23} /></span><h2>删除这条{deleteJob.status === 'succeeded' ? '作品' : '记录'}？</h2><p>对应的视频文件与作品记录会移除，已记录的用量会保留。删除后无法恢复，请先下载想保留的作品。</p><div className="dialog-actions"><button className="secondary-button" onClick={() => setDeleteJob(null)} disabled={busyId === deleteJob.id}>保留</button><button className="danger-button" onClick={() => void remove()} disabled={busyId === deleteJob.id}>{busyId === deleteJob.id ? <LoaderCircle className="spin" size={16} /> : <Trash2 size={16} />}确认删除</button></div></div>
    </Modal>}
  </div>;
}

function EmptyGallery({ filter, hasJobs, onCreate }: { filter: string; hasJobs: boolean; onCreate: () => void }) {
  return <div className="gallery-empty">
    <div className="empty-frames" aria-hidden="true"><div className="empty-frame back-frame" /><div className="empty-frame front-frame"><Clapperboard size={32} strokeWidth={1.1} /></div><span className="empty-star"><Plus size={16} strokeWidth={1.3} /></span></div>
    <span className="empty-eyebrow">A NEW STORY STARTS HERE</span>
    <h3>{hasJobs ? filter === 'active' ? '所有任务都已处理' : '还没有完成的作品' : '第一段故事，等你开场'}</h3>
    <p>{hasJobs ? filter === 'active' ? '可以开始新的创作，或在「全部」里查看历史记录。' : '完成的视频会出现在这里，随时播放与下载。' : <>在左侧写下描述，或选择一张图片。<br />生成的视频会安静地收藏在这里。</>}</p>
    <button className="empty-create" onClick={onCreate}><Plus size={16} /> 开始创作 <ArrowRight size={14} /></button>
  </div>;
}

function StatusBadge({ status }: { status: JobStatus }) {
  return <span className={`job-status status-${status}`}>{activeStatuses.includes(status) ? <span className="status-dot" /> : status === 'succeeded' ? <CheckCircle2 size={12} /> : status === 'failed' ? <CircleAlert size={12} /> : <X size={12} />}{statusLabels[status] || status}</span>;
}

function JobCard({ job, now, busy, onOpen, onCancel, onReuse, onDelete }: {
  job: Job; now: number; busy: boolean; onOpen: () => void; onCancel: () => void; onReuse: () => void; onDelete: () => void;
}) {
  const active = activeStatuses.includes(job.status);
  const elapsed = job.started_at ? (now - new Date(job.started_at).getTime()) / 1000 : null;
  return <article className={`work-card ${active ? 'work-active' : ''}`}>
    <button className="work-preview" onClick={onOpen} aria-label={`查看作品：${job.prompt.slice(0, 40)}`}>
      {job.status === 'succeeded' && job.video_url ? <>
        <video src={`${job.video_url}#t=0.1`} muted playsInline preload="metadata" aria-hidden="true" />
        <span className="preview-play"><Play size={20} fill="currentColor" strokeWidth={0} /></span>
        <span className="duration-label">{clipDuration(job)}</span>
      </> : <div className={`pending-preview ${job.status === 'failed' ? 'preview-failed' : ''}`}>
        {active ? <span className={`pending-symbol ${job.status !== 'queued' ? 'symbol-working' : ''}`}>{job.status === 'queued' ? <Clock3 size={27} strokeWidth={1.2} /> : <Aperture size={29} strokeWidth={1.3} />}</span>
          : job.status === 'failed' ? <CircleAlert size={28} strokeWidth={1.2} /> : <Film size={28} strokeWidth={1.1} />}
        <strong>{statusLabels[job.status]}</strong>
        <span>{job.status === 'queued' ? '前面的任务完成后开始' : job.status === 'starting' ? '正在提交到生成服务' : job.status === 'running' ? '等待资源、加载模型或生成视频' : job.status === 'failed' ? '查看详情了解原因' : '可以沿用描述再次创作'}</span>
        {job.status === 'running' && elapsed !== null && <span>已等待 {formatDuration(elapsed)}</span>}
        {active && <div className="stage-dots" aria-hidden="true">{['queued', 'starting', 'running'].map((step, index) => <i key={step} className={index <= activeStatuses.indexOf(job.status) ? 'on' : ''} />)}</div>}
      </div>}
      <span className="preview-mode">{job.input_id ? <ImagePlus size={11} /> : <Sparkles size={11} />}{job.input_id ? '图生视频' : '文生视频'}</span>
    </button>
    <div className="work-body"><div className="work-status-row"><StatusBadge status={job.status} /><time dateTime={job.created_at}>{formatDate(job.created_at)}</time></div><button className="work-prompt" onClick={onOpen}>{job.prompt}</button><div className="work-meta"><span>{job.width} × {job.height}</span><span>{clipDuration(job)}</span>{job.metrics?.output_bytes ? <span>{fileSize(job.metrics.output_bytes)}</span> : null}</div></div>
    <div className="work-actions"><button className="text-button" onClick={onReuse} title="填入原有参数，不会立即生成"><Copy size={13} /> 沿用参数</button><div>
      {job.download_url && <a className="icon-button" href={job.download_url} title="下载视频" aria-label="下载视频"><ArrowDownToLine size={16} /></a>}
      {job.status === 'queued' ? <button className="icon-button" onClick={onCancel} disabled={busy} title="取消排队" aria-label="取消排队">{busy ? <LoaderCircle className="spin" size={16} /> : <X size={16} />}</button>
        : !active && <button className="icon-button delete-button" onClick={onDelete} disabled={busy} title="删除记录" aria-label="删除记录"><Trash2 size={15} /></button>}
      <button className="icon-button" onClick={onOpen} title="作品详情" aria-label="作品详情"><ArrowUpRight size={17} /></button>
    </div></div>
  </article>;
}

function Modal({ label, children, onClose, wide = false }: { label: string; children: ReactNode; onClose: () => void; wide?: boolean }) {
  const dialog = useRef<HTMLDivElement>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    dialog.current?.querySelector<HTMLElement>('button, [href], input, [tabindex="0"]')?.focus();
    const keydown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') closeRef.current();
      if (event.key !== 'Tab') return;
      const focusable = dialog.current?.querySelectorAll<HTMLElement>('button:not(:disabled), [href], input:not(:disabled), video[controls], [tabindex="0"]');
      if (!focusable?.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    };
    document.addEventListener('keydown', keydown);
    return () => {
      document.body.style.overflow = previousOverflow;
      document.removeEventListener('keydown', keydown);
      previous?.focus();
    };
  }, []);
  return <div className="modal-backdrop" onMouseDown={event => { if (event.target === event.currentTarget) onClose(); }}><div ref={dialog} className={`modal-dialog ${wide ? 'modal-wide' : ''}`} role="dialog" aria-modal="true" aria-label={label}><button className="modal-close icon-button" onClick={onClose} aria-label="关闭弹窗"><X size={19} /></button>{children}</div></div>;
}

function JobDetail({ job, now, onReuse }: { job: Job; now: number; onReuse: () => void }) {
  return <div className="job-detail">
    <div className="detail-heading"><span className="eyebrow">YOUR CREATION</span><h2>作品详情</h2></div>
    {job.status === 'succeeded' && job.video_url ? <video className="detail-video" src={job.video_url} controls playsInline preload="metadata" />
      : <div className={`detail-placeholder ${job.status === 'failed' ? 'detail-error' : ''}`}>
        {activeStatuses.includes(job.status) ? <Aperture size={38} className={job.status !== 'queued' ? 'spin-slow' : ''} strokeWidth={1} /> : <Film size={38} strokeWidth={1} />}
        <h3>{statusLabels[job.status]}</h3>
        <p>{job.status === 'failed' ? job.error || '这次任务未能完成，可以调整描述或规格后重试。' : job.status === 'queued' ? '任务正在队列中等待。' : job.status === 'cancelled' ? '任务已取消，没有继续生成。' : '任务可能正在等待资源、加载模型或生成视频，完成后会自动更新。'}</p>
        {job.started_at && activeStatuses.includes(job.status) && <span>已等待 {formatDuration((now - new Date(job.started_at).getTime()) / 1000)}</span>}
      </div>}
    <div className="detail-content"><div className="detail-topline"><StatusBadge status={job.status} /><time>{formatDate(job.created_at)}</time></div><label>画面描述</label><p className="detail-prompt">{job.prompt}</p>
      <dl className="detail-properties"><div><dt>生成方式</dt><dd>{job.input_id ? '图生视频' : '文生视频'}</dd></div><div><dt>分辨率</dt><dd>{job.width} × {job.height}</dd></div><div><dt>时长 / 帧率</dt><dd>{clipDuration(job)} / {job.fps} FPS</dd></div><div><dt>随机种子</dt><dd>{job.seed}</dd></div>
        {job.metrics?.generation_seconds !== undefined && <div><dt>生成耗时</dt><dd>{formatDuration(job.metrics.generation_seconds)}</dd></div>}
        {job.metrics?.output_bytes !== undefined && <div><dt>文件大小</dt><dd>{fileSize(job.metrics.output_bytes)}</dd></div>}
      </dl>
      <div className="detail-actions"><button className="secondary-button" onClick={onReuse}><Copy size={15} /> 沿用参数</button>{job.download_url && <a className="primary-button" href={job.download_url}><ArrowDownToLine size={16} /> 下载视频</a>}</div>
    </div>
  </div>;
}
