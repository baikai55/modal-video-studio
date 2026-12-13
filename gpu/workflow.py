"""Adapt pinned, official ComfyUI API exports without changing user prompts."""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import re
import subprocess
import warnings
from fractions import Fraction
from pathlib import Path
from typing import Any
from gpu.image_workflow import MAX_PROMPT_LENGTH
from gpu.options import FP8, TURBO, ORIGINAL, validate_workflow

COMFY_COMMIT = "1332fabfcc507aa7c548cd5152071ed494c207e8"
TEMPLATE_COMMIT = "21d7cc4fb9afd983957f2d2d6b1d583860ccb40b"
TEMPLATES = {
    "base": ("h3_base_api.json", "fd8ff2e893d010adb7e59ea0054477b08d6def2f82271d9dc310bda26d6545d7"),
    "fast": ("fasth3_api.json", "f865f526b53d5cc24753e54d53387a92158485cd586b794b547a2d9aeef3bd2b"),
    "reference": ("h3_reference_api.json", "ba193f2d110e9c2bbb03dfbe3fbbcdaf5c246aa6542ff2197c6887aa5f7e2bd5"),
}
COMMON_MODELS = (
    ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_video_vae_int8_convrot.safetensors"),
    ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_audio_vae_fp32.safetensors"),
    ("Comfy-Org/MiniMax-H3", "text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"),
)
DIFFUSION_MODELS = {
    "base": ("Comfy-Org/MiniMax-H3", "diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors"),
    "fast": ("FastVideo/FastVideo-FastH3-Comfy", "diffusion_models/fastvideo_fasth3_8step_v2_pruned_int8_convrot.safetensors"),
    "reference": ("Comfy-Org/MiniMax-H3", "diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors"),
}
FP8_MODEL = "minimax_h3_ref2va_pruned_fp8_scaled.safetensors"
TURBO_LORA = "minimax_h3_ref2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors"
MIN_DURATION_SECONDS = 5
MAX_DURATION_SECONDS = 15
VIDEO_FPS = 24
CANVAS_MULTIPLE = 32
FRAME_INTERVAL = 17
FRAME_OFFSET = 5
PRESETS = {
    (width, height, seconds * VIDEO_FPS + (FRAME_OFFSET - seconds * VIDEO_FPS) % FRAME_INTERVAL, VIDEO_FPS)
    for width, height in ((768, 512), (960, 544), (1344, 768), (1920, 1080),
                         (512, 768), (544, 960), (768, 1344), (1080, 1920), (768, 768))
    for seconds in range(MIN_DURATION_SECONDS, MAX_DURATION_SECONDS + 1)
}
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000
MAX_VIDEO_BYTES = 20 * 1024 * 1024
MODES = {"text", "image", "keyframes", "reference", "motion", "edit"}
REFERENCE_MODES = {"reference", "motion", "edit"}
JOB_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}\Z")


def model_files(profile: str = "base") -> tuple[tuple[str, str], ...]:
    if profile not in DIFFUSION_MODELS:
        raise ValueError("模型配置必须是 base、fast 或 reference")
    return (*COMMON_MODELS, DIFFUSION_MODELS[profile])


def payload_mode(payload: dict) -> str:
    """Infer legacy requests without changing their stored replay fingerprint."""
    return payload.get("mode", "image" if payload.get("image_base64") else "text")


def task_profile(payload: dict, default_profile: str = "base") -> str:
    if payload_mode(payload) in REFERENCE_MODES:
        return "reference"
    return "fast" if default_profile == "fast" else "base"


def validate_payload(payload: Any, profile: str = "base") -> dict[str, Any]:
    model_files(profile)
    if not isinstance(payload, dict):
        raise ValueError("生成参数必须是对象")
    required = {"job_id", "prompt", "width", "height", "num_frames", "fps", "seed"}
    media_fields = {"image_base64", "end_image_base64", "reference_images_base64", "reference_video_base64"}
    if not required.issubset(payload) or set(payload) - required - media_fields - {"mode", "reference_video_use_audio", "gpu", "workflow"}:
        raise ValueError("生成参数缺失或包含不支持的字段")
    if not isinstance(payload["job_id"], str) or not JOB_ID.fullmatch(payload["job_id"]):
        raise ValueError("任务编号无效")
    prompt = payload["prompt"]
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > MAX_PROMPT_LENGTH:
        raise ValueError(f"提示词需要 1–{MAX_PROMPT_LENGTH} 个字符")
    for name in ("width", "height", "num_frames", "fps", "seed"):
        if type(payload[name]) is not int:
            raise ValueError(f"{name} 必须是整数")
    if tuple(payload[k] for k in ("width", "height", "num_frames", "fps")) not in PRESETS:
        raise ValueError("只支持已公布分辨率、5–15 秒整数时长对齐后的帧数及 24fps")
    if not 0 <= payload["seed"] <= 2147483647:
        raise ValueError("种子超出允许范围")
    mode = payload_mode(payload)
    if not isinstance(mode, str) or mode not in MODES:
        raise ValueError("生成模式无效")
    workflow = payload.get("workflow", ORIGINAL)
    validate_workflow(workflow, mode)
    if "gpu" in payload and payload["gpu"] not in ("L40S", "H100", "A100-80GB"):
        raise ValueError("显卡无效")
    if workflow != ORIGINAL and task_profile(payload, profile) == "fast":
        raise ValueError("所选工作流不适用于 FastH3")
    present = {key for key in media_fields if payload.get(key) is not None}
    expected = {
        "text": set(), "image": {"image_base64"},
        "keyframes": {"image_base64", "end_image_base64"},
        "reference": {"reference_images_base64"},
        "motion": {"reference_images_base64", "reference_video_base64"},
        "edit": {"reference_images_base64", "reference_video_base64"},
    }[mode]
    if not expected.issubset(present) or present - expected - ({"reference_video_base64"} if mode == "reference" else set()):
        raise ValueError("当前模式的图片或视频输入组合不正确")
    references = payload.get("reference_images_base64")
    if references is not None and (not isinstance(references, list) or not 1 <= len(references) <= 4):
        raise ValueError("参考模式需要 1–4 张参考图片")
    images = [payload[key] for key in ("image_base64", "end_image_base64") if payload.get(key) is not None]
    images.extend(references or [])
    for image in images:
        if not isinstance(image, str) or not image or len(image) > 4 * ((MAX_IMAGE_BYTES + 2) // 3):
            raise ValueError("参考图片大小或编码无效")
    if task_profile(payload, profile) == "fast" and mode != "text":
        raise ValueError("FastH3 8-Step V2 仅启用文生视频；图生视频请使用 H3 基础版")
    video = payload.get("reference_video_base64")
    if video is not None and (not isinstance(video, str) or not video or len(video) > 4 * ((MAX_VIDEO_BYTES + 2) // 3)):
        raise ValueError("参考视频大小或编码无效，最大 20 MiB")
    use_audio = payload.get("reference_video_use_audio", False)
    if type(use_audio) is not bool:
        raise ValueError("声音参考开关必须是布尔值")
    if use_audio and (mode not in REFERENCE_MODES or video is None):
        raise ValueError("声音参考需要参考模式及参考视频")
    return dict(payload)


def decode_video(encoded: str) -> bytes:
    """Accept bounded MP4 bytes only; never accept a URL, path, or playlist."""
    if not isinstance(encoded, str) or len(encoded) > 4 * ((MAX_VIDEO_BYTES + 2) // 3):
        raise ValueError("参考视频超过 20 MiB")
    try:
        content = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("参考视频不是有效 base64") from exc
    if len(content) > MAX_VIDEO_BYTES:
        raise ValueError("参考视频超过 20 MiB")
    if len(content) < 16 or content[4:8] != b"ftyp":
        raise ValueError("参考视频必须是已规范的 MP4")
    return content


def validate_video_file(path: Path, use_audio: bool = False) -> None:
    """Probe normalized local media with networking disabled before Comfy sees it."""
    try:
        probe = subprocess.run([
            "ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
            "-format_whitelist", "mov", "-count_frames", "-show_entries",
            "format=format_name,duration:stream=codec_type,codec_name,width,height,nb_frames,nb_read_frames,avg_frame_rate,r_frame_rate,duration,sample_rate,channels",
            "-of", "json", str(path),
        ], check=True, capture_output=True, text=True, timeout=30)
        metadata = json.loads(probe.stdout)
        streams = metadata["streams"]
        videos = [stream for stream in streams if stream.get("codec_type") == "video"]
        audios = [stream for stream in streams if stream.get("codec_type") == "audio"]
        if len(videos) != 1 or videos[0].get("codec_name") != "h264" or len(audios) > 1 or len(streams) != 1 + len(audios):
            raise ValueError("参考视频必须是单路 H.264 画面及可选单路 AAC 音轨的 MP4")
        if use_audio and not audios:
            raise ValueError("参考视频没有音轨，请关闭声音参考或更换视频")
        for audio in audios:
            if audio.get("codec_name") != "aac" or int(audio.get("sample_rate", 0)) != 32000 or audio.get("channels") != 2:
                raise ValueError("参考音轨必须是 AAC、32kHz 双声道")
            audio_duration = Fraction(str(audio.get("duration", metadata["format"]["duration"])))
            if not 0 < audio_duration <= Fraction(126, 24):
                raise ValueError("参考音轨的长度超出视频限制")
        stream = videos[0]
        width, height = stream["width"], stream["height"]
        if type(width) is not int or type(height) is not int or min(width, height) < 2 or max(width, height) > 960:
            raise ValueError("参考视频最长边不能超过 960 像素")
        if Fraction(stream["avg_frame_rate"]) != 24 or Fraction(stream["r_frame_rate"]) != 24:
            raise ValueError("参考视频必须是恒定 24fps")
        count = int(stream["nb_read_frames"])
        duration = Fraction(str(stream.get("duration", metadata["format"]["duration"])))
        # Allow container timestamp rounding at the documented 5.2s boundary,
        # but never more than 125 decoded frames. The H3 node crops to 124.
        if not 48 <= count <= 125 or not Fraction(2) <= duration <= Fraction(126, 24):
            raise ValueError("参考视频需要 2–5.2 秒，最多 125 帧")
        if abs(duration - Fraction(count, 24)) > Fraction(1, 24):
            raise ValueError("参考视频的时长与帧数不一致")
        if stream.get("nb_frames") not in (None, "N/A") and int(stream["nb_frames"]) != count:
            raise ValueError("参考视频未完整解码")
        if "mp4" not in metadata["format"]["format_name"].split(","):
            raise ValueError("参考视频容器不是 MP4")
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError, KeyError, TypeError, ZeroDivisionError, json.JSONDecodeError) as exc:
        raise ValueError("参考视频无法校验，需重新上传规范的 MP4") from exc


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


def build_workflow(
    payload: dict, profile: str = "base", image_name: str | None = None, *,
    end_image_name: str | None = None, reference_image_names: list[str] | None = None,
    reference_video_name: str | None = None,
) -> dict:
    request = validate_payload(payload, profile)
    profile = task_profile(request, profile)
    if bool(request.get("image_base64")) != bool(image_name):
        raise ValueError("参考图片与已校验的输入文件不一致")
    if image_name is not None and image_name != f"{request['job_id']}.png":
        raise ValueError("参考图片文件名不符合任务编号")
    if bool(request.get("end_image_base64")) != bool(end_image_name) or (end_image_name and end_image_name != f"{request['job_id']}-end.png"):
        raise ValueError("尾帧图片与已校验的输入文件不一致")
    references = request.get("reference_images_base64") or []
    expected_names = [f"{request['job_id']}-ref-{i + 1}.png" for i in range(len(references))]
    if (reference_image_names or []) != expected_names:
        raise ValueError("参考图片列表与已校验的输入文件不一致")
    if bool(request.get("reference_video_base64")) != bool(reference_video_name) or (reference_video_name and reference_video_name != f"{request['job_id']}-ref.mp4"):
        raise ValueError("参考视频与已校验的输入文件不一致")
    name, expected_hash = TEMPLATES[profile]
    raw = (Path(__file__).parent / "templates" / name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_hash:
        raise ValueError("固定工作流校验失败")
    graph = json.loads(raw)
    conditioning = _find(graph, "MiniMaxH3ReferenceToVideo" if profile == "reference" else "MiniMaxH3ImageToVideo")
    inputs = graph[conditioning]["inputs"]
    width = (request["width"] + CANVAS_MULTIPLE - 1) // CANVAS_MULTIPLE * CANVAS_MULTIPLE
    height = (request["height"] + CANVAS_MULTIPLE - 1) // CANVAS_MULTIPLE * CANVAS_MULTIPLE
    inputs.update(prompt=request["prompt"], width=width, height=height, length=request["num_frames"])
    graph[_find(graph, "RandomNoise")]["inputs"]["noise_seed"] = request["seed"]
    video_inputs = graph[_find(graph, "CreateVideo")]["inputs"]
    video_inputs.update(fps=request["fps"], bit_depth=8, color_space="sRGB")
    if (width, height) != (request["width"], request["height"]):
        # H3 uses a 32px canvas; trim only the extra edge pixels for exact 1080p output.
        graph["studio_output_crop"] = {"class_type": "ImageCrop", "inputs": {
            "image": video_inputs["images"], "width": request["width"], "height": request["height"],
            "x": (width - request["width"]) // 2, "y": (height - request["height"]) // 2,
        }}
        video_inputs["images"] = ["studio_output_crop", 0]
    if image_name:
        # This is the same optional first_frame input used by the official I2V template.
        graph["studio_input"] = {"class_type": "LoadImage", "inputs": {"image": image_name}}
        inputs["first_frame"] = ["studio_input", 0]
    if end_image_name:
        graph["studio_end"] = {"class_type": "LoadImage", "inputs": {"image": end_image_name}}
        inputs["last_frame"] = ["studio_end", 0]
    if profile == "reference":
        # Replace only the official template's reference slots. Index 0 is
        # presented by the model as <Picture 1> / <Video 1>, in input order.
        for key in list(inputs):
            if key.startswith(("ref_images.", "ref_videos.", "ref_video_audios.", "ref_audios.")):
                del inputs[key]
        inputs["ref_image_size"] = "match"
        for index, filename in enumerate(expected_names):
            node_id = f"studio_ref_{index + 1}"
            graph[node_id] = {"class_type": "LoadImage", "inputs": {"image": filename}}
            inputs[f"ref_images.ref_image_{index}"] = [node_id, 0]
        if reference_video_name:
            # Core nodes at the pinned Comfy commit, using only a validated
            # local file. Frame output 0 and optional soundtrack output 1 use
            # the same suffix, as required by the core Ref2VA pairing logic.
            graph["studio_video"] = {"class_type": "LoadVideo", "inputs": {"file": reference_video_name}}
            graph["studio_frames"] = {"class_type": "GetVideoComponents", "inputs": {"video": ["studio_video", 0]}}
            inputs["ref_videos.ref_video_0"] = ["studio_frames", 0]
            if request.get("reference_video_use_audio", False):
                inputs["ref_video_audios.ref_video_audio_0"] = ["studio_frames", 1]
    if profile in {"base", "reference"}:
        # Resolve the official turbo=false branch. Unused LoRA must not be downloaded
        # or validated, and preview resolution must never silently select distillation.
        workflow = request.get("workflow", ORIGINAL)
        unet = _find(graph, "UNETLoader")
        model = [unet, 0]
        if workflow in FP8:
            graph[unet]["inputs"]["unet_name"] = FP8_MODEL
        graph[_find(graph, "BasicScheduler")]["inputs"].update(model=model, steps=4 if workflow in TURBO else 20)
        if workflow in TURBO:
            lora = _find(graph, "LoraLoaderModelOnly")
            graph[lora]["inputs"].update(model=model, lora_name=TURBO_LORA, strength_model=1.0)
            model = [lora, 0]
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
