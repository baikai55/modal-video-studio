import {
  Activity, Aperture, ArrowDownToLine, ArrowRight, ArrowUpRight, Check, CheckCircle2,
  ChevronDown, CircleAlert, Clock3, Clapperboard, Cloud, Copy, Film,
  ImagePlus, Images, Info, KeyRound, Layers3, LayoutDashboard, LoaderCircle, LockKeyhole, LogOut, Play, Plus,
  RefreshCw, Replace, Settings2, ShieldCheck, Sparkles, Trash2, WalletCards, WandSparkles, X, ZoomIn,
} from 'lucide-react';
import {
  useCallback, useEffect, useRef, useState,
  type FormEvent, type ReactNode,
} from 'react';
import { errorMessage, request } from './api';
import ImageViewer from './ImageViewer';
import type { WorkflowOption } from './types';
import UsagePage from './UsagePage';
import ShareKeysPage from './ShareKeysPage';
import ReferenceInputs, { JobMaterials, MediaPreview } from './ReferenceInputs';
import { DEFAULT_DURATION_SECONDS, MIN_DURATION_SECONDS, MAX_DURATION_SECONDS, VIDEO_FPS, autoImageSize, imageSizeError, framesForDuration, emptyMaterials, isImageMode, isReferenceMode, jobMaterials, jobMode, materialError, materialPayload, materialsFromJob, modeInfo, modelForMode, modes } from './generation-modes';
import { SHARE_KEY_MIN_LENGTH, SHARE_KEY_MAX_LENGTH, type GenerationMode, type ImageLoraOption, type ImageParameterOptions, type ImageParameters, type ImageSizeOptions, type Job, type JobStatus, type MaterialSelection, type Preset, type SessionIdentity, type SessionResponse, type StudioStatus, type Upload } from './types';

const activeStatuses: JobStatus[] = ['queued', 'starting', 'running', 'recovering'];
const WORKS_PAGE_SIZE = 30;
const MAX_JOBS_PER_REQUEST = 100;
const MAX_PROMPT_LENGTH = 5000;
const WORKFLOW_NOTES: Record<string, string> = {
  'sage-int8': '质量较高 · 速度中等',
  'sage-fp8': '质量较高 · 速度中等',
  'turbo-int8': '质量较低 · 速度快',
  'turbo-fp8': '质量较低 · 速度快',
};

// 原版 PyTorch 工作流不再出现在选项里；新任务默认使用第一个可用的视频工作流。
function defaultVideoWorkflow(options: WorkflowOption[]) {
  return options.find(option => !option.modes.some(isImageMode))?.id ?? '';
}
const PRESET_TABS = [
  { id: 'landscape', label: '横屏' },
  { id: 'portrait', label: '竖屏' },
  { id: 'square', label: '方形' },
] as const;
const statusLabels: Record<JobStatus, string> = {
  queued: '排队中', starting: '任务启动中', running: '处理中', recovering: '取回作品中',
  succeeded: '已完成', failed: '任务失败', cancelled: '已取消',
};

interface JobsPage { jobs: Job[]; next_cursor: string | null; }
type ImageUse = 'reference' | 'image' | 'image-edit';
type ImageSizeMode = 'auto' | 'ratio' | 'custom';
const IMAGE_SIZE_MODES: { id: ImageSizeMode; label: string }[] = [
  { id: 'auto', label: '自动' }, { id: 'ratio', label: '按比例' }, { id: 'custom', label: '自定义' },
];
const IMAGE_SIZE_LEVELS = ['1K', '2K', '4K'];
const IMAGE_PARAMETER_LABELS: Record<string, string> = { steps: '采样步数', cfg: '提示词引导（CFG）', shift: '采样偏移（Shift）', denoise: '重绘强度' };
type ImageLoraDraft = { id: string; strength: string };

function presetOrientation(preset: Pick<Preset, 'width' | 'height'>) {
  return preset.width === preset.height ? 'square' : preset.width > preset.height ? 'landscape' : 'portrait';
}

async function loadVisibleJobs(count: number): Promise<JobsPage> {
  const jobs: Job[] = [];
  let cursor: string | null = null;
  do {
    const query = new URLSearchParams({ limit: String(Math.min(count - jobs.length, MAX_JOBS_PER_REQUEST)) });
    if (cursor) query.set('before', cursor);
    const page: JobsPage = await request<JobsPage>('/jobs?' + query);
    jobs.push(...page.jobs);
    cursor = page.next_cursor;
  } while (cursor && jobs.length < count);
  return { jobs, next_cursor: cursor };
}

function ModeIcon({ mode, size = 16 }: { mode: GenerationMode; size?: number }) {
  const Icon = { text: Sparkles, image: ImagePlus, keyframes: Images, reference: Layers3, motion: Activity, edit: Replace, 'text-image': Images, 'image-edit': Replace }[mode];
  return <Icon size={size} />;
}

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
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1)} KiB`;
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MiB`;
  return `${(bytes / 1024 ** 3).toFixed(1)} GiB`;
}

function Brand({ compact = false }: { compact?: boolean }) {
  return <div className={`brand ${compact ? 'brand-compact' : ''}`}>
    <span className="brand-symbol"><Aperture size={23} strokeWidth={1.6} /></span>
    <span className="brand-name">映作<span>VIDEO STUDIO</span></span>
  </div>;
}

export default function App() {
  const [auth, setAuth] = useState<'loading' | 'anonymous' | 'authenticated' | 'unavailable'>('loading');
  const [identity, setIdentity] = useState<SessionIdentity | null>(null);
  const [sessionError, setSessionError] = useState('');

  const checkSession = useCallback(async () => {
    setAuth('loading');
    setSessionError('');
    try {
      const result = await request<SessionResponse>('/auth/session');
      setIdentity(result.authenticated ? result : null);
      setAuth(result.authenticated ? 'authenticated' : 'anonymous');
    } catch (error) {
      setSessionError(errorMessage(error));
      setAuth('unavailable');
    }
  }, []);

  useEffect(() => {
    void checkSession();
    const expired = () => {
      setSessionError('登录已失效，请重新输入密码或分享 Key。');
      setIdentity(null);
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
    onSuccess={result => { setIdentity(result); setSessionError(''); setAuth('authenticated'); }}
  />;
  return <Workbench identity={identity!} onLogout={() => { setIdentity(null); setAuth('anonymous'); }} />;
}

function Login({ initialError, unavailable, onRetry, onSuccess }: {
  initialError: string; unavailable: boolean; onRetry: () => Promise<void>; onSuccess: (identity: SessionIdentity) => void;
}) {
  const [credential, setCredential] = useState('');
  const [loginKind, setLoginKind] = useState<'key' | 'password'>('key');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(initialError);
  useEffect(() => setError(initialError), [initialError]);

  async function login(event: FormEvent) {
    event.preventDefault();
    if (!credential || busy) return;
    setBusy(true);
    setError('');
    try {
      const result = await request<SessionResponse>('/auth/login', { method: 'POST', body: JSON.stringify({ [loginKind]: credential }) });
      if (!result.authenticated) throw new Error('登录未成功，请重新输入。');
      setCredential('');
      onSuccess(result);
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
        <p className="muted">{loginKind === 'key' ? '输入朋友分享给你的 Key，开始创作。' : '使用管理员密码管理工作台和分享 Key。'}</p>
        <div className="mode-switch" role="group" aria-label="登录方式">
          <button type="button" className={loginKind === 'key' ? 'selected' : ''} aria-pressed={loginKind === 'key'} disabled={busy} onClick={() => { setLoginKind('key'); setCredential(''); setError(''); }}>分享 Key</button>
          <button type="button" className={loginKind === 'password' ? 'selected' : ''} aria-pressed={loginKind === 'password'} disabled={busy} onClick={() => { setLoginKind('password'); setCredential(''); setError(''); }}>管理员</button>
        </div>
        <form onSubmit={login}>
          <label htmlFor="credential">{loginKind === 'key' ? '分享 Key' : '管理员密码'}</label>
          <input id="credential" name={loginKind} type="password" autoComplete={loginKind === 'key' ? 'one-time-code' : 'current-password'}
            placeholder={loginKind === 'key' ? '输入分享 Key' : '输入管理员密码'} value={credential} onChange={event => setCredential(event.target.value)}
            minLength={loginKind === 'key' ? SHARE_KEY_MIN_LENGTH : undefined} maxLength={loginKind === 'key' ? SHARE_KEY_MAX_LENGTH : 1024}
            disabled={busy || unavailable} autoFocus required />
          {error && <div className="form-error" role="alert"><CircleAlert size={16} /><span>{error}</span></div>}
          {unavailable ? <button type="button" className="primary-button" onClick={() => void onRetry()}><RefreshCw size={17} /> 重新连接</button>
            : <button className="primary-button" disabled={!credential || busy}>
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

function Workbench({ identity, onLogout }: { identity: SessionIdentity; onLogout: () => void }) {
  const isAdmin = identity.role === 'admin';
  const [page, setPage] = useState<'studio' | 'works' | 'usage' | 'sharing'>('studio');
  const [status, setStatus] = useState<StudioStatus | null>(null);
  const [presets, setPresets] = useState<Preset[]>([]);
  const [imageOptions, setImageOptions] = useState<Record<string, ImageSizeOptions>>({});
  const [imageParameterOptions, setImageParameterOptions] = useState<Record<string, ImageParameterOptions>>({});
  const [imageParameterDrafts, setImageParameterDrafts] = useState<Record<string, Record<string, string>>>({});
  const [imageLoraDrafts, setImageLoraDrafts] = useState<Record<string, ImageLoraDraft[]>>({});
  const [workflows, setWorkflows] = useState<WorkflowOption[]>([]);
  const [gpus, setGpus] = useState<string[]>([]);
  const [gpu, setGpu] = useState('');
  const [workflow, setWorkflow] = useState('original');
  const [jobs, setJobs] = useState<Job[]>([]);
  const visibleJobLimit = useRef(WORKS_PAGE_SIZE);
  const [hasMoreJobs, setHasMoreJobs] = useState(false);
  const [showUnusedUploads, setShowUnusedUploads] = useState(false);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [toast, setToast] = useState('');
  const [mode, setMode] = useState<GenerationMode>('text');
  const [prompt, setPrompt] = useState('');
  const [presetId, setPresetId] = useState('preview');
  const [imageSizeMode, setImageSizeMode] = useState<ImageSizeMode>('auto');
  const [imageSizeLevel, setImageSizeLevel] = useState('1K');
  const [imageRatio, setImageRatio] = useState('1:1');
  const [imageWidth, setImageWidth] = useState('1024');
  const [imageHeight, setImageHeight] = useState('1024');
  const [duration, setDuration] = useState(String(DEFAULT_DURATION_SECONDS));
  const [seed, setSeed] = useState('');
  const [materials, setMaterials] = useState<MaterialSelection>(emptyMaterials);
  const [uploading, setUploading] = useState(false);
  const [confirmExample, setConfirmExample] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState('');
  const [filter, setFilter] = useState<'all' | 'active' | 'succeeded'>('all');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [currentJobId, setCurrentJobId] = useState<string | null>(null);
  const [deleteJob, setDeleteJob] = useState<Job | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [loggingOut, setLoggingOut] = useState(false);
  const [now, setNow] = useState(Date.now());
  const promptInput = useRef<HTMLTextAreaElement>(null);
  const jobsRef = useRef<Job[]>([]);
  const requestBusy = useRef(false);
  const refreshPending = useRef(false);
  const dataRevision = useRef(0);
  const lastRefresh = useRef(0);
  const mounted = useRef(true);

  const refresh = useCallback(async function refreshWorkspace(visible = false): Promise<void> {
    if (visible) setRefreshing(true);
    if (requestBusy.current) { refreshPending.current = true; return; }
    requestBusy.current = true;
    const revision = dataRevision.current;
    const results = await Promise.allSettled([
      request<StudioStatus>('/status'),
      request<{ presets: Preset[]; image_size_options: Record<string, ImageSizeOptions>; image_parameter_options: Record<string, ImageParameterOptions>; workflows: WorkflowOption[]; gpus: string[]; default_gpu: string }>('/presets'),
      loadVisibleJobs(visibleJobLimit.current),
    ]);
    if (mounted.current && revision === dataRevision.current) {
      const [statusResult, presetsResult, jobsResult] = results;
      if (statusResult.status === 'fulfilled') setStatus(statusResult.value);
      if (presetsResult.status === 'fulfilled') {
        setPresets(presetsResult.value.presets);
        setImageOptions(presetsResult.value.image_size_options);
        setImageParameterOptions(presetsResult.value.image_parameter_options);
        const nextWorkflows = presetsResult.value.workflows;
        setWorkflows(nextWorkflows);
        // 当前工作流不在选项里时（如历史默认 original），换用第一个视频工作流。
        setWorkflow(current => nextWorkflows.some(option => option.id === current)
          ? current : defaultVideoWorkflow(nextWorkflows) || current);
        setGpus(presetsResult.value.gpus);
        setGpu(current => current || presetsResult.value.default_gpu);
        setPresetId(current => presetsResult.value.presets.some(item => item.id === current)
          ? current : presetsResult.value.presets[0]?.id || 'preview');
      }
      if (jobsResult.status === 'fulfilled') {
        setJobs(jobsResult.value.jobs);
        setHasMoreJobs(jobsResult.value.next_cursor !== null);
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

  function insertReferenceTag(tag: string) {
    const start = promptInput.current?.selectionStart ?? prompt.length;
    const end = promptInput.current?.selectionEnd ?? start;
    const insertion = `${start > 0 && !/\s$/.test(prompt.slice(0, start)) ? ' ' : ''}${tag} `;
    const updated = prompt.slice(0, start) + insertion + prompt.slice(end);
    if (updated.length > MAX_PROMPT_LENGTH) { setFormError(`描述最多 ${MAX_PROMPT_LENGTH} 字，请留出空间后再插入参考标签。`); return; }
    setPrompt(updated);
    window.requestAnimationFrame(() => { promptInput.current?.focus(); promptInput.current?.setSelectionRange(start + insertion.length, start + insertion.length); });
  }

  function applyExample() {
    setPrompt(modeInfo(mode).example);
    setConfirmExample(false);
    window.requestAnimationFrame(() => promptInput.current?.focus());
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (submitting || uploading) return;
    setFormError('');
    if (!prompt.trim()) { setFormError('先描述一下想生成的画面。'); promptInput.current?.focus(); return; }
    const missingMaterial = materialError(mode, materials, workflow);
    if (missingMaterial) { setFormError(missingMaterial); return; }
    if (isImageMode(mode) && (sizeError || !imageSize)) { setFormError(sizeError || '请先选择有效图片尺寸。'); return; }
    if (isImageMode(mode) && (parameterError || !imageParameters)) { setFormError(parameterError || '请等待生图参数加载完成。'); return; }
    const durationNumber = Number(duration);
    if (!isImageMode(mode) && (!duration.trim() || !Number.isInteger(durationNumber) || durationNumber < MIN_DURATION_SECONDS || durationNumber > MAX_DURATION_SECONDS)) {
      setFormError(`视频时长应为 ${MIN_DURATION_SECONDS} 至 ${MAX_DURATION_SECONDS} 秒之间的整数。`);
      document.getElementById('duration')?.focus();
      return;
    }
    const seedNumber = seed.trim() === '' ? null : Number(seed);
    if (seedNumber !== null && (!Number.isSafeInteger(seedNumber) || seedNumber < 0 || seedNumber > 2147483647)) {
      setFormError('随机种子应为 0 至 2147483647 之间的整数。');
      return;
    }
    setSubmitting(true);
    try {
      const job = await request<Job>('/jobs', { method: 'POST', body: JSON.stringify({
        prompt: prompt.trim(), seed: seedNumber, mode,
        gpu, workflow,
        ...(isImageMode(mode) ? { image_parameters: imageParameters } : {}),
        ...(isImageMode(mode) ? imageSizeMode === 'auto' ? { preset_id: 'image-auto' }
          : { preset_id: 'image-custom', width: imageSize!.width, height: imageSize!.height }
          : { preset_id: presetId, duration_seconds: durationNumber }),
        ...(mode === 'text-image' ? {} : materialPayload(mode, materials)),
      }) });
      dataRevision.current += 1;
      jobsRef.current = [job, ...jobsRef.current.filter(item => item.id !== job.id)].slice(0, visibleJobLimit.current);
      setJobs(jobsRef.current);
      setCurrentJobId(job.id);
      window.requestAnimationFrame(() => document.getElementById('current-result')?.scrollIntoView({ behavior: 'smooth', block: 'start' }));
      setFilter('all');
      setToast('任务已加入队列，右侧会显示进度和生成结果。');
      void refresh();
    } catch (error) { setFormError(errorMessage(error)); }
    finally { setSubmitting(false); }
  }

  async function updateJob(job: Job, action: 'cancel' | 'recover') {
    setBusyId(job.id);
    try {
      const updated = await request<Job>(`/jobs/${encodeURIComponent(job.id)}/${action}`, { method: 'POST' });
      dataRevision.current += 1;
      setJobs(previous => previous.map(item => item.id === updated.id ? updated : item));
      jobsRef.current = jobsRef.current.map(item => item.id === updated.id ? updated : item);
      setToast(action === 'recover' ? '已安排从原任务取回作品。' : '已取消排队任务。');
      void refresh();
    } catch (error) { setToast(errorMessage(error)); }
    finally { setBusyId(null); }
  }

  async function remove() {
    if (!deleteJob) return;
    if (uploading || submitting) { setToast('请先等待素材上传或任务提交完成，再删除作品。'); return; }
    setBusyId(deleteJob.id);
    try {
      await request(`/jobs/${encodeURIComponent(deleteJob.id)}`, { method: 'DELETE' });
      dataRevision.current += 1;
      setJobs(previous => previous.filter(item => item.id !== deleteJob.id));
      jobsRef.current = jobsRef.current.filter(item => item.id !== deleteJob.id);
      const removedIds = new Set(jobMaterials(deleteJob).map(item => item.upload.id));
      const affectsDraft = [materials.input, materials.end, ...materials.images, materials.video]
        .some(upload => upload && removedIds.has(upload.id));
      if (affectsDraft) setMaterials(current => ({
        input: current.input && !removedIds.has(current.input.id) ? current.input : null,
        end: current.end && !removedIds.has(current.end.id) ? current.end : null,
        images: current.images.filter(upload => !removedIds.has(upload.id)),
        video: current.video && !removedIds.has(current.video.id) ? current.video : null,
        useVideoAudio: false,
      }));
      if (selectedId === deleteJob.id) setSelectedId(null);
      if (currentJobId === deleteJob.id) setCurrentJobId(null);
      setDeleteJob(null);
      setToast(affectsDraft ? '相关素材已从草稿移除，请重新上传。' : '作品已删除，已记录的用量会继续保留。');
      void refresh();
    } catch (error) { setToast(errorMessage(error)); }
    finally { setBusyId(null); }
  }

  function reuse(job: Job) {
    if (uploading || submitting) { setToast('请先等待素材上传或任务提交完成，再沿用参数。'); return; }
    setPrompt(job.prompt);
    if (isImageMode(jobMode(job))) {
      setImageSizeMode(job.preset_id === 'image-auto' ? 'auto' : 'custom');
      setImageWidth(String(job.width));
      setImageHeight(String(job.height));
      if (job.image_parameters) restoreImageParameters(job.workflow, jobMode(job), job.image_parameters);
    } else setPresetId(presets.some(preset => preset.id === job.preset_id) ? job.preset_id : presets[0]?.id || 'preview');
    setSeed(String(job.seed));
    if (!isImageMode(jobMode(job))) setDuration(String(Math.floor(job.num_frames / job.fps)));
    setMode(jobMode(job));
    setWorkflow(job.workflow === 'original' ? defaultVideoWorkflow(workflows) || 'original' : job.workflow);
    setGpu(job.gpu);
    setMaterials(materialsFromJob(job));
    setConfirmExample(false);
    setPage('studio');
    setSelectedId(null);
    setFormError('');
    window.requestAnimationFrame(() => {
      promptInput.current?.focus();
      document.getElementById('composer')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
    setToast(`${job.workflow === 'original' && defaultVideoWorkflow(workflows) ? '原工作流已换用当前默认，' : ''}${gpus.includes(job.gpu) ? '已填入这条作品的参数，修改后可再次生成。' : '已填入作品参数。原显卡现不可用，请确认本次显卡。'}`);
  }

  async function useGeneratedImage(job: Job, target: ImageUse) {
    if (uploading || submitting || busyId) { setToast('请先等待当前操作完成，再使用这张图片。'); return; }
    setBusyId(job.id);
    try {
      const input = await request<Upload>(`/jobs/${encodeURIComponent(job.id)}/use-as-input`, { method: 'POST' });
      setMaterials(target === 'image' ? { ...emptyMaterials(), input } : { ...emptyMaterials(), images: [input] });
      setMode(target);
      setWorkflow(target === 'image-edit' ? job.workflow : defaultVideoWorkflow(workflows) || 'original');
      if (target === 'image-edit') {
        setImageSizeMode('auto');
        setGpu(job.workflow === 'h3-image' ? 'H100' : job.gpu);
        if (job.image_parameters) restoreImageParameters(job.workflow, 'image-edit', job.image_parameters);
      } else {
        const matchingPreset = presets.find(preset => preset.width === job.width && preset.height === job.height)
          || presets.find(preset => presetOrientation(preset) === presetOrientation(job));
        if (matchingPreset) setPresetId(matchingPreset.id);
      }
      setPrompt('');
      setConfirmExample(false);
      setFormError('');
      setSelectedId(null);
      setPage('studio');
      window.requestAnimationFrame(() => {
        promptInput.current?.focus();
        document.getElementById('composer')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
      });
      setToast(target === 'image-edit' ? '图片已带入编辑表单，请描述要保留和修改的内容。'
        : target === 'reference' ? '图片已作为视频参考图，请填写动作、镜头与声音后提交。'
        : '图片已作为视频首帧，请填写动作、镜头与声音后提交。');
    } catch (error) { setToast(errorMessage(error)); }
    finally { setBusyId(null); }
  }

  function selectGenerationType(image: boolean) {
    if (image === isImageMode(mode)) return;
    setMode(image ? 'text-image' : 'text');
    setWorkflow(image ? 'z-image' : defaultVideoWorkflow(workflows) || 'original');
    setFormError('');
    setConfirmExample(false);
  }

  function changeWorkflow(next: string) {
    setWorkflow(next);
    if (next === 'h3-image') setGpu('H100');
    setFormError('');
  }

  function changeImageParameter(name: string, value: string) {
    const key = `${workflow}:${mode}`;
    setImageParameterDrafts(current => ({ ...current, [key]: { ...current[key], [name]: value } }));
  }

  function restoreImageParameters(targetWorkflow: string, targetMode: GenerationMode, parameters: ImageParameters) {
    const key = `${targetWorkflow}:${targetMode}`;
    setImageParameterDrafts(current => ({ ...current, [key]: Object.fromEntries(
      Object.entries(parameters).filter(([name]) => name !== 'loras').map(([name, value]) => [name, String(value)]),
    ) }));
    setImageLoraDrafts(current => ({ ...current, [key]: (parameters.loras ?? []).map(value => ({ id: value.id, strength: String(value.strength) })) }));
  }

  function toggleImageLora(lora: ImageLoraOption, enabled: boolean) {
    const key = `${workflow}:${mode}`;
    setImageLoraDrafts(current => ({ ...current, [key]: enabled
      ? [...(current[key] ?? []), { id: lora.id, strength: String(lora.default_strength) }]
      : (current[key] ?? []).filter(value => value.id !== lora.id),
    }));
  }

  function changeImageLoraStrength(id: string, strength: string) {
    const key = `${workflow}:${mode}`;
    setImageLoraDrafts(current => ({ ...current, [key]: (current[key] ?? []).map(value => value.id === id ? { id, strength } : value) }));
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
  const currentJob = jobs.find(job => job.id === currentJobId);
  const worksTitle = isAdmin ? '全部作品' : '我的作品';
  const draftIds = new Set([materials.input, materials.end, ...materials.images, materials.video].flatMap(item => item ? [item.id] : []));
  const isImageGeneration = isImageMode(mode);
  const parameterOptions = imageParameterOptions[workflow];
  const parameterDefaults = parameterOptions?.defaults[mode === 'image-edit' ? 'image-edit' : 'text-image'];
  const loraDraft = imageLoraDrafts[`${workflow}:${mode}`] ?? [];
  const availableLoras = parameterOptions?.loras.filter(lora => lora.modes.includes(mode)) ?? [];
  const parameterDraft = parameterDefaults ? {
    ...Object.fromEntries(Object.entries(parameterDefaults).filter(([name]) => name !== 'loras').map(([name, value]) => [name, String(value)])),
    ...imageParameterDrafts[`${workflow}:${mode}`],
  } : null;
  const imageParameters = parameterDefaults && parameterDraft ? {
    ...Object.fromEntries(Object.entries(parameterDefaults).filter(([name]) => name !== 'loras').map(([name, value]) => [name, typeof value === 'number' ? Number(parameterDraft[name]) : parameterDraft[name]])),
    loras: loraDraft.map(value => ({ id: value.id, strength: Number(value.strength) })),
  } as unknown as ImageParameters : null;
  let parameterError = '';
  if (isImageGeneration && parameterOptions && parameterDefaults && parameterDraft) {
    for (const [name, limits] of Object.entries(parameterOptions.limits)) {
      if (!(name in parameterDefaults)) continue;
      const value = Number(parameterDraft[name]);
      if (!parameterDraft[name].trim() || !Number.isFinite(value) || name === 'steps' && !Number.isInteger(value) || value < limits.min || value > limits.max) {
        parameterError = `${IMAGE_PARAMETER_LABELS[name]}应为 ${limits.min}–${limits.max} 之间的${name === 'steps' ? '整数' : '数字'}。`;
        break;
      }
    }
    if (!parameterError && !parameterOptions.samplers.includes(parameterDraft.sampler_name)) parameterError = '请选择可用采样器。';
    if (!parameterError && !parameterOptions.schedulers.includes(parameterDraft.scheduler)) parameterError = '请选择可用调度器。';
    for (const selection of loraDraft) {
      if (parameterError) break;
      const lora = availableLoras.find(value => value.id === selection.id);
      const limits = parameterOptions.lora_strength_limits;
      const strength = Number(selection.strength);
      if (!lora) parameterError = '所选 LoRA 不支持当前生成方式。';
      else if (!selection.strength.trim() || !Number.isFinite(strength) || strength < limits.min || strength > limits.max) parameterError = `${lora.label}强度应为 ${limits.min}–${limits.max} 之间的数字。`;
      else if (materials.images.length < lora.min_reference_images) parameterError = `${lora.label}需要至少 ${lora.min_reference_images} 张参考图。`;
    }
  }
  const currentPreset = presets.find(preset => preset.id === presetId);
  const presetTab = currentPreset ? presetOrientation(currentPreset) : 'landscape';
  const visiblePresets = presets.filter(preset => presetOrientation(preset) === presetTab);
  const sizeOptions = imageOptions[workflow];
  const imageSize = !sizeOptions ? null : imageSizeMode === 'auto'
    ? mode === 'image-edit' && !materials.images[0] ? null : autoImageSize(workflow, sizeOptions, mode === 'image-edit' ? materials.images[0] : undefined)
    : imageSizeMode === 'ratio' ? sizeOptions.sizes[imageSizeLevel]?.[imageRatio]
      : { width: imageWidth.trim() ? Number(imageWidth) : NaN, height: imageHeight.trim() ? Number(imageHeight) : NaN };
  const sizeError = !isImageGeneration || !sizeOptions ? ''
    : imageSizeMode === 'ratio' && !imageSize ? `${modelForMode(mode, workflow)} 不支持 ${imageSizeLevel}，请选择可用档位。`
      : imageSizeMode === 'auto' && imageSize?.width === 0 ? '正在读取图 1 的实际尺寸…'
        : imageSize ? imageSizeError(sizeOptions, imageSize.width, imageSize.height) : '';
  const materialProblem = materialError(mode, materials, workflow);
  const durationNumber = Number(duration);
  const validDuration = duration.trim() !== '' && Number.isInteger(durationNumber) && durationNumber >= MIN_DURATION_SECONDS && durationNumber <= MAX_DURATION_SECONDS;
  const displayedWorkflows = workflows.filter(option => isImageGeneration === option.modes.some(isImageMode));
  const availableWorkflows = displayedWorkflows.filter(option => option.modes.includes(mode)
    && (option.id === 'h3-image' ? gpu === 'H100' : gpu === 'L40S' || gpu === 'H100'));
  const validWorkflow = availableWorkflows.some(option => option.id === workflow);
  const selectionError = gpus.length && !gpus.includes(gpu) ? '原显卡当前不可用，请选择本次生成的显卡。'
    : workflows.length && !validWorkflow ? '已选工作流不支持当前生成方式或显卡，请重新选择工作流。' : '';
  const ready = status?.configured === true && (isImageGeneration ? !!imageSize && !sizeError && !!imageParameters && !parameterError : !!currentPreset) && gpus.includes(gpu) && validWorkflow;

  return <div className="studio-shell">
    <header className="topbar">
      <Brand />
      <nav className="workspace-navigation" aria-label="工作台导航">
        <button type="button" className={page === 'studio' ? 'active' : ''} aria-pressed={page === 'studio'} aria-controls="studio-panel" onClick={() => setPage('studio')}><LayoutDashboard size={16} /> 工作台</button>
        <button type="button" className={page === 'works' ? 'active' : ''} aria-pressed={page === 'works'} aria-controls="works-panel" onClick={() => setPage('works')}><Film size={16} /> {worksTitle}</button>
        {isAdmin && <button type="button" className={page === 'usage' ? 'active' : ''} aria-pressed={page === 'usage'} aria-controls="usage-panel" onClick={() => setPage('usage')}><WalletCards size={16} /> 余额与用量</button>}
        {isAdmin && <button type="button" className={page === 'sharing' ? 'active' : ''} aria-pressed={page === 'sharing'} aria-controls="sharing-panel" onClick={() => setPage('sharing')}><KeyRound size={16} /> 分享管理</button>}
      </nav>
      <div className="topbar-right">
        <span className="identity-label" title={identity.name}>{identity.name}</span>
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
        <div><span className="eyebrow"><span /> YOUR CREATIVE SPACE</span><h1>让想象，开始流动。</h1><p>从文字、图片或一段动作出发，创作下一段故事。</p></div>
        <div className="model-tag"><span className="model-icon"><Sparkles size={19} strokeWidth={1.5} /></span><div><span className="model-label">当前生成模型</span><strong>{modelForMode(mode, workflow)}</strong></div></div>
      </section>

      {status?.provider === 'fake' && <div className="notice-banner demo-banner" role="status"><Info size={18} /><span><strong>本地演示模式</strong> · 当前使用测试执行器，不会调用 GPU，也不代表真实模型生成效果。</span></div>}
      {!loading && status && !status.configured && <div className="notice-banner" role="status"><Settings2 size={18} /><span><strong>生成服务尚未就绪</strong><br />{status.message || '完成推理服务配置后，即可提交生成任务。你可以先准备描述和素材。'}</span></div>}
      {loadError && <div className="notice-banner error-banner" role="alert"><CircleAlert size={18} /><span>{loadError} 现有内容会保留。</span><button className="text-button" onClick={() => void refresh(true)} disabled={refreshing}>重新连接<RefreshCw size={14} className={refreshing ? 'spin' : ''} /></button></div>}

      <div className="workspace-layout">
        <aside className="composer-panel" id="composer">
          <div className="section-heading"><h2><WandSparkles size={18} /> 新建{isImageGeneration ? '图片' : '视频'}</h2><span className="section-overline">CREATE</span></div>
          <form onSubmit={submit} noValidate>
            <div className="mode-switch" role="group" aria-label="生成类型">
              <button type="button" className={!isImageGeneration ? 'selected' : ''} aria-pressed={!isImageGeneration} disabled={uploading || submitting} onClick={() => selectGenerationType(false)}><Film size={16} />生视频</button>
              <button type="button" className={isImageGeneration ? 'selected' : ''} aria-pressed={isImageGeneration} disabled={uploading || submitting} onClick={() => selectGenerationType(true)}><Images size={16} />生图</button>
            </div>
            <div className="mode-grid" role="group" aria-label="生成方式">{modes.filter(item => isImageMode(item.id) === isImageGeneration).map(item => <button key={item.id} type="button" className={mode === item.id ? 'selected' : ''} onClick={() => {
              setMode(item.id);
              if (item.id === 'image-edit') setMaterials(current => ({ ...emptyMaterials(), images: current.images }));
              else if (!isReferenceMode(item.id)) setMaterials(current => ({ ...current, useVideoAudio: false }));
              setFormError(''); setConfirmExample(false);
            }} aria-pressed={mode === item.id} disabled={uploading || submitting}><ModeIcon mode={item.id} />{item.label}</button>)}</div>
            <p className="mode-description">{modeInfo(mode).description}</p>
            <ReferenceInputs mode={mode} workflow={workflow} value={materials} onChange={setMaterials} onBusyChange={setUploading} onInsertTag={insertReferenceTag} disabled={submitting} />
            {mode === 'image' && materials.input && <div className="prompt-actions"><button type="button" className="text-button" disabled={uploading || submitting} onClick={() => {
              setMaterials({ ...materials, images: [materials.input!], video: null, useVideoAudio: false });
              setMode('reference'); setFormError(''); setConfirmExample(false);
              window.requestAnimationFrame(() => promptInput.current?.focus());
            }}><Layers3 size={13} />用这张图作参考 · 不固定首帧<ArrowRight size={13} /></button></div>}

            <div className="form-field prompt-field">
              <div className="field-label"><label htmlFor="prompt">{mode === 'image-edit' ? '描述要保留和修改的内容' : mode === 'text' || isImageGeneration ? '描述你想看到的画面' : '描述动作、镜头与声音'}</label><span>{prompt.length}<span className="muted-divider"> / </span>{MAX_PROMPT_LENGTH}</span></div>
              <textarea id="prompt" ref={promptInput} value={prompt} maxLength={MAX_PROMPT_LENGTH} onChange={event => setPrompt(event.target.value)}
                placeholder={modeInfo(mode).example}
                rows={7} disabled={submitting} />
              <p className="input-hint"><Sparkles size={12} />{mode === 'image-edit' ? workflow === 'z-image'
                ? 'Z-Image 支持单图重绘，可在生图参数中调整重绘强度；请完整描述目标画面。'
                : 'H3-Image 支持 1–16 张参考图。用图片标签说明各张图的用途，写清要保留和修改的部分。'
                : isImageGeneration ? '描述人物外貌、服装、构图、光线和风格。' : '描述主体、动作、镜头和声音，会让画面更接近想象。'}</p>
              {isImageGeneration && workflow === 'h3-image' && <p className="input-hint">直接使用你的原文；模型更适合完整、详细的英文描述。</p>}
              <div className="prompt-actions"><button type="button" className="text-button" disabled={submitting} onClick={() => prompt.trim() ? setConfirmExample(true) : applyExample()}><Copy size={12} />填入{modeInfo(mode).label}示例</button></div>
              {confirmExample && <div className="prompt-example-confirm"><p>用示例替换当前描述？替换后仍可自由编辑。</p><div><button type="button" className="text-button" disabled={submitting} onClick={applyExample}>替换为示例</button><button type="button" className="text-button" onClick={() => setConfirmExample(false)}>保留当前描述</button></div></div>}
            </div>

            <div className="workflow-fields">
              <label>显卡<select value={gpu} onChange={event => setGpu(event.target.value)} disabled={submitting || !gpus.length}>
                {gpu && !gpus.includes(gpu) && <option value={gpu} disabled>{gpu}（当前不可用）</option>}
                {gpus.map(item => <option key={item} value={item}>{item}</option>)}
              </select></label>
              <label>工作流<select value={workflow} onChange={event => changeWorkflow(event.target.value)} disabled={submitting || !displayedWorkflows.length}>
                {!displayedWorkflows.some(option => option.id === workflow) && <option value={workflow} disabled>请重新选择工作流</option>}
                {displayedWorkflows.map(option => <option key={option.id} value={option.id} disabled={isImageGeneration ? !option.modes.includes(mode) : !availableWorkflows.some(available => available.id === option.id)}>
                  {option.label}{option.id === 'h3-image' && '（使用 H100）'}{!isImageGeneration && <>（{WORKFLOW_NOTES[option.id]}{!option.modes.includes(mode) ? '；需参考模式' : gpu !== 'L40S' && gpu !== 'H100' ? '；此显卡不可用' : ''}）</>}
                </option>)}
              </select></label>
            </div>
            {!isImageGeneration && displayedWorkflows.length > 0 && <p className="workflow-description">已接入 {displayedWorkflows.length} 种工作流，当前生成方式可用 {availableWorkflows.length} 种。{displayedWorkflows.some(option => !option.modes.includes(mode)) && 'FP8 和 Turbo 可用于图片参考、动作迁移、视频人物替换。'}</p>}
            {isImageGeneration ? <fieldset className="preset-fieldset"><legend>图片尺寸</legend>
              <div className="preset-tabs" role="group" aria-label="图片尺寸方式">
                {IMAGE_SIZE_MODES.map(item => <button key={item.id} type="button" aria-pressed={imageSizeMode === item.id}
                  disabled={submitting} onClick={() => { setImageSizeMode(item.id); setFormError(''); }}>{item.label}</button>)}
              </div>
              {!sizeOptions ? <div className="preset-placeholder">{loading ? '正在读取图片尺寸…' : '连接恢复后可选择尺寸'}</div> : <>
                {imageSizeMode === 'auto' ? <div className="image-auto-size">
                  <strong>{imageSize && imageSize.width > 0 ? `${imageSize.width} × ${imageSize.height}` : '添加参考图后自动计算'}</strong>
                  <p>{mode === 'image-edit' ? workflow === 'h3-image'
                    ? '按图 1 的比例计算，短边调整到 1024–2048 像素。'
                    : '沿用图 1 的宽高，超出模型像素上限时等比缩小。'
                    : `文生图使用模型推荐的 ${sizeOptions.default_size} × ${sizeOptions.default_size} 方形尺寸。`}</p>
                </div> : imageSizeMode === 'ratio' ? <>
                  <div className="image-levels" role="group" aria-label="图片分辨率档位">
                    {IMAGE_SIZE_LEVELS.map(level => <button key={level} type="button" aria-pressed={imageSizeLevel === level}
                      disabled={submitting || !sizeOptions.levels.includes(level)} title={!sizeOptions.levels.includes(level) ? 'Z-Image 不支持此档位' : undefined}
                      onClick={() => { setImageSizeLevel(level); setFormError(''); }}>{level}</button>)}
                  </div>
                  <div className="preset-grid image-ratio-grid" role="group" aria-label="图片比例">
                    {sizeOptions.ratios.map(ratio => {
                      const size = sizeOptions.sizes[imageSizeLevel]?.[ratio];
                      return <label key={ratio} className={`preset-option ${imageRatio === ratio ? 'selected' : ''}`}>
                        <input type="radio" name="image-ratio" value={ratio} checked={imageRatio === ratio} disabled={submitting || !size}
                          onChange={() => { setImageRatio(ratio); setFormError(''); }} />
                        <span className="preset-title">{ratio}<span className="radio-dot">{imageRatio === ratio && <Check size={10} strokeWidth={3} />}</span></span>
                        <span className="preset-spec">{size ? `${size.width} × ${size.height}` : '此档位不可用'}</span>
                      </label>;
                    })}
                  </div>
                  <p className="preset-description">按参考网站的档位提供尺寸；显示的是模型实际生成宽高。{workflow === 'z-image' && 'Z-Image 支持 1K / 2K。'}</p>
                </> : <div className="image-custom-size">
                  <label htmlFor="image-width">宽度<input id="image-width" type="number" inputMode="numeric" min={sizeOptions.alignment}
                    max={sizeOptions.max_side} step={sizeOptions.alignment} value={imageWidth} disabled={submitting}
                    onChange={event => { setImageWidth(event.target.value); setFormError(''); }} /></label>
                  <span aria-hidden="true">×</span>
                  <label htmlFor="image-height">高度<input id="image-height" type="number" inputMode="numeric" min={sizeOptions.alignment}
                    max={sizeOptions.max_side} step={sizeOptions.alignment} value={imageHeight} disabled={submitting}
                    onChange={event => { setImageHeight(event.target.value); setFormError(''); }} /></label>
                </div>}
                <p className="preset-description">宽高为 {sizeOptions.alignment} 的倍数；总像素 {(sizeOptions.min_pixels / 1_000_000).toFixed(2)}–{(sizeOptions.max_pixels / 1_000_000).toFixed(2)} MP；最长边 {sizeOptions.max_side} 像素，最大比例 3:1。尺寸越大，生成时间和费用越高。</p>
              </>}
            </fieldset> : <fieldset className="preset-fieldset"><legend>生成规格</legend>
              <div className="preset-tabs" role="tablist" aria-label="画面方向">
                {PRESET_TABS.map(tab => <button key={tab.id} id={`preset-tab-${tab.id}`} type="button" role="tab" aria-selected={presetTab === tab.id} aria-controls={`preset-panel-${tab.id}`}
                  disabled={submitting || !presets.some(preset => presetOrientation(preset) === tab.id)} onClick={() => {
                    const preset = presets.find(item => presetOrientation(item) === tab.id);
                    if (preset) setPresetId(preset.id);
                  }}>{tab.label}</button>)}
              </div>
              <div className="preset-grid" id={`preset-panel-${presetTab}`} role="tabpanel" aria-labelledby={`preset-tab-${presetTab}`}>
                {presets.length ? visiblePresets.map(preset => <label key={preset.id} className={`preset-option ${presetId === preset.id ? 'selected' : ''}`}>
                  <input type="radio" name="preset" value={preset.id} checked={presetId === preset.id} onChange={() => setPresetId(preset.id)} disabled={submitting} />
                  <span className="preset-title">{preset.label.replace(/^(横屏|竖屏|方形) · /, '')}<span className="radio-dot">{presetId === preset.id && <Check size={10} strokeWidth={3} />}</span></span>
                  <span className="preset-spec">{preset.width} × {preset.height}</span>
                </label>) : <div className="preset-placeholder">{loading ? '正在载入生成规格…' : '连接恢复后可选择规格'}</div>}
              </div>
              {currentPreset?.description && <p className="preset-description">{currentPreset.description}</p>}
            </fieldset>}

            {!isImageGeneration && <div className="form-field duration-field">
              <div className="field-label"><label htmlFor="duration">视频时长</label><span>秒</span></div>
              <input id="duration" type="number" inputMode="numeric" min={MIN_DURATION_SECONDS} max={MAX_DURATION_SECONDS} step="1" value={duration} onChange={event => setDuration(event.target.value)} disabled={submitting} required aria-describedby="duration-hint" />
              <p id="duration-hint" className="preset-description">填写 {MIN_DURATION_SECONDS}–{MAX_DURATION_SECONDS} 秒的整数。{validDuration && <>预计成片约 {clipDuration({ num_frames: framesForDuration(durationNumber), fps: VIDEO_FPS })}，时长越长，生成时间和费用越高。</>}</p>
            </div>}


            <details className="advanced-options" open={isImageGeneration}><summary><span><Settings2 size={15} /> {isImageGeneration ? '生图参数' : '更多设置'}</span><ChevronDown size={15} /></summary>
              <div className="advanced-content">
                {isImageGeneration && (parameterOptions && parameterDefaults && parameterDraft ? <>
                  <div className="image-parameter-grid">
                    {Object.entries(parameterOptions.limits).filter(([name]) => name in parameterDefaults).map(([name, limits]) => <div key={name}>
                      <label htmlFor={`image-${name}`}>{IMAGE_PARAMETER_LABELS[name]}</label>
                      <input id={`image-${name}`} type="number" inputMode={name === 'steps' ? 'numeric' : 'decimal'} min={limits.min} max={limits.max} step={limits.step}
                        value={parameterDraft[name]} onChange={event => changeImageParameter(name, event.target.value)} disabled={submitting} />
                    </div>)}
                    <div><label htmlFor="image-sampler">采样器</label><select id="image-sampler" value={parameterDraft.sampler_name} onChange={event => changeImageParameter('sampler_name', event.target.value)} disabled={submitting}>
                      {parameterOptions.samplers.map(name => <option key={name} value={name}>{name}</option>)}
                    </select></div>
                    <div><label htmlFor="image-scheduler">调度器</label><select id="image-scheduler" value={parameterDraft.scheduler} onChange={event => changeImageParameter('scheduler', event.target.value)} disabled={submitting}>
                      {parameterOptions.schedulers.map(name => <option key={name} value={name}>{name}</option>)}
                    </select></div>
                  </div>
                  <fieldset className="image-lora-list"><legend>LoRA 附加模型 <span>可选，默认关闭</span></legend>
                    {availableLoras.map(lora => {
                      const selectedLora = loraDraft.find(value => value.id === lora.id);
                      return <div className="image-lora-row" key={lora.id}>
                        <label className="image-lora-choice" htmlFor={`image-lora-${lora.id}`}><input id={`image-lora-${lora.id}`} type="checkbox" checked={!!selectedLora}
                          onChange={event => toggleImageLora(lora, event.target.checked)} disabled={submitting} />{lora.label}</label>
                        <div className="image-lora-strength"><label htmlFor={`image-lora-strength-${lora.id}`}>强度</label><input id={`image-lora-strength-${lora.id}`} type="number" inputMode="decimal"
                          min={parameterOptions.lora_strength_limits.min} max={parameterOptions.lora_strength_limits.max} step={parameterOptions.lora_strength_limits.step}
                          value={selectedLora?.strength ?? String(lora.default_strength)} onChange={event => changeImageLoraStrength(lora.id, event.target.value)} disabled={submitting || !selectedLora} /></div>
                        <p>{lora.description}{lora.trigger && <> 触发词：<code>{lora.trigger}</code>，请自行加入画面描述。</>}</p>
                      </div>;
                    })}
                  </fieldset>
                  {parameterDefaults.negative_prompt !== undefined && <div className="image-negative-field"><label htmlFor="image-negative-prompt">负面提示词 <span>可选</span></label>
                    <textarea id="image-negative-prompt" rows={3} maxLength={2000} value={parameterDraft.negative_prompt} onChange={event => changeImageParameter('negative_prompt', event.target.value)} placeholder="描述不希望出现的元素" disabled={submitting} />
                  </div>}
                  <p className="image-parameter-hint">{workflow === 'h3-image' ? 'H3-Image 官方推荐 6 步、CFG 1。当前流程没有温度、负面提示词和保留原图强度的调节项。'
                    : `Z-Image 默认 30 步、CFG 4、Shift 3。${mode === 'image-edit' ? '重绘强度默认 0.55；调高会更大幅度改变原图，调低会保留更多原图。' : ''}`}</p>
                  <p className="image-parameter-hint">增加步数会延长生成时间，不保证更遵守提示词。固定种子、每次只改一个参数，方便比较结果。</p>
                </> : <p>正在读取生图参数…</p>)}
                <label htmlFor="seed">随机种子 <span>可选</span></label><input id="seed" type="number" inputMode="numeric" min="0" max="2147483647" step="1" value={seed} onChange={event => setSeed(event.target.value)} placeholder="留空，每次随机" disabled={submitting} /><p>固定种子，方便对比不同描述带来的变化。</p>
              </div>
            </details>

            {(formError || selectionError || sizeError || parameterError || mode === 'image-edit' && materials.images.length > 0 && materialProblem) && <div className="form-error" role="alert"><CircleAlert size={16} /><span>{formError || selectionError || sizeError || parameterError || materialProblem}</span></div>}
            <button type="submit" className="primary-button generate-button" disabled={!ready || !prompt.trim() || submitting || uploading || !!materialProblem}>
              {submitting ? <LoaderCircle size={18} className="spin" /> : <Sparkles size={18} />}
              {submitting ? '正在提交…' : isImageGeneration ? '生成图片' : '生成视频'}<ArrowUpRight size={17} className="button-tail" />
            </button>
            <div className="generation-note"><Cloud size={14} /><span>按需启动 · 任务依次生成<br /><span>首次启动可能需要等待，提交后可关闭页面。</span></span></div>
          </form>
        </aside>

        <section className="result-panel" id="current-result" aria-label="本次生成预览">
          {currentJob ? <>
            {page === 'studio' && <JobDetail job={currentJob} now={now} loraOptions={imageParameterOptions[currentJob.workflow]?.loras ?? []} onReuse={() => reuse(currentJob)} onUseImage={target => void useGeneratedImage(currentJob, target)} onRecover={() => void updateJob(currentJob, 'recover')} busy={busyId === currentJob.id} title="本次生成" />}
            <div className="result-footer"><p>任务和作品会保存在“{worksTitle}”，离开工作台后仍可查看。</p><button type="button" className="text-button" onClick={() => setPage('works')}>查看{worksTitle}<ArrowRight size={14} /></button>
              {currentJob.status === 'queued' && <button type="button" className="secondary-button" disabled={busyId === currentJob.id} onClick={() => void updateJob(currentJob, 'cancel')}>{busyId === currentJob.id ? <LoaderCircle className="spin" size={14} /> : <X size={14} />}取消排队</button>}
            </div>
          </> : <>
            <div className="result-intro"><div><h2>本次生成</h2><Clapperboard size={23} strokeWidth={1.4} /></div><p>{isImageGeneration ? '提交后，这里会显示任务状态和生成的图片。完成后可下载或用于图生视频。' : '提交后，这里会显示任务状态和完成的视频。生成成功后可直接播放、下载。'}</p></div>
            <div className="creation-guide"><h3><ModeIcon mode={mode} />{modeInfo(mode).label} · 描述参考</h3><p>{modeInfo(mode).description}</p><blockquote>{modeInfo(mode).example}</blockquote>
              <dl className="prompt-guide-points">{isImageGeneration ? <><div><dt>人物</dt><dd>写清外貌、服装和神情。</dd></div><div><dt>构图</dt><dd>说明半身、全身或特写。</dd></div><div><dt>光线</dt><dd>描述光源、时间与色调。</dd></div><div><dt>风格</dt><dd>选择摄影、插画或电影感。</dd></div></> : <><div><dt>画面</dt><dd>写清主体、场景和光线。</dd></div><div><dt>动作</dt><dd>描述接下来发生的变化。</dd></div><div><dt>镜头</dt><dd>说明推进、跟随或固定镜头。</dd></div><div><dt>声音</dt><dd>补充环境声、音乐或人物声音。</dd></div></>}</dl>
            </div>
            <div className="result-footer"><p>历史作品和进行中的任务都在“{worksTitle}”。</p><button type="button" className="text-button" onClick={() => setPage('works')}>查看{worksTitle}<ArrowRight size={14} /></button></div>
          </>}
        </section>
      </div>
      </div>

      <div id="works-panel" className="works-page" hidden={page !== 'works'}>
        {page === 'works' && <section className="gallery-panel" aria-label="作品与生成任务">
          <div className="gallery-heading"><div><h1>{worksTitle}<span className="count-label">{jobs.length}</span></h1><p>{isAdmin ? '查看你的作品和朋友通过分享 Key 创建的作品。' : '保存每一次灵感成形的瞬间。'}</p></div><button type="button" className="icon-button refresh-button" aria-label="刷新作品" title="刷新作品" onClick={() => void refresh(true)} disabled={refreshing}><RefreshCw size={17} className={refreshing ? 'spin' : ''} /></button></div>
          {loadError && <div className="notice-banner error-banner" role="alert"><CircleAlert size={18} /><span>{loadError}</span><button className="text-button" onClick={() => void refresh(true)} disabled={refreshing}>重新连接<RefreshCw size={14} className={refreshing ? 'spin' : ''} /></button></div>}
          <div className="gallery-toolbar"><div className="filter-tabs" role="group" aria-label="筛选作品">
            <button className={filter === 'all' ? 'active' : ''} aria-pressed={filter === 'all'} onClick={() => setFilter('all')}>全部</button>
            <button className={filter === 'active' ? 'active' : ''} aria-pressed={filter === 'active'} onClick={() => setFilter('active')}>进行中{activeCount > 0 && <span>{activeCount}</span>}</button>
            <button className={filter === 'succeeded' ? 'active' : ''} aria-pressed={filter === 'succeeded'} onClick={() => setFilter('succeeded')}>已完成{completedCount > 0 && <span>{completedCount}</span>}</button>
          </div><button type="button" className="text-button" disabled={uploading || submitting} onClick={() => setShowUnusedUploads(true)}><Trash2 size={14} />清理闲置素材</button></div>

          {loading ? <div className="gallery-empty"><LoaderCircle size={27} className="spin" /><h3>正在载入作品</h3><p>稍等片刻，工作台马上就绪。</p></div>
            : filteredJobs.length === 0 ? <EmptyGallery filter={filter} hasJobs={jobs.length > 0} onCreate={() => { setPage('studio'); setFilter('all'); window.requestAnimationFrame(() => { promptInput.current?.focus(); document.getElementById('composer')?.scrollIntoView({ behavior: 'smooth', block: 'start' }); }); }} />
            : <div className="works-grid">{filteredJobs.map(job => <JobCard key={job.id} job={job} now={now} busy={busyId === job.id}
              onOpen={() => setSelectedId(job.id)} onCancel={() => void updateJob(job, 'cancel')} onReuse={() => reuse(job)} onUseImage={target => void useGeneratedImage(job, target)} onDelete={() => setDeleteJob(job)} />)}</div>}

          {hasMoreJobs && <button type="button" className="secondary-button older-works" disabled={refreshing} onClick={() => {
            visibleJobLimit.current = jobs.length + WORKS_PAGE_SIZE;
            dataRevision.current += 1;
            void refresh(true);
          }}>{refreshing ? '正在加载…' : '加载更早作品'}</button>}

          {activeCount > 0 && <div className="queue-note"><Clock3 size={14} /><span>任务状态自动更新。等待模型启动和生成期间，无需一直停留在此页面。</span></div>}
          {!loading && jobs.length > 0 && <div className="gallery-footnote"><span>{isAdmin ? '管理员可管理全部作品' : '作品仅你和管理员可见'}</span>{status && status.output_bytes > 0 && <span>已保存 {fileSize(status.output_bytes)}</span>}</div>}
        </section>}
      </div>

      {isAdmin && <div id="usage-panel" hidden={page !== 'usage'}>
        <UsagePage active={page === 'usage'} provider={status?.provider} activityKey={jobs.map(job => `${job.id}:${job.status}:${job.completed_at || ''}`).join('|')} />
      </div>}
      {isAdmin && page === 'sharing' && <div id="sharing-panel"><ShareKeysPage /></div>}

      <footer className="studio-footer"><span><Aperture size={13} /> 映作 · 每一帧，都由你开始</span><span>PRIVATE VIDEO STUDIO</span></footer>
    </main>

    {toast && <div className="toast" role="status"><Info size={17} /><span>{toast}</span><button aria-label="关闭提示" onClick={() => setToast('')}><X size={15} /></button></div>}
    {showUnusedUploads && <Modal label="清理闲置素材" onClose={() => setShowUnusedUploads(false)}><UnusedUploads draftIds={draftIds} /></Modal>}
    {selected && <Modal label="作品详情" onClose={() => setSelectedId(null)} wide><JobDetail job={selected} now={now} loraOptions={imageParameterOptions[selected.workflow]?.loras ?? []} onReuse={() => reuse(selected)} onUseImage={target => void useGeneratedImage(selected, target)} onRecover={() => void updateJob(selected, 'recover')} busy={busyId === selected.id} title="作品详情" /></Modal>}
    {deleteJob && <Modal label="删除作品" onClose={() => { if (!busyId) setDeleteJob(null); }}>
      <div className="delete-dialog"><span className="delete-icon"><Trash2 size={23} /></span><h2>删除这条{deleteJob.status === 'succeeded' ? '作品' : '记录'}？</h2><p>对应的作品文件与记录会移除，已记录的用量会保留。删除后无法恢复，请先下载想保留的作品。</p><div className="dialog-actions"><button className="secondary-button" onClick={() => setDeleteJob(null)} disabled={busyId === deleteJob.id}>保留</button><button className="danger-button" onClick={() => void remove()} disabled={busyId === deleteJob.id}>{busyId === deleteJob.id ? <LoaderCircle className="spin" size={16} /> : <Trash2 size={16} />}确认删除</button></div></div>
    </Modal>}
  </div>;
}

function EmptyGallery({ filter, hasJobs, onCreate }: { filter: string; hasJobs: boolean; onCreate: () => void }) {
  return <div className="gallery-empty">
    <div className="empty-frames" aria-hidden="true"><div className="empty-frame back-frame" /><div className="empty-frame front-frame"><Clapperboard size={32} strokeWidth={1.1} /></div><span className="empty-star"><Plus size={16} strokeWidth={1.3} /></span></div>
    <span className="empty-eyebrow">A NEW STORY STARTS HERE</span>
    <h3>{hasJobs ? filter === 'active' ? '所有任务都已处理' : '还没有完成的作品' : '第一段故事，等你开场'}</h3>
    <p>{hasJobs ? filter === 'active' ? '可以开始新的创作，或在「全部」里查看历史记录。' : '完成的作品会出现在这里，随时查看与下载。' : <>点击“开始创作”，描述画面或准备素材。<br />生成的图片和视频会保存在这里，随时查看与下载。</>}</p>
    <button className="empty-create" onClick={onCreate}><Plus size={16} /> 开始创作 <ArrowRight size={14} /></button>
  </div>;
}

function StatusBadge({ status }: { status: JobStatus }) {
  return <span className={`job-status status-${status}`}>{activeStatuses.includes(status) ? <span className="status-dot" /> : status === 'succeeded' ? <CheckCircle2 size={12} /> : status === 'failed' ? <CircleAlert size={12} /> : <X size={12} />}{statusLabels[status] || status}</span>;
}

function JobCard({ job, now, busy, onOpen, onCancel, onReuse, onUseImage, onDelete }: {
  job: Job; now: number; busy: boolean; onOpen: () => void; onCancel: () => void; onReuse: () => void; onUseImage: (target: ImageUse) => void; onDelete: () => void;
}) {
  const preview = useRef<HTMLButtonElement>(null);
  const [previewVisible, setPreviewVisible] = useState(false);
  useEffect(() => {
    if (job.status !== 'succeeded' || (!job.image_url && !job.video_url) || !preview.current) return;
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) return;
      setPreviewVisible(true);
      observer.disconnect();
    });
    observer.observe(preview.current);
    return () => observer.disconnect();
  }, [job.status, job.image_url, job.video_url]);
  const active = activeStatuses.includes(job.status);
  const elapsed = job.started_at ? (now - new Date(job.started_at).getTime()) / 1000 : null;
  const mode = jobMode(job);
  const isImage = job.output_type === 'image';
  const materials = jobMaterials(job);
  const imageCount = materials.filter(item => item.upload.kind !== 'video').length;
  const videoCount = materials.filter(item => item.upload.kind === 'video').length;
  return <article className={`work-card ${active ? 'work-active' : ''}`}>
    <button ref={preview} className="work-preview" onClick={onOpen} aria-label={`查看作品：${job.prompt.slice(0, 40)}`}>
      {job.status === 'succeeded' && job.image_url ? previewVisible && <img src={job.image_url} alt={job.prompt} loading="lazy" /> : job.status === 'succeeded' && job.video_url ? <>
        {previewVisible && <video src={`${job.video_url}#t=0.1`} muted playsInline preload="metadata" aria-hidden="true" />}
        <span className="preview-play"><Play size={20} fill="currentColor" strokeWidth={0} /></span>
        <span className="duration-label">{clipDuration(job)}</span>
      </> : <div className={`pending-preview ${job.status === 'failed' ? 'preview-failed' : ''}`}>
        {active ? <span className={`pending-symbol ${job.status !== 'queued' ? 'symbol-working' : ''}`}>{job.status === 'queued' ? <Clock3 size={27} strokeWidth={1.2} /> : <Aperture size={29} strokeWidth={1.3} />}</span>
          : job.status === 'failed' ? <CircleAlert size={28} strokeWidth={1.2} /> : <Film size={28} strokeWidth={1.1} />}
        <strong>{statusLabels[job.status]}</strong>
        <span>{job.status === 'queued' ? '前面的任务完成后开始' : job.status === 'starting' ? '正在提交到生成服务' : job.status === 'running' ? '等待资源、加载模型或生成作品' : job.status === 'recovering' ? '正在取回原任务的作品' : job.status === 'failed' ? '查看详情了解原因' : '可以沿用描述再次创作'}</span>
        {job.status === 'running' && elapsed !== null && <span>已等待 {formatDuration(elapsed)}</span>}
        {active && job.status !== 'recovering' && <div className="stage-dots" aria-hidden="true">{['queued', 'starting', 'running'].map((step, index) => <i key={step} className={index <= activeStatuses.indexOf(job.status) ? 'on' : ''} />)}</div>}
      </div>}
      <span className="preview-mode"><ModeIcon mode={mode} size={11} />{modeInfo(mode).label}</span>
    </button>
    <div className="work-body"><div className="work-status-row"><StatusBadge status={job.status} /><time dateTime={job.created_at}>{formatDate(job.created_at)}</time></div><button className="work-prompt" onClick={onOpen}>{job.prompt}</button><div className="work-meta"><span>{job.width} × {job.height}</span>{!isImage && <span>{clipDuration(job)}</span>}{job.metrics?.output_bytes ? <span>{fileSize(job.metrics.output_bytes)}</span> : null}</div><div className="work-reference-summary"><span className="work-owner" title={job.owner_name}>{job.owner_name}</span><span>{job.model || modelForMode(mode)}</span>{imageCount > 0 && <span>{imageCount} 张图片</span>}{videoCount > 0 && <span>{videoCount} 段参考视频</span>}{job.reference_video_use_audio && <span>含声音参考</span>}</div></div>
    <p className="work-workflow">{job.is_benchmark && <strong>测试对照 · </strong>}{job.gpu} · {job.workflow_label}{job.is_benchmark && job.metrics?.generation_seconds !== undefined && <> · {formatDuration(job.metrics.generation_seconds)}</>}</p>
    {job.status === 'succeeded' && isImage && <div className="work-use-image">
      <button type="button" className="text-button" onClick={() => onUseImage('reference')} disabled={busy}>{busy ? <LoaderCircle className="spin" size={13} /> : <Layers3 size={13} />}作视频参考</button>
      <button type="button" className="text-button" onClick={() => onUseImage('image')} disabled={busy}><ImagePlus size={13} />作首帧</button>
      <button type="button" className="text-button" onClick={() => onUseImage('image-edit')} disabled={busy}><Replace size={13} />编辑图片</button>
    </div>}
    <div className="work-actions"><button className="text-button" onClick={onReuse} title="填入原有参数，不会立即生成"><Copy size={13} /> 沿用参数</button><div>
      {job.download_url && <a className="icon-button" href={job.download_url} title={isImage ? '下载图片' : '下载视频'} aria-label={isImage ? '下载图片' : '下载视频'}><ArrowDownToLine size={16} /></a>}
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

function UnusedUploads({ draftIds }: { draftIds: Set<string> }) {
  type Item = Pick<Upload, 'id' | 'kind' | 'width' | 'height'> & { bytes: number; created_at: string };
  const [items, setItems] = useState<Item[] | null>(null);
  const [removeId, setRemoveId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    request<{ uploads: Item[] }>('/uploads/unused', { signal: controller.signal })
      .then(data => setItems(data.uploads))
      .catch(issue => { if (!controller.signal.aborted) setError(errorMessage(issue)); });
    return () => controller.abort();
  }, []);
  async function remove(id: string) {
    setBusy(true);
    setError('');
    try {
      await request('/uploads/' + id, { method: 'DELETE' });
      setItems(list => list?.filter(item => item.id !== id) ?? null);
      setRemoveId(null);
    } catch (issue) { setError(errorMessage(issue)); }
    finally { setBusy(false); }
  }
  const available = items?.filter(item => !draftIds.has(item.id));
  return <section className="delete-dialog unused-uploads"><h2>清理闲置素材</h2>
    <p>可删除自己上传、且未被作品或当前草稿使用的素材。删除后可释放上传空间。</p>
    {error && <div role="alert" className="form-error">{error}</div>}
    {!items && !error && <p role="status">正在读取素材…</p>}
    {available?.length === 0 && <p>没有可清理的素材。</p>}
    {available?.map(item => <div key={item.id} className="unused-upload">
      <div className="material-preview"><MediaPreview value={{ ...item, url: '/api/uploads/' + item.id }} title={item.kind === 'video' ? '参考视频' : '参考图片'} /></div>
      <div><strong>{item.kind === 'video' ? '参考视频' : '参考图片'} · {fileSize(item.bytes)}</strong><small>{formatDate(item.created_at)}</small>
        {removeId === item.id ? <div className="unused-actions">
          <button className="text-button" disabled={busy} onClick={() => setRemoveId(null)}>保留</button>
          <button className="text-button delete-button" disabled={busy} onClick={() => void remove(item.id)}>确认删除</button>
        </div> : <button className="text-button" disabled={busy} onClick={() => setRemoveId(item.id)}>删除素材</button>}
      </div>
    </div>)}
  </section>;
}

function JobDetail({ job, now, loraOptions, onReuse, onUseImage, onRecover, busy, title }: { job: Job; now: number; loraOptions: ImageLoraOption[]; onReuse: () => void; onUseImage: (target: ImageUse) => void; onRecover: () => void; busy: boolean; title: string }) {
  const isImage = job.output_type === 'image';
  const [viewingImage, setViewingImage] = useState(false);
  useEffect(() => setViewingImage(false), [job.id]);
  return <div className="job-detail">
    <div className="detail-heading"><span className="eyebrow">YOUR CREATION</span><h2>{title}</h2></div>
    {job.status === 'succeeded' && job.image_url ? <button type="button" className="detail-video detail-image-trigger" aria-label="查看图片大图" onClick={() => setViewingImage(true)}>
      <img className="detail-image" src={job.image_url} alt={job.prompt} /><span><ZoomIn size={15} />点击放大</span>
    </button> : job.status === 'succeeded' && job.video_url ? <video className="detail-video" src={job.video_url} controls playsInline preload="metadata" />
      : <div className={`detail-placeholder ${job.status === 'failed' ? 'detail-error' : ''}`}>
        {activeStatuses.includes(job.status) ? <Aperture size={38} className={job.status !== 'queued' ? 'spin-slow' : ''} strokeWidth={1} /> : <Film size={38} strokeWidth={1} />}
        <h3>{statusLabels[job.status]}</h3>
        <p>{job.status === 'failed' ? job.error || '这次任务未能完成，请查看任务记录。' : job.status === 'recovering' ? '正在从原任务的输出卷取回作品，完成后即可查看。' : job.status === 'queued' ? '任务正在队列中等待。' : job.status === 'cancelled' ? '任务已取消，没有继续生成。' : '任务可能正在等待资源、加载模型或生成作品，完成后会自动更新。'}</p>
        {job.started_at && activeStatuses.includes(job.status) && job.status !== 'recovering' && <span>已等待 {formatDuration((now - new Date(job.started_at).getTime()) / 1000)}</span>}
      </div>}
    <div className="detail-content"><div className="detail-topline"><StatusBadge status={job.status} /><time>{formatDate(job.created_at)}</time></div><label>画面描述</label><p className="detail-prompt">{job.prompt}</p>
      <dl className="detail-properties"><div><dt>生成方式</dt><dd>{modeInfo(jobMode(job)).label}</dd></div><div><dt>分辨率</dt><dd>{job.width} × {job.height}</dd></div>{!isImage && <div><dt>时长 / 帧率</dt><dd>{clipDuration(job)} / {job.fps} FPS</dd></div>}<div><dt>随机种子</dt><dd>{job.seed}</dd></div><div><dt>生成模型</dt><dd>{job.model || modelForMode(jobMode(job), job.workflow)}</dd></div>
        <div><dt>显卡</dt><dd>{job.gpu}</dd></div><div><dt>工作流</dt><dd>{job.workflow_label}</dd></div>
        {isImage && job.image_parameters && <>
          {Object.entries(IMAGE_PARAMETER_LABELS).filter(([name]) => name in job.image_parameters!).map(([name, label]) => <div key={name}><dt>{label}</dt><dd>{String(job.image_parameters![name as keyof ImageParameters])}</dd></div>)}
          <div><dt>采样器</dt><dd>{job.image_parameters.sampler_name}</dd></div><div><dt>调度器</dt><dd>{job.image_parameters.scheduler}</dd></div>
          <div className="detail-loras"><dt>LoRA 附加模型</dt><dd>{job.image_parameters.loras?.length ? job.image_parameters.loras.map(selection =>
            <span key={selection.id}>{loraOptions.find(value => value.id === selection.id)?.label ?? selection.id} · 强度 {selection.strength}</span>) : '未启用'}</dd></div>
          {job.image_parameters.negative_prompt !== undefined && <div className="detail-negative-prompt"><dt>负面提示词</dt><dd>{job.image_parameters.negative_prompt || '未设置'}</dd></div>}
        </>}
        {job.reference_video_id && <div><dt>原视频声音</dt><dd>{job.reference_video_use_audio ? '参与参考' : '不参与参考'}</dd></div>}
        {job.metrics?.generation_seconds !== undefined && <div><dt>生成耗时</dt><dd>{formatDuration(job.metrics.generation_seconds)}</dd></div>}
        {job.metrics?.output_bytes !== undefined && <div><dt>文件大小</dt><dd>{fileSize(job.metrics.output_bytes)}</dd></div>}
      </dl>
      <JobMaterials job={job} />
      <div className="detail-actions"><button className="secondary-button" onClick={onReuse}><Copy size={15} /> 沿用参数</button>
        {job.can_recover && <button className="primary-button" disabled={busy} onClick={onRecover}><ArrowDownToLine size={16} />重新取回作品</button>}
        {job.status === 'succeeded' && isImage && <>
          <button className="secondary-button" disabled={busy} onClick={() => onUseImage('reference')}>{busy ? <LoaderCircle className="spin" size={15} /> : <Layers3 size={15} />}作视频参考</button>
          <button className="secondary-button" disabled={busy} onClick={() => onUseImage('image')}><ImagePlus size={15} />作首帧</button>
          <button className="secondary-button" disabled={busy} onClick={() => onUseImage('image-edit')}><Replace size={15} />编辑图片</button>
        </>}
        {job.download_url && <a className="primary-button" href={job.download_url}><ArrowDownToLine size={16} /> 下载{isImage ? '图片' : '视频'}</a>}</div>
    </div>
    {viewingImage && job.image_url && <ImageViewer src={job.image_url} alt={job.prompt} onClose={() => setViewingImage(false)} />}
  </div>;
}
