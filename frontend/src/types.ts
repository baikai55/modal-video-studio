export type JobStatus = 'queued' | 'starting' | 'running' | 'succeeded' | 'failed' | 'cancelled';

export interface Job {
  id: string;
  status: JobStatus;
  prompt: string;
  preset_id: string;
  seed: number;
  input_id: string | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  width: number;
  height: number;
  num_frames: number;
  fps: number;
  error: string | null;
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
}
