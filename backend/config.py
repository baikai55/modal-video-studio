from __future__ import annotations

import os
import math
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


DEFAULT_STORAGE_BYTES = 3 * 1024**3


def env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    if raw.lower() not in {"1", "true", "yes", "0", "false", "no"}:
        raise ValueError(f"{name} 必须为 true 或 false")
    return raw.lower() in {"1", "true", "yes"}


@dataclass(frozen=True)
class Settings:
    data_dir: Path = Path("data")
    static_dir: Path = Path("frontend/dist")
    provider: str = "modal"
    model: str = "MiniMax H3"
    gpu: str = "L40S"
    admin_password: str = ""
    admin_password_hash: str = ""
    public_url: str = ""
    cookie_secure: bool = True
    session_seconds: int = 7 * 24 * 3600
    max_queue: int = 5
    max_upload_bytes: int = 10 * 1024 * 1024
    max_upload_pixels: int = 24_000_000
    max_video_upload_bytes: int = 50 * 1024 * 1024
    max_normalized_video_bytes: int = 20 * 1024 * 1024
    max_upload_storage_bytes: int = DEFAULT_STORAGE_BYTES
    max_output_bytes: int = 500 * 1024 * 1024
    max_storage_bytes: int = DEFAULT_STORAGE_BYTES
    min_free_disk_bytes: int = 512 * 1024 * 1024
    poll_seconds: float = 3.0
    job_timeout_seconds: int = 3600
    modal_app_name: str = "modal-video-studio"
    modal_class_name: str = "VideoWorker"
    modal_output_volume: str = "modal-video-studio-outputs"
    worker_enabled: bool = True
    monthly_budget_usd: float = 30.0
    included_credit_usd: float = 30.0
    modal_billing_url: str = "https://modal.com/settings"
    gpu_usd_per_second: float = 1.95 / 3600
    h100_usd_per_second: float = 0.001192
    l40s_usd_per_second: float = 0.000553
    sage_image_id: str = ""
    cpu_usd_per_core_second: float = 0.0473 / 3600
    memory_usd_per_gib_second: float = 0.008 / 3600
    cpu_cores: float = 4.0
    memory_gib: float = 64.0
    idle_reserve_seconds: float = 5.0

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            data_dir=Path(os.getenv("MVS_DATA_DIR", "data")),
            static_dir=Path(os.getenv("MVS_STATIC_DIR", "frontend/dist")),
            provider=os.getenv("MVS_PROVIDER", "modal"),
            model=os.getenv("MVS_MODEL", "MiniMax H3"),
            gpu=os.getenv("MVS_GPU", "L40S"),
            admin_password=os.getenv("ADMIN_PASSWORD", ""),
            admin_password_hash=os.getenv("ADMIN_PASSWORD_HASH", ""),
            public_url=os.getenv("MVS_PUBLIC_URL", "").rstrip("/"),
            cookie_secure=env_bool("MVS_COOKIE_SECURE", True),
            max_queue=max(1, min(20, int(os.getenv("MVS_MAX_QUEUE", "5")))),
            max_upload_storage_bytes=int(os.getenv("MVS_MAX_UPLOAD_STORAGE_BYTES", str(DEFAULT_STORAGE_BYTES))),
            max_storage_bytes=int(os.getenv("MVS_MAX_STORAGE_BYTES", str(DEFAULT_STORAGE_BYTES))),
            min_free_disk_bytes=int(os.getenv("MVS_MIN_FREE_DISK_BYTES", str(512 * 1024**2))),
            poll_seconds=max(0.2, float(os.getenv("MVS_POLL_SECONDS", "3"))),
            job_timeout_seconds=max(60, int(os.getenv("MVS_JOB_TIMEOUT_SECONDS", "3600"))),
            modal_app_name=os.getenv("MODAL_APP_NAME", "modal-video-studio"),
            modal_class_name=os.getenv("MODAL_CLASS_NAME", "VideoWorker"),
            modal_output_volume=os.getenv("MODAL_OUTPUT_VOLUME", "modal-video-studio-outputs"),
            worker_enabled=env_bool("MVS_WORKER_ENABLED", True),
            monthly_budget_usd=float(os.getenv("MVS_MONTHLY_BUDGET_USD", "30")),
            included_credit_usd=float(os.getenv("MVS_INCLUDED_CREDIT_USD", "30")),
            modal_billing_url=os.getenv("MVS_MODAL_BILLING_URL", "https://modal.com/settings"),
            gpu_usd_per_second=float(os.getenv("MVS_GPU_USD_PER_SECOND", str(1.95 / 3600))),
            h100_usd_per_second=float(os.getenv("MVS_H100_USD_PER_SECOND", "0.001192")),
            l40s_usd_per_second=float(os.getenv("MVS_L40S_USD_PER_SECOND", "0.000553")),
            sage_image_id=os.getenv("MODAL_SAGE_IMAGE_ID", ""),
            cpu_usd_per_core_second=float(os.getenv("MVS_CPU_USD_PER_CORE_SECOND", str(0.0473 / 3600))),
            memory_usd_per_gib_second=float(os.getenv("MVS_MEMORY_USD_PER_GIB_SECOND", str(0.008 / 3600))),
            cpu_cores=float(os.getenv("MVS_CPU_CORES", "4")),
            memory_gib=float(os.getenv("MVS_MEMORY_GIB", "64")),
            idle_reserve_seconds=float(os.getenv("MVS_IDLE_RESERVE_SECONDS", "5")),
        )

    def validate(self) -> None:
        if self.provider not in {"modal", "fake"}:
            raise ValueError("MVS_PROVIDER 只支持 modal 或显式测试用 fake")
        if self.admin_password and len(self.admin_password) < 12:
            raise ValueError("ADMIN_PASSWORD 至少需要 12 个字符")
        if self.public_url:
            url = urlsplit(self.public_url)
            if url.scheme not in {"http", "https"} or not url.netloc or url.path not in {"", "/"}:
                raise ValueError("MVS_PUBLIC_URL 必须是无路径的 http(s) 网站地址")
        billing_url = urlsplit(self.modal_billing_url)
        if (billing_url.scheme != "https" or billing_url.netloc != "modal.com"
                or any(char.isspace() for char in self.modal_billing_url)):
            raise ValueError("MVS_MODAL_BILLING_URL 必须是 https://modal.com 的官方页面")
        if self.max_upload_storage_bytes <= 0:
            raise ValueError("上传素材总存储上限必须大于零")
        if self.max_storage_bytes < self.max_output_bytes or self.min_free_disk_bytes < 0:
            raise ValueError("视频存储上限必须至少容纳一个最大视频文件")
        price_values = (self.monthly_budget_usd, self.included_credit_usd, self.gpu_usd_per_second,
                        self.h100_usd_per_second, self.l40s_usd_per_second,
                        self.cpu_usd_per_core_second, self.memory_usd_per_gib_second,
                        self.cpu_cores, self.memory_gib, self.idle_reserve_seconds)
        if any(not math.isfinite(value) or value < 0 for value in price_values):
            raise ValueError("预算、价格和资源配置必须是有限非负数")
        if self.cpu_cores <= 0 or self.memory_gib <= 0 or self.idle_reserve_seconds > 3600:
            raise ValueError("CPU/内存配置必须大于零，空闲预留最多3600秒")

    @property
    def selectable_gpus(self) -> list[str]:
        return list(dict.fromkeys((self.gpu, "L40S", "H100")))

    def pricing_snapshot(self, gpu: str | None = None) -> dict:
        gpu = gpu or self.gpu
        rates = {"L40S": self.l40s_usd_per_second, "H100": self.h100_usd_per_second,
                 self.gpu: self.gpu_usd_per_second}
        return {
            "gpu": gpu,
            "gpu_usd_per_second": rates[gpu],
            "cpu_usd_per_core_second": self.cpu_usd_per_core_second,
            "memory_usd_per_gib_second": self.memory_usd_per_gib_second,
            "cpu_cores": self.cpu_cores,
            "memory_gib": self.memory_gib,
            "idle_reserve_seconds": self.idle_reserve_seconds,
            "verified_at": "2026-12-02" if gpu == "H100" or (gpu == "L40S" and rates[gpu] == 0.000553) else "2026-11-08",
            "source_url": "https://modal.com/pricing",
        }


PRESETS = [
    {
        "id": "preview",
        "label": "横屏 · 轻量预览",
        "width": 768,
        "height": 512,
        "num_frames": 124,
        "fps": 24,
        "description": "适合先试画面和提示词。",
    },
    {
        "id": "standard",
        "label": "横屏 · 标准短片",
        "width": 960,
        "height": 544,
        "num_frames": 124,
        "fps": 24,
        "description": "更多画面细节，显存和等待时间更高。",
    },
    {
        "id": "hd",
        "label": "横屏 · 高清短片",
        "width": 1344,
        "height": 768,
        "num_frames": 124,
        "fps": 24,
        "description": "更高分辨率，等待时间可能更长。",
    },
    {
        "id": "fullhd",
        "label": "横屏 · 1080p",
        "width": 1920,
        "height": 1080,
        "num_frames": 124,
        "fps": 24,
        "description": "1920×1080 全高清，显存和等待时间更高。",
    },
    {
        "id": "portrait-preview",
        "label": "竖屏 · 轻量预览",
        "width": 512,
        "height": 768,
        "num_frames": 124,
        "fps": 24,
        "description": "竖屏试片，适合先看人物和构图。",
    },
    {
        "id": "portrait-standard",
        "label": "竖屏 · 标准短片",
        "width": 544,
        "height": 960,
        "num_frames": 124,
        "fps": 24,
        "description": "适合手机竖屏观看，保留更多画面细节。",
    },
    {
        "id": "portrait-hd",
        "label": "竖屏 · 高清短片",
        "width": 768,
        "height": 1344,
        "num_frames": 124,
        "fps": 24,
        "description": "竖屏高清画面，等待时间可能更长。",
    },
    {
        "id": "portrait-fullhd",
        "label": "竖屏 · 1080p",
        "width": 1080,
        "height": 1920,
        "num_frames": 124,
        "fps": 24,
        "description": "1080×1920 竖屏全高清，显存和等待时间更高。",
    },
    {
        "id": "square",
        "label": "方形 · 标准短片",
        "width": 768,
        "height": 768,
        "num_frames": 124,
        "fps": 24,
        "description": "1:1 方形构图，适合突出主体。",
    },
]
