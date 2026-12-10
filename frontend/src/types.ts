export type JobStatus = 'queued' | 'starting' | 'running' | 'recovering' | 'succeeded' | 'failed' | 'cancelled';
export type GenerationMode = 'text' | 'image' | 'keyframes' | 'reference' | 'motion' | 'edit' | 'text-image' | 'image-edit';
export interface WorkflowOption { id: string; label: string; modes: GenerationMode[]; }
export interface SessionIdentity { role: 'admin' | 'guest'; name: string; }
export type SessionResponse = { authenticated: false } | ({ authenticated: true } & SessionIdentity);
export interface ShareKey { id: string; name: string; enabled: boolean; created_at: string; }
export const SHARE_KEY_MIN_LENGTH = 4;
export const SHARE_KEY_MAX_LENGTH = 128;

export interface Job {
  id: string;
  owner_name: string;
  status: JobStatus;
  prompt: string;
  preset_id: string;
  gpu: string;
  workflow: string;
  workflow_label: string;
  image_parameters: ImageParameters | null;
  is_benchmark: boolean;
  seed: number;
  input_id: string | null;
  mode?: GenerationMode;
  end_input_id?: string | null;
  reference_image_ids?: string[];
  reference_video_id?: string | null;
  reference_video_use_audio?: boolean;
  reference_video_has_audio?: boolean | null;
  model?: string;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  width: number;
  height: number;
  num_frames: number;
  fps: number;
  error: string | null;
  can_recover: boolean;
  output_type: 'image' | 'video';
  image_url: string | null;
  video_url: string | null;
  download_url: string | null;
  metrics: {
    generation_seconds?: number;
    total_seconds?: number;
    output_bytes?: number;
  } | null;
}

export interface Preset {
  id: string;
  label: string;
  width: number;
  height: number;
  num_frames: number;
  fps: number;
  description: string;
}

export interface ImageSizeOptions {
  alignment: number; min_pixels: number; max_pixels: number; max_side: number; max_ratio: number; default_size: number;
  levels: string[]; ratios: string[];
  sizes: Record<string, Record<string, { width: number; height: number }>>;
}

export interface ImageParameters {
  steps: number; cfg: number; sampler_name: string; scheduler: string;
  shift?: number; denoise?: number; negative_prompt?: string;
  loras?: ImageLoraSelection[];
}

export interface ImageLoraSelection {
  id: string; strength: number;
}

export interface ImageLoraOption {
  id: string; label: string; description: string; trigger: string; default_strength: number;
  modes: GenerationMode[]; min_reference_images: number;
}

export interface ImageParameterOptions {
  defaults: Record<'text-image' | 'image-edit', ImageParameters>;
  samplers: string[]; schedulers: string[];
  limits: Record<string, { min: number; max: number; step: number }>;
  loras: ImageLoraOption[];
  lora_strength_limits: { min: number; max: number; step: number };
}

export interface StudioStatus {
  provider: 'modal' | 'fake';
  configured: boolean;
  model: string;
  gpu: string;
  max_concurrent: number;
  active_jobs: number;
  queued_jobs: number;
  output_bytes: number;
  message: string;
}

export interface Upload {
  id: string;
  url: string;
  width: number;
  height: number;
  kind?: 'image' | 'video';
  duration?: number | null;
  fps?: number | null;
  num_frames?: number | null;
  has_audio?: boolean | null;
}

export interface MaterialSelection {
  input: Upload | null;
  end: Upload | null;
  images: Upload[];
  video: Upload | null;
  useVideoAudio: boolean;
}
