export interface UsageRecord {
  job_id: string;
  status: string;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  model: string;
  gpu: string;
  preset_id: string;
  deleted: boolean;
  measurement_status: 'complete' | 'partial' | 'unknown' | 'not_started';
  is_cold_start: boolean | null;
  startup_seconds: number | null;
  generation_seconds: number | null;
  other_seconds: number | null;
  total_seconds: number | null;
  estimated_startup_usd: number | null;
  estimated_generation_usd: number | null;
  estimated_other_usd: number | null;
  estimated_compute_usd: number | null;
  idle_reserve_seconds: number;
  idle_reserve_usd: number;
  estimated_total_usd: number | null;
}

export interface UsageResponse {
  currency: 'USD';
  period: { month: string; timezone: string; starts_at: string; ends_at: string };
  summary: {
    budget_usd: number;
    estimated_compute_usd: number;
    idle_reserve_usd: number;
    estimated_total_usd: number;
    estimated_remaining_usd: number;
    jobs_total: number;
    jobs_with_measurements: number;
    jobs_unknown_cost: number;
    jobs_not_started: number;
    startup_seconds: number;
    generation_seconds: number;
    other_seconds: number;
    measured_seconds: number;
  };
  rates: {
    gpu: string;
    gpu_usd_per_second: number;
    cpu_usd_per_core_second: number;
    memory_usd_per_gib_second: number;
    cpu_cores: number;
    memory_gib: number;
    combined_usd_per_second: number;
    idle_reserve_seconds: number;
    verified_at: string;
    source_url: string;
  };
  billing_url: string;
  records: UsageRecord[];
  pagination: { limit: number; offset: number; total: number };
  notes: string[];
}

export interface BillingResponse {
  available: boolean;
  stale: boolean;
  refreshing: boolean;
  source: 'modal_billing_api';
  period_month: string;
  updated_at: string | null;
  retry_after_seconds: number;
  metered_cost_usd: number | null;
  billed_cost_usd: number | null;
  credits_applied_usd: number | null;
  included_credit_reference_usd: number | null;
  included_credit_reference_remaining_usd: number | null;
  adjustments: Record<string, number>;
  breakdown: Record<string, number>;
  message: string;
  billing_url: string;
}
