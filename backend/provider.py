from __future__ import annotations

import os
import asyncio
import json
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
    def saved_result(self, job_id: str) -> dict: ...
    def download(self, output_path: str, target: Path, max_bytes: int) -> int: ...
    def billing_summary(self) -> dict: ...


def validate_output_path(value: object) -> str:
    if not isinstance(value, str) or not value or "\\" in value or "\x00" in value:
        raise ProviderError("生成服务返回了无效的输出文件路径")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or path.suffix.lower() not in {".mp4", ".png"}:
        raise ProviderError("生成服务返回了无效的输出文件路径")
    return value


class ModalProvider:
    def __init__(self, settings: Settings):
        self.settings = settings

    def configured(self) -> bool:
        return bool(os.getenv("MODAL_TOKEN_ID") and os.getenv("MODAL_TOKEN_SECRET"))

    def submit(self, payload: dict) -> str:
        import modal

        worker = modal.Cls.from_name(self.settings.modal_app_name, self.settings.modal_class_name)
        gpu = payload.get("gpu", self.settings.gpu)
        if gpu not in self.settings.selectable_gpus:
            raise ProviderError("任务指定的显卡不可用")
        if gpu != self.settings.gpu:
            worker = worker.with_options(gpu="H100!" if gpu == "H100" else gpu,
                                         cpu=self.settings.cpu_cores, memory=round(self.settings.memory_gib * 1024))
        elif payload.get("workflow", "original") == "original":
            # Preserve legacy payloads and their saved result fingerprints.
            payload = {key: value for key, value in payload.items() if key != "gpu"}
        call = worker().generate.spawn(payload)
        return call.object_id

    def poll(self, call_id: str) -> dict | None:
        import modal

        try:
            return modal.FunctionCall.from_id(call_id).get(timeout=0)
        except TimeoutError:
            return None

    def saved_result(self, job_id: str) -> dict:
        import modal

        volume = modal.Volume.from_name(self.settings.modal_output_volume)
        try:
            record = json.loads(b"".join(volume.read_file(f"{job_id}.json")))
        except (FileNotFoundError, modal.exception.NotFoundError):
            raise ProviderError("输出卷中还没有这条任务的作品记录，请确认原任务已完成、文件仍保留。") from None
        except (ValueError, UnicodeError):
            raise ProviderError("输出卷中的作品记录无法读取") from None
        result = record.get("result") if isinstance(record, dict) else None
        if not isinstance(result, dict) or result.get("output_path") not in (f"{job_id}.mp4", f"{job_id}.png"):
            raise ProviderError("输出卷中的作品记录与原任务不匹配")
        return result

    def download(self, output_path: str, target: Path, max_bytes: int) -> int:
        import modal

        safe_path = validate_output_path(output_path)
        volume = modal.Volume.from_name(self.settings.modal_output_volume)
        total = 0
        with target.open("xb") as handle:
            for chunk in volume.read_file(safe_path):
                total += len(chunk)
                if total > max_bytes:
                    raise ProviderError("生成的文件超过单文件大小限制，未保存到服务器")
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
    """Explicit development mode. It never manufactures generated media."""

    def configured(self) -> bool:
        return True

    def submit(self, payload: dict) -> str:
        raise ProviderError("当前为离线测试模式，没有调用 GPU，也不会生成真实作品")

    def poll(self, call_id: str) -> dict | None:
        raise ProviderError("离线测试模式无法查询 Modal 任务")

    def saved_result(self, job_id: str) -> dict:
        raise ProviderError("离线测试模式没有远端作品记录")

    def download(self, output_path: str, target: Path, max_bytes: int) -> int:
        raise ProviderError("离线测试模式没有真实作品可下载")
