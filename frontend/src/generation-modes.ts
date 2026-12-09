import type { GenerationMode, ImageSizeOptions, Job, MaterialSelection, Upload } from './types';

export const MIN_DURATION_SECONDS = 5;
export const MAX_DURATION_SECONDS = 15;
export const DEFAULT_DURATION_SECONDS = 5;
export const VIDEO_FPS = 24;
const FRAME_INTERVAL = 17;
const FRAME_OFFSET = 5;

export function framesForDuration(seconds: number): number {
  return Math.ceil((seconds * VIDEO_FPS - FRAME_OFFSET) / FRAME_INTERVAL) * FRAME_INTERVAL + FRAME_OFFSET;
}

export const modes: { id: GenerationMode; label: string; description: string; example: string }[] = [
  { id: 'text-image', label: '文生图', description: '选择 Z-Image 或 H3-Image 生成图片。作品可继续编辑，也可作为视频参考图或首帧。', example: '一位二十五岁的中国女性，穿米白色针织衫，黑色长发自然披肩，站在午后窗边，神情放松。柔和的侧光照亮面部，肤质真实，背景简洁，半身人像摄影，暖色调。' },
  { id: 'image-edit', label: '图片参考 / 编辑', description: '选择 Z-Image 单图重绘，或 H3-Image 多图参考与编辑。', example: '保留原图中人物的面部、发型、姿势和米白色针织衫，将背景换成夏日花园。目标画面是自然光下的半身人像，人物清晰，背景柔和虚化，光线方向和人物相符。' },
  { id: 'text', label: '文生视频', description: '从文字开始，描述画面、动作、镜头和声音。', example: '雨后的江南街巷，灯笼始终亮着暖光。镜头平稳向石桥推进，两侧门柱逐渐移出画面，湿润石板映出灯光。伴随轻柔雨声与远处的流水声。' },
  { id: 'image', label: '首帧图生', description: '把图片作为视频第一帧，延续画面的动作。希望开场重新构图时，请选“图片参考”。', example: '从这张画面开始，镜头缓缓向前推进，近处物体向画面两侧移动，远处景物逐渐变大。保持照明稳定，主体自然运动，伴随轻柔环境声。' },
  { id: 'keyframes', label: '首尾帧', description: '分别给出起始和结束画面，描述中间的自然过渡。', example: '从起始画面自然过渡到结束画面。主体连贯地向前移动，镜头平稳跟随，动作速度均匀，照明保持稳定，配合场景中的自然环境声。' },
  { id: 'reference', label: '图片参考', description: '用 1–4 张图参考人物、场景或物品，开场画面由模型生成，参考图不固定为第一帧。可再加入参考视频。', example: '参考 <Picture 1> 中人物的外貌和服装。开场时人物已在街道上行走，随后转头看向镜头，露出自然微笑。镜头平稳跟随，伴随脚步声和轻柔环境声。' },
  { id: 'motion', label: '动作迁移', description: '图 1 提供人物外貌，视频 1 提供动作；其它图片可补充细节。', example: '让 <Picture 1> 中的人物复现 <Video 1> 中人物的动作与节奏，保持图 1 的外貌和服装特征，身体动作连贯自然。使用平稳镜头，生成与动作相符的环境声。' },
  { id: 'edit', label: '视频人物替换', description: '图 1 提供替换人物，视频 1 提供动作和场景。尽量保留场景，但不能保证逐帧不变。', example: '将 <Video 1> 中的主要人物替换为 <Picture 1> 中的人物，保留图 1 的外貌与服装，跟随视频 1 的动作和镜头，尽量保持原有背景、照明与构图。声音按照场景重新生成。' },
];

export function isReferenceMode(mode: GenerationMode) {
  return mode === 'reference' || mode === 'motion' || mode === 'edit';
}

export function isImageMode(mode: GenerationMode) {
  return mode === 'text-image' || mode === 'image-edit';
}

export function referenceImageLimit(mode: GenerationMode, workflow = 'h3-image') {
  return mode === 'image-edit' ? workflow === 'z-image' ? 1 : 16 : 4;
}

export function modeInfo(mode: GenerationMode) {
  return modes.find(item => item.id === mode) || modes[0];
}

export function modelForMode(mode: GenerationMode, workflow = 'z-image') {
  if (isImageMode(mode)) return workflow === 'h3-image' ? 'MiniMax H3-Image' : 'Z-Image';
  return `MiniMax H3 · ${isReferenceMode(mode) ? 'Ref2VA' : 'FL2VA'}`;
}

export function jobMode(job: Job): GenerationMode {
  return modes.some(item => item.id === job.mode) ? job.mode! : job.input_id ? 'image' : 'text';
}

export const emptyMaterials = (): MaterialSelection => ({ input: null, end: null, images: [], video: null, useVideoAudio: false });

export function savedUpload(id: string, kind: 'image' | 'video' = 'image'): Upload {
  return { id, url: `/api/uploads/${encodeURIComponent(id)}`, width: 0, height: 0, kind };
}

export function materialsFromJob(job: Job): MaterialSelection {
  return {
    input: job.input_id ? savedUpload(job.input_id) : null,
    end: job.end_input_id ? savedUpload(job.end_input_id) : null,
    images: (job.reference_image_ids || []).map(id => savedUpload(id)),
    video: job.reference_video_id ? {
      ...savedUpload(job.reference_video_id, 'video'),
      has_audio: typeof job.reference_video_has_audio === 'boolean' ? job.reference_video_has_audio : job.reference_video_use_audio === true ? true : undefined,
    } : null,
    useVideoAudio: !!job.reference_video_id && job.reference_video_use_audio === true,
  };
}

export function materialError(mode: GenerationMode, materials: MaterialSelection, workflow = 'h3-image'): string {
  if ((mode === 'image' || mode === 'keyframes') && !materials.input) return '请先上传起始画面。';
  if (mode === 'keyframes' && !materials.end) return '请再上传结束画面。';
  if ((isReferenceMode(mode) || mode === 'image-edit') && !materials.images.length) return '请至少上传一张参考图片。';
  if ((isReferenceMode(mode) || mode === 'image-edit') && materials.images.length > referenceImageLimit(mode, workflow)) return `参考图片最多 ${referenceImageLimit(mode, workflow)} 张。`;
  if ((mode === 'motion' || mode === 'edit') && !materials.video) return '请上传一段参考视频，提供动作和场景。';
  return '';
}

export function autoImageSize(workflow: string, options: ImageSizeOptions, source?: Upload) {
  if (!source) return { width: options.default_size, height: options.default_size };
  if (!source.width || !source.height) return { width: 0, height: 0 };
  const shortEdge = Math.min(source.width, source.height);
  const scale = workflow === 'h3-image' ? Math.min(Math.max(shortEdge, 1024), 2048) / shortEdge
    : Math.min(1, Math.sqrt(options.max_pixels / (source.width * source.height)));
  const align = (side: number) => (workflow === 'h3-image' ? Math.floor(side * scale / options.alignment + 0.5)
    : Math.floor(side * scale / options.alignment)) * options.alignment;
  return { width: align(source.width), height: align(source.height) };
}

export function imageSizeError(options: ImageSizeOptions, width: number, height: number): string {
  if (![width, height].every(side => Number.isInteger(side) && side >= options.alignment && side <= options.max_side && side % options.alignment === 0)) {
    return `宽高需为 ${options.alignment} 的倍数，且不超过 ${options.max_side} 像素。`;
  }
  if (Math.max(width, height) > options.max_ratio * Math.min(width, height)) return '图片宽高比不能超过 3:1。';
  if (width * height < options.min_pixels || width * height > options.max_pixels) return `图片总像素需在 ${options.min_pixels.toLocaleString()}–${options.max_pixels.toLocaleString()} 之间。`;
  return '';
}

export function materialPayload(mode: GenerationMode, materials: MaterialSelection) {
  return {
    input_id: mode === 'image' || mode === 'keyframes' ? materials.input?.id || null : null,
    end_input_id: mode === 'keyframes' ? materials.end?.id || null : null,
    reference_image_ids: isReferenceMode(mode) || mode === 'image-edit' ? materials.images.map(image => image.id) : [],
    reference_video_id: isReferenceMode(mode) ? materials.video?.id || null : null,
    reference_video_use_audio: isReferenceMode(mode) && !!materials.video && materials.video.has_audio === true && materials.useVideoAudio === true,
  };
}

export function jobMaterials(job: Job) {
  const mode = jobMode(job);
  const materials = materialsFromJob(job);
  const result: { upload: Upload; label: string; tag?: string }[] = [];
  if ((mode === 'image' || mode === 'keyframes') && materials.input) result.push({ upload: materials.input, label: '起始画面' });
  if (mode === 'keyframes' && materials.end) result.push({ upload: materials.end, label: '结束画面' });
  if (isReferenceMode(mode) || mode === 'image-edit') {
    materials.images.forEach((upload, index) => result.push({ upload, label: `参考图 ${index + 1}`, tag: `<Picture ${index + 1}>` }));
    if (materials.video) result.push({ upload: materials.video, label: '参考视频 1', tag: '<Video 1>' });
  }
  return result;
}
