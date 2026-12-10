from __future__ import annotations

import asyncio
import base64
import json
import logging
import shutil
import time
from datetime import datetime
from pathlib import Path

from filelock import FileLock, Timeout
from PIL import Image, UnidentifiedImageError
from gpu.image_workflow import IMAGE_MODES
from gpu.options import validate_workflow

from .config import Settings
from .database import Database, now
from .measurements import clean_metrics
from .generation import REFERENCE_MODES, reference_ids, validate_selection
from .provider import Provider, ProviderError, validate_output_path

logger = logging.getLogger("modal_video_studio.worker")


def safe_file(root: Path, relative: str) -> Path:
    root = root.resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ProviderError("文件路径无效")
    return path


class JobWorker:
    def __init__(self, db: Database, provider: Provider, settings: Settings):
        self.db = db
        self.provider = provider
        self.settings = settings
        self.stop_event = asyncio.Event()
        self.task: asyncio.Task | None = None
        self.lock = FileLock(str(settings.data_dir / "executor.lock"), thread_local=False)
        self.owns_lock = False

    async def start(self) -> None:
        try:
            self.lock.acquire(timeout=0)
        except Timeout:
            logger.info("Another process owns the persistent queue executor")
            return
        self.owns_lock = True
        self.db.recover_uncertain_dispatches()
        self.task = asyncio.create_task(self.run(), name="video-job-executor")

    async def stop(self) -> None:
        self.stop_event.set()
        if self.task:
            # Do not cancel a thread performing spawn: it must finish persisting call_id.
            # A bounded process shutdown can still interrupt; startup recovery handles ambiguity.
            await self.task
        if self.owns_lock:
            self.lock.release()
            self.owns_lock = False

    async def pause(self, seconds: float | None = None) -> None:
        try:
            await asyncio.wait_for(self.stop_event.wait(), timeout=seconds or self.settings.poll_seconds)
        except asyncio.TimeoutError:
            pass

    async def run(self) -> None:
        while not self.stop_event.is_set():
            try:
                job = self.db.claim_or_resume()
                if job is None:
                    await self.pause()
                    continue
                await self.process(job)
            except Exception as exc:
                # Only log the class, never a remote traceback containing prompts or secrets.
                logger.error("Queue executor error (%s)", type(exc).__name__)
                await self.pause()

    def check_storage(self) -> None:
        with self.db.connection() as connection:
            rows = connection.execute("SELECT metrics FROM jobs WHERE status='succeeded'").fetchall()
        used = sum(int(json.loads(row["metrics"] or "{}").get("output_bytes", 0)) for row in rows)
        if used >= self.settings.max_storage_bytes:
            raise ProviderError("作品存储空间已达到上限，请先删除不需要的历史作品")
        if shutil.disk_usage(self.settings.data_dir).free < self.settings.min_free_disk_bytes + self.settings.max_output_bytes:
            raise ProviderError("服务器可用磁盘不足，请先清理空间后再生成")

    def payload(self, job: dict) -> dict:
        mode = job.get("mode") or ("image" if job.get("input_id") else "text")
        fields = ("prompt", "width", "height", "seed") if mode in IMAGE_MODES else ("prompt", "width", "height", "num_frames", "fps", "seed")
        result = {key: job[key] for key in fields}
        result["job_id"] = job["id"]
        if job.get("workflow", "original") != "original":
            result["workflow"] = job["workflow"]
        if job.get("gpu"):
            result["gpu"] = job["gpu"]
        references = reference_ids(job)
        try:
            validate_selection(mode, job.get("input_id"), job.get("end_input_id"), references, job.get("reference_video_id"), workflow=job.get("workflow", "original"))
            validate_workflow(job.get("workflow", "original"), mode)
        except ValueError:
            raise ProviderError("任务的生成方式与素材不匹配，请重新创建任务") from None
        result["mode"] = mode
        use_audio = bool(job.get("reference_video_use_audio", False))
        if mode in IMAGE_MODES:
            if use_audio:
                raise ProviderError("生图任务不支持原声参考，请重新创建任务")
            if job.get("image_parameters") is not None:
                result["image_parameters"] = json.loads(job["image_parameters"])
            if references:
                result["reference_images_base64"] = [self.upload_base64(value, "image") for value in references]
            return result
        if use_audio and (mode not in REFERENCE_MODES or not job.get("reference_video_id")):
            raise ProviderError("原声参考需要含声音的参考视频，请重新创建任务")
        result["reference_video_use_audio"] = use_audio
        for role, field in (("input_id", "image_base64"), ("end_input_id", "end_image_base64")):
            if job.get(role):
                result[field] = self.upload_base64(job[role], "image")
        if references:
            result["reference_images_base64"] = [self.upload_base64(value, "image") for value in references]
        if job.get("reference_video_id"):
            result["reference_video_base64"] = self.upload_base64(job["reference_video_id"], "video", require_audio=use_audio)
        return result

    def upload_base64(self, upload_id: str, kind: str, *, require_audio: bool = False) -> str:
        with self.db.connection() as connection:
            upload = connection.execute("SELECT path,kind,bytes,has_audio FROM uploads WHERE id=?", (upload_id,)).fetchone()
        if upload is None or upload["kind"] != kind:
            raise ProviderError("任务的输入素材已不存在或类型不正确")
        if require_audio and not upload["has_audio"]:
            raise ProviderError("参考视频没有音轨，请关闭原声参考或重新上传")
        limit = self.settings.max_normalized_video_bytes if kind == "video" else self.settings.max_upload_bytes
        path = safe_file(self.settings.data_dir, upload["path"])
        try:
            if not path.is_file() or not 0 < path.stat().st_size <= limit:
                raise ProviderError("输入素材已不存在、为空或超过大小限制")
            with path.open("rb") as source:
                data = source.read(limit + 1)
        except OSError:
            raise ProviderError("无法读取任务的输入素材，请重新上传") from None
        if not data or len(data) > limit or len(data) != upload["bytes"]:
            raise ProviderError("输入素材大小发生变化，请重新上传")
        return base64.b64encode(data).decode("ascii")

    async def process(self, job: dict) -> None:
        try:
            if job["status"] == "recovering":
                result = await asyncio.to_thread(self.provider.saved_result, job["id"])
                await asyncio.to_thread(self.save_result, job, result)
                return
            if not job["call_id"]:
                if not self.provider.configured():
                    raise ProviderError("Modal 尚未配置，任务没有提交到 GPU")
                self.check_storage()
                payload = await asyncio.to_thread(self.payload, job)
                try:
                    call_id = await asyncio.to_thread(self.provider.submit, payload)
                except ProviderError:
                    raise
                except Exception as exc:
                    logger.warning("Modal submission failed for job %s (%s)", job["id"], type(exc).__name__)
                    raise ProviderError("提交生成任务失败，未自动重试。请检查 Modal 部署、额度和连接；网络中断时请先确认远端是否已创建任务。") from None
                if not isinstance(call_id, str) or not call_id:
                    raise ProviderError("生成服务未返回有效任务编号，请先检查远端任务，未自动重试")
                self.db.update_job(job["id"], call_id=call_id, status="running")
                job["call_id"] = call_id

            # A running status means accepted remotely; it does not promise the model has finished loading.
            poll_failures = 0
            while not self.stop_event.is_set():
                try:
                    result = await asyncio.to_thread(self.provider.poll, job["call_id"])
                    poll_failures = 0
                except ProviderError:
                    raise
                except Exception as exc:
                    poll_failures += 1
                    logger.warning("Modal poll failed for job %s (%s)", job["id"], type(exc).__name__)
                    # Poll retries cannot create a second GPU task. Bound them so a dead task cannot
                    # hold the personal queue forever. Call ID stays in SQLite for diagnosis.
                    if poll_failures >= 5:
                        raise ProviderError("暂时无法取得 Modal 任务结果。远端任务可能仍在运行，请检查控制台；本任务没有自动重新生成。") from None
                    await self.pause()
                    continue
                if result is not None:
                    if isinstance(result, dict):
                        known_metrics = clean_metrics(result.get("metrics"))
                        if known_metrics:
                            # Keep known GPU time even if result transfer later fails.
                            self.db.update_job(job["id"], metrics=json.dumps(known_metrics))
                    try:
                        await asyncio.to_thread(self.save_result, job, result)
                    except ProviderError:
                        raise
                    except Exception as exc:
                        logger.warning("Result transfer failed for job %s (%s)", job["id"], type(exc).__name__)
                        raise ProviderError("生成服务已返回结果，网站取回作品失败。可在作品详情中重新取回。") from None
                    return
                started = datetime.fromisoformat(job["started_at"]).timestamp()
                if time.time() - started > self.settings.job_timeout_seconds + 300:
                    raise ProviderError("等待生成结果已超时。远端任务可能仍在运行，请检查 Modal；未自动重试，也不代表计费已停止。")
                await self.pause()
        except ProviderError as exc:
            self.db.update_job(job["id"], status="failed", error=str(exc), completed_at=now())
        except Exception as exc:
            logger.error("Job %s failed (%s)", job["id"], type(exc).__name__)
            self.db.update_job(
                job["id"], status="failed", completed_at=now(),
                error=("作品取回失败，请检查输出卷文件和网站连接后重新取回。" if job["status"] == "recovering"
                       else "任务处理失败，未自动重新生成。请查看服务状态与 Modal 任务记录。"),
            )

    def save_result(self, job: dict, result: object) -> None:
        if not isinstance(result, dict):
            raise ProviderError("生成服务返回格式不正确")
        output_path = validate_output_path(result.get("output_path"))
        is_image = job.get("mode") in IMAGE_MODES
        suffix = ".png" if is_image else ".mp4"
        if Path(output_path).suffix.lower() != suffix or (is_image and output_path != f"{job['id']}.png"):
            raise ProviderError("生成服务返回的文件与任务类型不匹配")
        self.check_storage()
        output_dir = self.settings.data_dir / "outputs"
        output_dir.mkdir(parents=True, exist_ok=True)
        target = output_dir / f"{job['id']}{suffix}"
        temporary = output_dir / f"{job['id']}.part"
        temporary.unlink(missing_ok=True)
        try:
            self.provider.download(output_path, temporary, self.settings.max_output_bytes)
            size = temporary.stat().st_size
            if size < 12 or size > self.settings.max_output_bytes:
                raise ProviderError("生成的文件为空或超过大小限制")
            if is_image:
                try:
                    with Image.open(temporary) as image:
                        if image.format != "PNG" or image.size != (job["width"], job["height"]) or getattr(image, "n_frames", 1) != 1:
                            raise ProviderError("生成服务返回的图片格式或尺寸与任务不匹配")
                        image.load()
                except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
                    raise ProviderError("生成服务返回的文件不是有效的 PNG") from None
            else:
                with temporary.open("rb") as video:
                    if b"ftyp" not in video.read(64):
                        raise ProviderError("生成服务返回的文件不是有效的 MP4")
            with self.db.connection() as connection:
                existing = connection.execute("SELECT metrics FROM jobs WHERE status='succeeded'").fetchall()
            used = sum(int(json.loads(row["metrics"] or "{}").get("output_bytes", 0)) for row in existing)
            if used + size > self.settings.max_storage_bytes:
                raise ProviderError("生成后的作品超过总存储上限，文件仍可在 Modal 输出卷检查")
            metrics = clean_metrics(result.get("metrics"))
            reported_size = metrics.get("output_bytes")
            if reported_size is not None and reported_size != size:
                raise ProviderError("作品未完整取回，请重新取回原任务的结果")
            metrics["output_bytes"] = size
            temporary.replace(target)
            self.db.update_job(
                job["id"], status="succeeded", completed_at=now(), output_path=f"outputs/{job['id']}{suffix}",
                metrics=json.dumps(metrics), error=None,
            )
        finally:
            temporary.unlink(missing_ok=True)
