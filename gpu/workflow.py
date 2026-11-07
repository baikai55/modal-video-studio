"""Adapt pinned, official ComfyUI API exports without changing user prompts."""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import re
import warnings
from pathlib import Path
from typing import Any

COMFY_COMMIT = "1332fabfcc507aa7c548cd5152071ed494c207e8"
TEMPLATE_COMMIT = "21d7cc4fb9afd983957f2d2d6b1d583860ccb40b"
TEMPLATES = {
    "base": ("h3_base_api.json", "fd8ff2e893d010adb7e59ea0054477b08d6def2f82271d9dc310bda26d6545d7"),
    "fast": ("fasth3_api.json", "f865f526b53d5cc24753e54d53387a92158485cd586b794b547a2d9aeef3bd2b"),
}
COMMON_MODELS = (
    ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_video_vae_int8_convrot.safetensors"),
    ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_audio_vae_fp32.safetensors"),
    ("Comfy-Org/MiniMax-H3", "text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"),
)
DIFFUSION_MODELS = {
    "base": ("Comfy-Org/MiniMax-H3", "diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors"),
    "fast": ("FastVideo/FastVideo-FastH3-Comfy", "diffusion_models/fastvideo_fasth3_8step_v2_pruned_int8_convrot.safetensors"),
}
PRESETS = {(768, 512, 124, 24), (960, 544, 124, 24), (1344, 768, 124, 24)}
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000
JOB_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}\Z")


def model_files(profile: str = "base") -> tuple[tuple[str, str], ...]:
    if profile not in DIFFUSION_MODELS:
        raise ValueError("模型配置必须是 base 或 fast")
    return (*COMMON_MODELS, DIFFUSION_MODELS[profile])


def validate_payload(payload: Any, profile: str = "base") -> dict[str, Any]:
    model_files(profile)
    if not isinstance(payload, dict):
        raise ValueError("生成参数必须是对象")
    required = {"job_id", "prompt", "width", "height", "num_frames", "fps", "seed"}
    if not required.issubset(payload) or set(payload) - required - {"image_base64"}:
        raise ValueError("生成参数缺失或包含不支持的字段")
    if not isinstance(payload["job_id"], str) or not JOB_ID.fullmatch(payload["job_id"]):
        raise ValueError("任务编号无效")
    prompt = payload["prompt"]
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 2000:
        raise ValueError("提示词需要 1–2000 个字符")
    for name in ("width", "height", "num_frames", "fps", "seed"):
        if type(payload[name]) is not int:
            raise ValueError(f"{name} 必须是整数")
    if tuple(payload[k] for k in ("width", "height", "num_frames", "fps")) not in PRESETS:
        raise ValueError("只支持已公布的 124 帧、24fps 预设")
    if not 0 <= payload["seed"] <= 2147483647:
        raise ValueError("种子超出允许范围")
    image = payload.get("image_base64")
    if image is not None:
        if not isinstance(image, str) or not image or len(image) > 4 * ((MAX_IMAGE_BYTES + 2) // 3):
            raise ValueError("参考图片大小或编码无效")
        if profile == "fast":
            raise ValueError("FastH3 8-Step V2 仅启用文生视频；图生视频请使用 H3 基础版")
    return dict(payload)


def decode_image(encoded: str) -> bytes:
    """Validate and normalize an image; never accept a path/URL from the caller."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    if len(encoded) > 4 * ((MAX_IMAGE_BYTES + 2) // 3):
        raise ValueError("参考图片超过 10 MiB")
    try:
        content = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("参考图片不是有效 base64") from exc
    if len(content) > MAX_IMAGE_BYTES:
        raise ValueError("参考图片超过 10 MiB")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(content)) as img:
                if img.format not in {"PNG", "JPEG", "WEBP"}:
                    raise ValueError("仅支持 PNG、JPEG、WebP 图片")
                if img.width * img.height > MAX_IMAGE_PIXELS or max(img.size) > 16384:
                    raise ValueError("参考图片尺寸过大")
                img.load()
                normalized = ImageOps.exif_transpose(img).convert("RGB")
                normalized.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
                output = io.BytesIO()
                normalized.save(output, format="PNG")
                return output.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValueError("参考图片无法解码") from exc


def _find(graph: dict, class_type: str) -> str:
    found = [key for key, node in graph.items() if node["class_type"] == class_type]
    if len(found) != 1:
        raise ValueError(f"固定工作流结构不符：{class_type}")
    return found[0]


def _prune(graph: dict, output_id: str) -> dict:
    keep: set[str] = set()
    visiting: set[str] = set()

    def visit(node_id: str) -> None:
        if node_id in visiting:
            raise ValueError("工作流出现循环")
        if node_id in keep:
            return
        if node_id not in graph:
            raise ValueError("工作流引用了不存在的节点")
        visiting.add(node_id)
        for value in graph[node_id]["inputs"].values():
            if isinstance(value, list) and len(value) == 2:
                if not isinstance(value[0], str) or type(value[1]) is not int:
                    raise ValueError("工作流连接无效")
                visit(value[0])
        visiting.remove(node_id)
        keep.add(node_id)

    visit(output_id)
    return {key: value for key, value in graph.items() if key in keep}


def build_workflow(payload: dict, profile: str = "base", image_name: str | None = None) -> dict:
    request = validate_payload(payload, profile)
    if bool(request.get("image_base64")) != bool(image_name):
        raise ValueError("参考图片与已校验的输入文件不一致")
    if image_name is not None and image_name != f"{request['job_id']}.png":
        raise ValueError("参考图片文件名不符合任务编号")
    name, expected_hash = TEMPLATES[profile]
    raw = (Path(__file__).parent / "templates" / name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_hash:
        raise ValueError("固定工作流校验失败")
    graph = json.loads(raw)
    conditioning = _find(graph, "MiniMaxH3ImageToVideo")
    inputs = graph[conditioning]["inputs"]
    inputs.update(prompt=request["prompt"], width=request["width"], height=request["height"], length=request["num_frames"])
    graph[_find(graph, "RandomNoise")]["inputs"]["noise_seed"] = request["seed"]
    graph[_find(graph, "CreateVideo")]["inputs"].update(fps=request["fps"], bit_depth=8, color_space="sRGB")
    if image_name:
        # This is the same optional first_frame input used by the official I2V template.
        graph["studio_input"] = {"class_type": "LoadImage", "inputs": {"image": image_name}}
        inputs["first_frame"] = ["studio_input", 0]
    if profile == "base":
        # Resolve the official turbo=false branch. Unused LoRA must not be downloaded
        # or validated, and preview resolution must never silently select distillation.
        model = [_find(graph, "UNETLoader"), 0]
        graph[_find(graph, "BasicScheduler")]["inputs"].update(model=model, steps=20)
        graph[_find(graph, "BasicGuider")]["inputs"]["model"] = model
    output_id = _find(graph, "SaveVideo")
    graph[output_id]["inputs"].update(filename_prefix=f"studio/{request['job_id']}", format="mp4", **{"format.codec": "h264", "codec": "h264"})
    return _prune(graph, output_id)


def find_video_output(history: dict, prompt_id: str, output_root: Path, job_id: str) -> Path:
    """Read only this job's actual Comfy output; reject traversal/symlink escapes."""
    entry = history.get(prompt_id, {})
    status = entry.get("status", {})
    if status.get("status_str") == "error":
        details = "ComfyUI 生成失败"
        for kind, value in status.get("messages", []):
            if kind == "execution_error":
                details = f"ComfyUI 节点 {value.get('node_type', '未知')} 执行失败（{value.get('exception_type', '运行错误')}）"
        raise RuntimeError(details)
    if not status.get("completed"):
        raise LookupError("任务尚未完成")
    root = output_root.resolve()
    candidates = []
    for output in entry.get("outputs", {}).values():
        # Core SaveVideo uses PreviewVideo: historically stored under images, later videos.
        for key in ("images", "videos", "gifs"):
            for file in output.get(key, []):
                filename = file.get("filename", "")
                subfolder = file.get("subfolder", "")
                if not isinstance(subfolder, str) or not isinstance(filename, str):
                    raise RuntimeError("视频输出路径格式无效")
                if file.get("type") != "output" or not filename.endswith(".mp4"):
                    continue
                if "/" in filename or "\\" in filename or not filename.startswith(f"{job_id}_"):
                    raise RuntimeError("视频输出不属于当前任务")
                path = (root / subfolder / filename).resolve()
                if not path.is_relative_to(root) or not path.is_file():
                    raise RuntimeError("视频输出路径无效")
                candidates.append(path)
    if len(set(candidates)) != 1:
        raise RuntimeError("生成完成但未找到唯一 MP4 文件")
    return candidates[0]
