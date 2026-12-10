"""Deploy with: python -m modal deploy -m gpu.modal_app.

This module defines resources only. Importing it does not download model weights,
allocate a GPU, or deploy the app.
"""

from __future__ import annotations

import json
import os
import hashlib
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from fractions import Fraction
from pathlib import Path

import modal

from gpu.models import accelerated_weights, check_model_cache, prepare_model_cache, image_weights
from gpu.image_workflow import IMAGE_MODES, IMAGE_WORKFLOWS, IMAGE_LORAS, H3_IMAGE_WORKFLOW, H3_IMAGE_COMFY_COMMIT, build_image_workflow, find_image_output, validate_image_payload
from gpu.options import ORIGINAL
from gpu.resources import ContainerResourceSampler, WorkerResources, WorkerRuntime
from gpu.workflow import COMFY_COMMIT, build_workflow, decode_image, decode_video, find_video_output, payload_mode, task_profile, validate_payload, validate_video_file

APP_NAME = os.environ.get("MODAL_APP_NAME", "modal-video-studio")
PROFILE = os.environ.get("MODAL_H3_PROFILE", "base")
RESOURCES = WorkerResources.from_env()
RUNTIME = WorkerRuntime.from_env(RESOURCES)
if PROFILE not in {"base", "fast"}:
    raise ValueError("MODAL_H3_PROFILE 必须是 base 或 fast")
WEIGHTS = "/weights"
OUTPUTS = "/results"
COMFY = "/opt/ComfyUI"
H3_IMAGE_COMFY = "/opt/ComfyUI-H3Image"
LOCAL_OUTPUT = "/tmp/studio-comfy-output"
LOCAL_INPUT = "/tmp/studio-comfy-input"
REQUEST_TIMEOUT = 2400
WEIGHTS_VOLUME_NAME = os.environ.get("MODAL_WEIGHTS_VOLUME", "modal-video-studio-weights")
OUTPUT_VOLUME_NAME = os.environ.get("MODAL_OUTPUT_VOLUME", "modal-video-studio-outputs")
RUNTIME_ENV = {"MODAL_APP_NAME": APP_NAME, "MODAL_H3_PROFILE": PROFILE, "MODAL_WEIGHTS_VOLUME": WEIGHTS_VOLUME_NAME, "MODAL_OUTPUT_VOLUME": OUTPUT_VOLUME_NAME, **RESOURCES.environment(), **RUNTIME.environment()}

app = modal.App(APP_NAME)
weights = modal.Volume.from_name(WEIGHTS_VOLUME_NAME, create_if_missing=True)
outputs = modal.Volume.from_name(OUTPUT_VOLUME_NAME, create_if_missing=True)
# Public Comfy-Org/FastVideo checkpoints do not require an HF credential. If needed,
# create a named Modal Secret containing HF_TOKEN; never bake it into the image.
secret_name = os.environ.get("MODAL_HF_SECRET")
download_secrets = [modal.Secret.from_name(secret_name, required_keys=["HF_TOKEN"])] if secret_name else []

cpu_image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("huggingface-hub==1.0.1")
    .env(RUNTIME_ENV)
    .add_local_dir(Path(__file__).parent, "/root/gpu", ignore=["__pycache__", "*.pyc"])
)

base_gpu_image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("git", "ffmpeg", "libgl1", "libglib2.0-0", "build-essential")
    .run_commands(
        f"git init {COMFY}",
        f"git -C {COMFY} remote add origin https://github.com/Comfy-Org/ComfyUI.git",
        f"git -C {COMFY} fetch --depth 1 origin {COMFY_COMMIT}",
        f"git -C {COMFY} checkout --detach FETCH_HEAD",
    )
    .pip_install("torch==2.14.0", "torchvision==0.29.0", index_url="https://download.pytorch.org/whl/cu130")
    .run_commands(f"python -m pip install -r {COMFY}/requirements.txt")
)
sage_image_id = os.environ.get("MODAL_SAGE_IMAGE_ID", "")
gpu_image = (
    (modal.Image.from_id(sage_image_id) if sage_image_id else base_gpu_image)
    .run_commands(
        f"git init {H3_IMAGE_COMFY}",
        f"git -C {H3_IMAGE_COMFY} remote add origin https://github.com/Comfy-Org/ComfyUI.git",
        f"git -C {H3_IMAGE_COMFY} fetch --depth 1 origin {H3_IMAGE_COMFY_COMMIT}",
        f"git -C {H3_IMAGE_COMFY} checkout --detach FETCH_HEAD",
    )
    .env({**RUNTIME_ENV, "MODAL_SAGE_IMAGE_ID": sage_image_id, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "DO_NOT_TRACK": "1", "PYTHONUNBUFFERED": "1"})
    .add_local_dir(Path(__file__).parent, "/root/gpu", ignore=["__pycache__", "*.pyc"])
)


@app.function(image=cpu_image, cpu=2, memory=8192, timeout=7200, max_containers=1, volumes={WEIGHTS: weights}, secrets=download_secrets, retries=0)
def prepare_models(include_fast: bool = False, refresh: bool = False, include_reference: bool = False, include_accelerated: bool = False) -> dict:
    """First/explicit download on CPU. Returns revisions and sizes, never a token."""
    weights.reload()
    manifest = prepare_model_cache(Path(WEIGHTS), include_fast=include_fast, refresh=refresh, include_reference=include_reference)
    if include_accelerated:
        accelerated_weights(Path(WEIGHTS), prepare=True)
    weights.commit()
    return {"ready": True, "files": list(manifest["files"].values())}


@app.function(image=cpu_image, cpu=1, memory=2048, timeout=180, volumes={WEIGHTS: weights}, retries=0)
def model_status(profile: str = "base") -> dict:
    """Readiness inspection without starting a GPU."""
    try:
        weights.reload()
        if profile in IMAGE_WORKFLOWS:
            return image_weights(Path(WEIGHTS), profile, lora_ids=list(IMAGE_LORAS[profile]))
        manifest = check_model_cache(Path(WEIGHTS), profile)
        return {"ready": True, "profile": profile, "comfy_commit": COMFY_COMMIT, "files": list(manifest["files"].values())}
    except (RuntimeError, ValueError, OSError) as exc:
        return {"ready": False, "profile": profile, "detail": str(exc)}


@app.function(image=cpu_image, cpu=2, memory=8192, timeout=7200, max_containers=1, volumes={WEIGHTS: weights}, secrets=download_secrets, retries=0)
def prepare_image_models(workflow: str = "z-image") -> dict:
    """Prepare pinned image weights on Modal CPU, with no GPU allocation."""
    if workflow not in IMAGE_WORKFLOWS:
        raise ValueError("生图工作流无效")
    weights.reload()
    status = image_weights(Path(WEIGHTS), workflow, prepare=True, lora_ids=list(IMAGE_LORAS[workflow]))
    weights.commit()
    return status


def _request(path: str, body: dict | None = None, timeout: float = 10) -> dict:
    raw = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request("http://127.0.0.1:8188" + path, data=raw, headers={"Content-Type": "application/json"})
    # Ignore inherited proxy settings for the private in-container ComfyUI process.
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout) as response:
        return json.loads(response.read() or b"{}")


def _resource_configuration(gpu: str, flags: tuple[str, ...]) -> dict:
    return {"configured_gpu_type": gpu,
            "configured_cpu_physical_cores": RESOURCES.cpu_cores,
            "configured_memory_mib": RESOURCES.memory_mib,
            "configured_runtime": RUNTIME.name,
            "comfy_runtime_flags": list(flags)}


@app.cls(
    image=gpu_image,
    gpu=RESOURCES.gpu,
    cpu=RESOURCES.cpu_cores,
    memory=RESOURCES.memory_mib,
    min_containers=0,
    max_containers=1,
    scaledown_window=5,
    timeout=2700,
    volumes={WEIGHTS: weights, OUTPUTS: outputs},
    retries=0,
)
@modal.concurrent(max_inputs=1)
class VideoWorker:
    @modal.enter()
    def setup(self):
        self.process = None
        self.active_profile = None
        self.sage = False
        self.comfy_directory = COMFY
        # Local identity for grouping this container's calls, never a host/account ID.
        self.container_id = uuid.uuid4().hex

    def _comfy_flags(self):
        return (*RUNTIME.comfy_flags, "--use-sage-attention") if self.sage else RUNTIME.comfy_flags

    def _start(self):
        started = time.perf_counter()
        for folder in (LOCAL_INPUT, LOCAL_OUTPUT, OUTPUTS):
            Path(folder).mkdir(parents=True, exist_ok=True)
        # Each category points at the CPU-prepared Volume. No auto-download nodes.
        config = {"studio": {"base_path": WEIGHTS + "/models", "diffusion_models": "diffusion_models", "text_encoders": "text_encoders", "vae": "vae", "loras": "loras"}}
        import yaml
        config_path = Path("/tmp/studio-model-paths.yaml")
        config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
        self.process = subprocess.Popen(
            [sys.executable, self.comfy_directory + "/main.py", "--listen", "127.0.0.1", "--port", "8188", "--disable-auto-launch", "--offline", "--disable-metadata", "--cache-none", "--reserve-vram", "2", "--input-directory", LOCAL_INPUT, "--output-directory", LOCAL_OUTPUT, "--extra-model-paths-config", str(config_path), *self._comfy_flags()],
            cwd=self.comfy_directory,
        )
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError("ComfyUI 启动失败；请检查该 Modal 容器日志")
            try:
                info = _request("/object_info")
                required = {"MiniMaxH3ImageConditioning"} if self.comfy_directory == H3_IMAGE_COMFY else {"MiniMaxH3ImageToVideo", "MiniMaxH3ReferenceToVideo", "SaveVideo", "LoadVideo", "GetVideoComponents"}
                if not required.issubset(info):
                    raise RuntimeError("固定 ComfyUI 版本未成功加载 H3/视频节点")
                return time.perf_counter() - started
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                time.sleep(1)
        self._stop()
        raise RuntimeError("ComfyUI 启动超时，已终止进程")

    def _stop(self):
        process = getattr(self, "process", None)
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
        self.process = None
        self.active_profile = None

    @modal.exit()
    def shutdown(self):
        self._stop()

    @modal.method()
    def generate(self, payload: dict) -> dict:
        started = time.perf_counter()
        method_deadline = time.monotonic() + REQUEST_TIMEOUT
        is_image = isinstance(payload, dict) and isinstance(payload.get("mode"), str) and payload["mode"] in IMAGE_MODES
        request = validate_image_payload(payload) if is_image else validate_payload(payload, PROFILE)
        workflow = request.get("workflow", ORIGINAL)
        profile = workflow if is_image else task_profile(request, PROFILE)
        gpu = request.get("gpu", RESOURCES.gpu)
        if is_image and gpu not in {"L40S", "H100"}:
            raise ValueError("生图仅支持 L40S 或 H100")
        accelerated = not is_image and workflow != ORIGINAL
        if accelerated and (not sage_image_id or gpu not in {"L40S", "H100"}):
            raise ValueError("加速工作流需要 SageAttention 镜像和支持的显卡")
        # Preserve the original no-mode base/fast fingerprint. New requests
        # include their explicit mode and every image/video in the request.
        fingerprint = hashlib.sha256(json.dumps({"profile": PROFILE, "request": request}, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        extension = ".png" if is_image else ".mp4"
        output_path = Path(OUTPUTS) / f"{request['job_id']}{extension}"
        record_path = Path(OUTPUTS) / f"{request['job_id']}.json"
        # Never silently rerun a completed billable request with the same ID.
        if record_path.exists():
            record = json.loads(record_path.read_text())
            fingerprints = {fingerprint}
            if workflow == ORIGINAL and "gpu" not in request and payload_mode(request) in {"text", "image"} and not request.get("reference_video_use_audio", False):
                # The upgraded backend now sends inferred mode and audio=false
                # for old jobs. They remain equivalent to their original T2V/I2V
                # payload; real reference modes/media never use this fallback.
                legacy = {key: value for key, value in request.items() if key in {
                    "job_id", "prompt", "width", "height", "num_frames", "fps", "seed", "image_base64",
                }}
                fingerprints.add(hashlib.sha256(json.dumps({"profile": PROFILE, "request": legacy}, ensure_ascii=False, sort_keys=True).encode()).hexdigest())
            if record.get("fingerprint") not in fingerprints:
                raise ValueError("相同任务编号不能用于不同的生成参数")
            if record.get("result", {}).get("output_path") != output_path.name or not output_path.is_file():
                raise RuntimeError("原任务的输出文件缺失或记录不匹配，未重新生成")
            return record["result"]
        if any((Path(OUTPUTS) / f"{request['job_id']}{suffix}").exists() for suffix in (".mp4", ".png")):
            raise RuntimeError("原任务已有输出但记录缺失，未重新生成")
        input_paths = []
        temporary = output_path.with_suffix(".partial" + extension)
        prompt_id = None
        startup_seconds = 0.0
        is_cold_start = False
        resource_sampler = ContainerResourceSampler().start()
        resource_usage = None
        try:
            def save_image(encoded, filename):
                path = Path(LOCAL_INPUT) / filename
                input_paths.append(path)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(decode_image(encoded))
                return path.name

            image_name = None
            if request.get("image_base64"):
                image_name = save_image(request["image_base64"], f"{request['job_id']}.png")
            end_image_name = None
            if request.get("end_image_base64"):
                end_image_name = save_image(request["end_image_base64"], f"{request['job_id']}-end.png")
            reference_names = [save_image(encoded, f"{request['job_id']}-ref-{index + 1}.png")
                               for index, encoded in enumerate(request.get("reference_images_base64") or [])]
            video_name = None
            if request.get("reference_video_base64"):
                video_path = Path(LOCAL_INPUT) / f"{request['job_id']}-ref.mp4"
                input_paths.append(video_path)
                video_path.parent.mkdir(parents=True, exist_ok=True)
                video_path.write_bytes(decode_video(request["reference_video_base64"]))
                validate_video_file(video_path, use_audio=request.get("reference_video_use_audio", False))
                video_name = video_path.name
            if is_image:
                graph = build_image_workflow(request, reference_image_names=reference_names)
            else:
                graph = build_workflow(request, PROFILE, image_name, end_image_name=end_image_name,
                                       reference_image_names=reference_names, reference_video_name=video_name)
            if self.process is not None and self.active_profile != (profile, workflow):
                # The two large transformers must not remain resident together.
                # Switch inside this same single GPU container, between jobs.
                self._stop()
            # Modal Volumes cannot reload while Comfy still holds weight files
            # open. Same-profile warm calls already see the prepared revision;
            # a cold start or checkpoint switch reloads only after shutdown.
            needs_start = self.process is None or self.process.poll() is not None
            if needs_start:
                weights.reload()
            if is_image:
                image_weights(Path(WEIGHTS), workflow, lora_ids=[
                    selection["id"] for selection in request.get("image_parameters", {}).get("loras", [])
                ])
            else:
                check_model_cache(Path(WEIGHTS), profile)
            if accelerated:
                accelerated_weights(Path(WEIGHTS), workflow)
            self.sage = accelerated
            self.comfy_directory = H3_IMAGE_COMFY if workflow == H3_IMAGE_WORKFLOW else COMFY
            if needs_start:
                startup_seconds = self._start()
                is_cold_start = True
            self.active_profile = (profile, workflow)
            # Validate the real object schema before the one and only queue submission.
            info = _request("/object_info")
            missing = {n["class_type"] for n in graph.values()} - info.keys()
            if missing:
                raise RuntimeError("ComfyUI 缺少节点：" + ", ".join(sorted(missing)))
            generation_started = time.perf_counter()
            try:
                submitted = _request("/prompt", {"prompt": graph, "client_id": request["job_id"]}, timeout=60)
            except urllib.error.HTTPError as exc:
                # Error bodies can contain user prompts; leave them out of public errors.
                raise RuntimeError(f"ComfyUI 工作流校验失败（HTTP {exc.code}）；未自动重试") from exc
            prompt_id = submitted.get("prompt_id")
            if not prompt_id or submitted.get("node_errors"):
                raise RuntimeError("ComfyUI 拒绝了工作流，未自动重试")
            while time.monotonic() < method_deadline:
                if self.process.poll() is not None:
                    raise RuntimeError("ComfyUI 进程退出，生成失败")
                history = _request("/history/" + prompt_id)
                try:
                    find_output = find_image_output if is_image else find_video_output
                    produced = find_output(history, prompt_id, Path(LOCAL_OUTPUT), request["job_id"])
                    break
                except LookupError:
                    time.sleep(2)
            else:
                raise RuntimeError("生成超时；已停止进程，不会自动重试")
            elapsed = time.perf_counter() - generation_started
            # Validate real output metadata, then remux for browser seeking without
            # another video encode. All arguments are fixed or locally generated paths.
            if is_image:
                from PIL import Image
                with Image.open(produced) as image:
                    if image.format != "PNG" or image.size != (request["width"], request["height"]):
                        raise RuntimeError("生成的图片格式或尺寸与任务不符")
                    image.verify()
                shutil.copyfile(produced, temporary)
            else:
                probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,nb_frames,avg_frame_rate", "-of", "json", str(produced)], check=True, capture_output=True, text=True, timeout=30)
                streams = json.loads(probe.stdout).get("streams", [])
                if not streams or (streams[0].get("width"), streams[0].get("height")) != (request["width"], request["height"]):
                    raise RuntimeError("生成的视频尺寸与任务不符")
                if int(streams[0].get("nb_frames", 0)) != request["num_frames"] or Fraction(streams[0].get("avg_frame_rate", "0/1")) != request["fps"]:
                    raise RuntimeError("生成的视频帧数或帧率与任务不符")
                subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(produced), "-map", "0", "-c", "copy", "-movflags", "+faststart", str(temporary)], check=True, timeout=120)
            if temporary.stat().st_size < 1024:
                raise RuntimeError("生成的作品文件为空或不完整")
            temporary.replace(output_path)
            total_seconds = round(time.perf_counter() - started, 3)
            generation_seconds = round(elapsed, 3)
            startup_seconds = round(startup_seconds, 3)
            resource_usage = resource_sampler.stop()
            resource_usage.update(_resource_configuration(gpu, self._comfy_flags()))
            result = {
                "output_path": output_path.name,
                "resource_usage": resource_usage,
                "metrics": {
                    # These intervals exclude Modal scheduling and image boot. The
                    # generation interval still includes checkpoint loading and decode.
                    "startup_seconds": startup_seconds,
                    "generation_seconds": generation_seconds,
                    "other_seconds": round(max(0.0, total_seconds - startup_seconds - generation_seconds), 3),
                    "total_seconds": total_seconds,
                    "is_cold_start": is_cold_start,
                    "container_id": self.container_id,
                    "output_bytes": output_path.stat().st_size,
                },
            }
            record_path.write_text(json.dumps({"fingerprint": fingerprint, "result": result}), encoding="utf-8")
            outputs.commit()
            return result
        except Exception:
            # A timed-out HTTP client must not leave the GPU job running out of sight.
            self._stop()
            raise
        finally:
            # A cached replay returned above keeps its original observations.
            # This is container telemetry, not a Modal billing measurement.
            if resource_usage is None:
                resource_usage = resource_sampler.stop()
                resource_usage.update(_resource_configuration(gpu, self._comfy_flags()))
            try:
                print("Container resource samples: " + json.dumps(resource_usage, sort_keys=True), flush=True)
            except Exception:
                pass
            for input_path in input_paths:
                input_path.unlink(missing_ok=True)
            temporary.unlink(missing_ok=True)
            job_folder = Path(LOCAL_OUTPUT) / "studio"
            for file in job_folder.glob(f"{request['job_id']}_*{extension}"):
                file.unlink(missing_ok=True)
            if prompt_id and self.process is not None:
                try:
                    _request("/history", {"delete": [prompt_id]})
                except (urllib.error.URLError, TimeoutError, ConnectionError):
                    pass
