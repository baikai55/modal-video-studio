from __future__ import annotations

import os
import asyncio
from pathlib import Path, PurePosixPath
from typing import Protocol

from .config import Settings

BILLING_QUERY_TIMEOUT_SECONDS = 20


class ProviderError(Exception):
    """A user-safe provider error. Never include credentials or raw remote tracebacks."""


class Provider(Protocol):
    def configured(self) -> bool: ...
    def submit(self, payload: dict) -> str: ...
    def poll(self, call_id: str) -> dict | None: ...
    def download(self, output_path: str, target: Path, max_bytes: int) -> int: ...
    def billing_summary(self) -> dict: ...


def validate_output_path(value: object) -> str:
    if not isinstance(value, str) or not value or "\\" in value or "\x00" in value:
        raise ProviderError("生成服务返回了无效的视频文件路径")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or path.suffix.lower() != ".mp4":
        raise ProviderError("生成服务返回了无效的视频文件路径")
    return value


class ModalProvider:
    def __init__(self, settings: Settings):
        self.settings = settings

    def configured(self) -> bool:
        return bool(os.getenv("MODAL_TOKEN_ID") and os.getenv("MODAL_TOKEN_SECRET"))

    def submit(self, payload: dict) -> str:
        import modal

        worker = modal.Cls.from_name(self.settings.modal_app_name, self.settings.modal_class_name)()
        call = worker.generate.spawn(payload)
        return call.object_id

    def poll(self, call_id: str) -> dict | None:
        import modal

        try:
            return modal.FunctionCall.from_id(call_id).get(timeout=0)
        except TimeoutError:
            return None

    def download(self, output_path: str, target: Path, max_bytes: int) -> int:
        import modal

        safe_path = validate_output_path(output_path)
        volume = modal.Volume.from_name(self.settings.modal_output_volume)
        total = 0
        with target.open("xb") as handle:
            for chunk in volume.read_file(safe_path):
                total += len(chunk)
                if total > max_bytes:
                    raise ProviderError("生成的视频超过单文件大小限制，未保存到服务器")
                handle.write(chunk)
        return total

    def billing_summary(self) -> dict:
        import modal

        async def read():
            return await asyncio.wait_for(
                modal.Workspace.from_context().billing.summary.aio(cycle="this month"),
                timeout=BILLING_QUERY_TIMEOUT_SECONDS,
            )

        summary = asyncio.run(read())
        return {
            "metered_cost": summary.metered_cost,
            "billed_cost": summary.billed_cost,
            "adjustments": summary.adjustments,
            "breakdown": summary.metered_cost_breakdown,
        }


class OfflineProvider:
    """Explicit development mode. It never manufactures a playable video."""

    def configured(self) -> bool:
        return True

    def submit(self, payload: dict) -> str:
        raise ProviderError("当前为离线测试模式，没有调用 GPU，也不会生成真实视频")

    def poll(self, call_id: str) -> dict | None:
        raise ProviderError("离线测试模式无法查询 Modal 任务")

    def download(self, output_path: str, target: Path, max_bytes: int) -> int:
        raise ProviderError("离线测试模式没有真实视频可下载")
