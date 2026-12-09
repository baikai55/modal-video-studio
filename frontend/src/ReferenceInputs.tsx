import { CircleAlert, Film, ImagePlus, LoaderCircle, Plus, RefreshCw, Volume2, X } from 'lucide-react';
import { useEffect, useId, useRef, useState, type DragEvent } from 'react';
import { errorMessage, uploadMedia } from './api';
import { isReferenceMode, jobMaterials, referenceImageLimit } from './generation-modes';
import type { GenerationMode, Job, MaterialSelection, Upload } from './types';
import './references.css';

type Target = 'input' | 'end' | 'video' | 'images' | number;
type Pending = { target: Target; url: string; name: string; progress: number | null; kind: 'image' | 'video' };

export default function ReferenceInputs({ mode, workflow, value, onChange, onBusyChange, onInsertTag, disabled }: {
  mode: GenerationMode; workflow: string; value: MaterialSelection;
  onChange: (value: MaterialSelection) => void; onBusyChange: (busy: boolean) => void;
  onInsertTag: (tag: string) => void; disabled: boolean;
}) {
  const [pending, setPending] = useState<Pending | null>(null);
  const [error, setError] = useState('');
  const activeUpload = useRef<AbortController | null>(null);
  const previewUrl = useRef<string | null>(null);
  const mounted = useRef(true);
  const referenceLimit = referenceImageLimit(mode, workflow);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      activeUpload.current?.abort();
      if (previewUrl.current) URL.revokeObjectURL(previewUrl.current);
      previewUrl.current = null;
    };
  }, []);
  useEffect(() => setError(''), [mode, workflow]);

  async function acceptFiles(files: File[], target: Target) {
    if (!files.length || disabled || activeUpload.current) return;
    setError('');
    const video = target === 'video';
    if (target !== 'images' && files.length > 1) { setError('这个位置一次只能选择一个素材。'); return; }
    if (target === 'images' && files.length + value.images.length > referenceLimit) { setError(`最多 ${referenceLimit} 张参考图，目前还能添加 ${referenceLimit - value.images.length} 张。`); return; }
    for (const file of files) {
      const validType = video
        ? ['video/mp4', 'video/quicktime', 'video/webm'].includes(file.type) || /\.(mp4|mov|webm)$/i.test(file.name)
        : ['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || /\.(jpe?g|png|webp)$/i.test(file.name);
      if (!validType) { setError(video ? '请选择 MP4、MOV 或 WebM 视频。' : '请选择 JPG、PNG 或 WebP 图片。'); return; }
      if (file.size > (video ? 50 : 10) * 1024 * 1024) { setError(`${video ? '视频' : '每张图片'}不能超过 ${video ? 50 : 10} MiB。`); return; }
    }

    const controller = new AbortController();
    activeUpload.current = controller;
    onBusyChange(true);
    let updated = { ...value, images: [...value.images] };
    try {
      for (const file of files) {
        if (controller.signal.aborted) break;
        const url = URL.createObjectURL(file);
        previewUrl.current = url;
        setPending({ target, url, name: file.name, progress: null, kind: video ? 'video' : 'image' });
        const result = await uploadMedia<Upload>(video ? '/uploads/video' : '/uploads', file, progress => {
          if (mounted.current) setPending(current => current ? { ...current, progress } : null);
        }, controller.signal);
        if (!mounted.current || controller.signal.aborted) break;
        const uploaded = { ...result, kind: video ? 'video' as const : 'image' as const };
        if (target === 'images') updated = { ...updated, images: [...updated.images, uploaded] };
        else if (typeof target === 'number') updated = { ...updated, images: updated.images.map((item, index) => index === target ? uploaded : item) };
        else if (target === 'video') updated = { ...updated, video: uploaded, useVideoAudio: false };
        else updated = { ...updated, [target]: uploaded };
        onChange(updated);
        URL.revokeObjectURL(url);
        previewUrl.current = null;
      }
    } catch (issue) {
      if (mounted.current && !(issue instanceof DOMException && issue.name === 'AbortError')) setError(errorMessage(issue));
    } finally {
      if (previewUrl.current) URL.revokeObjectURL(previewUrl.current);
      previewUrl.current = null;
      activeUpload.current = null;
      if (mounted.current) { setPending(null); onBusyChange(false); }
    }
  }

  if (mode === 'text' || mode === 'text-image') return null;
  const busy = disabled || pending !== null;
  const card = (target: Target, title: string, upload: Upload | null, tag?: string, multiple = false) => <MaterialCard
    key={typeof target === 'number' ? upload?.id || target : target}
    title={title} value={upload} kind={target === 'video' ? 'video' : 'image'} tag={tag}
    multiple={multiple} pending={pending?.target === target ? pending : null} disabled={busy}
    onChoose={files => void acceptFiles(files, target)} onInsertTag={onInsertTag}
    onDimensions={(width, height) => {
      if (!upload || upload.width > 0 && upload.height > 0) return;
      const measured = { ...upload, width, height };
      if (typeof target === 'number') onChange({ ...value, images: value.images.map((item, index) => index === target ? measured : item) });
      else if (target === 'input' || target === 'end') onChange({ ...value, [target]: measured });
    }}
    onCancel={() => activeUpload.current?.abort()}
    onRemove={() => {
      setError('');
      if (typeof target === 'number') onChange({ ...value, images: value.images.filter((_, index) => index !== target) });
      else if (target === 'video') onChange({ ...value, video: null, useVideoAudio: false });
      else if (target !== 'images') onChange({ ...value, [target]: null });
    }}
  />;

  return <div className="reference-inputs">
    {(mode === 'image' || mode === 'keyframes') && <div className="material-grid">
      {card('input', '起始画面', value.input)}
      {mode === 'keyframes' && card('end', '结束画面', value.end)}
    </div>}
    {(isReferenceMode(mode) || mode === 'image-edit') && <>
      <div className="material-section-label"><span>参考图片</span><span>{value.images.length} / {referenceLimit} 张</span></div>
      <div className="material-grid">
        {value.images.map((upload, index) => card(index, `参考图 ${index + 1}${index === 0 && mode === 'image-edit' ? ' · 待编辑画面' : index === 0 && mode !== 'reference' ? ' · 人物外貌' : ''}`, upload, `<Picture ${index + 1}>`))}
        {value.images.length < referenceLimit && card('images', '添加参考图片', null, undefined, true)}
      </div>
      <p className="material-hint">点击图片标签可插入描述。移除图片后编号会前移，请检查描述中的指代。</p>
      {isReferenceMode(mode) && <>
      {card('video', `参考视频 1${mode === 'reference' ? ' · 可选' : ' · 动作与场景'}`, value.video, '<Video 1>')}
      {value.video && <div className="video-audio-option">
        <label><input type="checkbox" checked={value.video.has_audio === true && value.useVideoAudio} disabled={busy || value.video.has_audio !== true}
          onChange={event => onChange({ ...value, useVideoAudio: value.video?.has_audio === true && event.target.checked })} /><span>同时参考原视频声音</span></label>
        {value.video.has_audio === true ? <>
          <p>用于参考音色、语音或环境声，成片声音重新生成，不保证原声逐字保留。</p>
          <p>预览默认静音，可在播放器中开启声音。开关默认关闭，关闭时仅参考画面。</p>
          {value.useVideoAudio && <button type="button" className="reference-tag" disabled={busy} onClick={() => onInsertTag('<Audio 1>')} title="把 <Audio 1> 插入描述"><Volume2 size={12} />{'<Audio 1>'}<Plus size={11} /></button>}
        </> : <p>{value.video.has_audio === false ? '这段视频没有音轨，只能参考画面。' : '这段视频的音轨信息未记录，重新上传后可确认是否支持声音参考。'}</p>}
      </div>}
      <p className="material-hint">MP4 / MOV / WebM，2–5.2 秒，不超过 50 MiB。上传后统一为 24fps、最长边 960 像素；带音轨的视频可选择同时参考声音。成片时长使用下方填写的秒数。</p>
      </>}
    </>}
    <p className="material-hint">图片支持 JPG / PNG / WebP，每张不超过 10 MiB。</p>
    {error && <div className="form-error" role="alert"><CircleAlert size={15} /><span>{error}</span></div>}
  </div>;
}

function MaterialCard({ title, value, kind, tag, multiple, pending, disabled, onChoose, onRemove, onCancel, onInsertTag, onDimensions }: {
  title: string; value: Upload | null; kind: 'image' | 'video'; tag?: string; multiple?: boolean;
  pending: Pending | null; disabled: boolean; onChoose: (files: File[]) => void;
  onRemove: () => void; onCancel: () => void; onInsertTag: (tag: string) => void;
  onDimensions: (width: number, height: number) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const id = useId();
  const [dragging, setDragging] = useState(false);
  const preview = pending ? { id: pending.url, url: pending.url, width: 0, height: 0, kind } : value;
  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault(); setDragging(false);
    if (!disabled) onChoose(Array.from(event.dataTransfer.files));
  };
  return <div className={`material-card ${dragging ? 'dragging' : ''} ${pending ? 'is-uploading' : ''}`}
    onDragOver={event => { event.preventDefault(); if (!disabled) setDragging(true); }}
    onDragLeave={event => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false); }} onDrop={onDrop}>
    <div className="material-title"><label htmlFor={id}>{title}</label>{value && !pending && <button type="button" className="icon-button" onClick={onRemove} disabled={disabled} aria-label={`移除${title}`}><X size={14} /></button>}</div>
    <input ref={input} id={id} type="file" className="sr-only" multiple={multiple}
      accept={kind === 'video' ? '.mp4,.mov,.webm,video/mp4,video/quicktime,video/webm' : '.jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp'}
      disabled={disabled} onChange={event => { onChoose(Array.from(event.target.files || [])); event.target.value = ''; }} />
    {preview ? <div className="material-preview"><MediaPreview value={preview} title={title} onDimensions={pending ? undefined : onDimensions} />{pending && <div className="material-upload-status" role="status"><LoaderCircle size={20} className="spin" /><span>{pending.progress === 100 ? '上传完成，正在校验处理…' : pending.progress === null ? '正在上传…' : `正在上传 ${pending.progress}%`}</span><span className="upload-filename">{pending.name}</span><button type="button" className="text-button" onClick={onCancel}>取消上传</button></div>}</div>
      : <button type="button" className="material-add" onClick={() => input.current?.click()} disabled={disabled}>{kind === 'video' ? <Film size={25} strokeWidth={1.4} /> : multiple ? <Plus size={24} /> : <ImagePlus size={25} strokeWidth={1.4} />}<span>{kind === 'video' ? '选择或拖入参考视频' : multiple ? '选择或拖入图片' : '选择或拖入画面'}</span></button>}
    {value && !pending && <div className="material-footer"><span>{value.width > 0 ? `${value.width} × ${value.height}` : kind === 'video' ? '已保存的视频' : '已保存的图片'}{typeof value.duration === 'number' ? ` · ${value.duration.toFixed(1)} 秒` : ''}</span><button type="button" className="text-button" onClick={() => input.current?.click()} disabled={disabled}><RefreshCw size={11} />更换</button></div>}
    {tag && value && <button type="button" className="reference-tag" disabled={disabled} onClick={() => onInsertTag(tag)} title={`把 ${tag} 插入描述`}>{tag}<Plus size={11} /></button>}
  </div>;
}

export function MediaPreview({ value, title, onDimensions }: { value: Upload; title: string; onDimensions?: (width: number, height: number) => void }) {
  const [failed, setFailed] = useState(false);
  const picture = useRef<HTMLImageElement>(null);
  useEffect(() => setFailed(false), [value.url]);
  useEffect(() => {
    const img = picture.current;
    if (onDimensions && (value.width <= 0 || value.height <= 0) && img?.complete && img.naturalWidth > 0) {
      onDimensions(img.naturalWidth, img.naturalHeight);
    }
  }, [value.url, value.width, value.height, onDimensions]);
  if (failed) return <div className="material-preview-error"><CircleAlert size={18} /><span>素材预览暂不可用</span><small>可重新上传后再生成</small></div>;
  return value.kind === 'video'
    ? <video src={value.url} controls muted playsInline preload="metadata" aria-label={title} onError={() => setFailed(true)} />
    : <img ref={picture} src={value.url} alt={title} onError={() => setFailed(true)} onLoad={event => onDimensions?.(event.currentTarget.naturalWidth, event.currentTarget.naturalHeight)} />;
}

export function JobMaterials({ job }: { job: Job }) {
  const materials = jobMaterials(job);
  if (!materials.length) return null;
  return <section className="job-materials" aria-label="本次生成的参考素材"><h3>参考素材</h3><div className="job-material-grid">{materials.map(({ upload, label, tag }) => <figure key={`${label}-${upload.id}`}><div className="material-preview"><MediaPreview value={upload} title={label} /></div><figcaption>{label}{tag && <span>{tag}</span>}{upload.kind === 'video' && job.reference_video_use_audio && <span>{'<Audio 1>'}</span>}</figcaption></figure>)}</div>{job.reference_video_id && <p className="material-hint">{job.reference_video_use_audio ? '本次同时参考了原视频声音；成片声音由模型重新生成，不保证原声逐字保留。' : '本次仅参考视频画面，未启用原视频声音参考。'}{job.reference_video_has_audio === false ? '参考视频本身没有音轨。' : '预览默认静音，若有音轨，可在播放器中开启声音。'}</p>}</section>;
}
