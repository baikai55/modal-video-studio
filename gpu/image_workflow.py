"""Z-Image BF16 text-to-image graph using the existing pinned ComfyUI runtime.

Uses the official Comfy-Org image_z_image template's core nodes, shift 3,
res_multistep/simple sampler and CFG 4. Thirty steps are within the model's
documented 28–50 range. User prompts are passed through unchanged.
"""

from __future__ import annotations

from pathlib import Path
import re

IMAGE_MODE = "text-image"
IMAGE_WORKFLOW = "z-image"
IMAGE_MODEL = "Z-Image"
IMAGE_PRESETS = (
    {"id": "image-square", "label": "方形", "width": 1024, "height": 1024,
     "num_frames": 1, "fps": 1, "description": "1024 × 1024"},
    {"id": "image-portrait", "label": "竖屏人像", "width": 768, "height": 1344,
     "num_frames": 1, "fps": 1, "description": "768 × 1344"},
    {"id": "image-landscape", "label": "横屏", "width": 1344, "height": 768,
     "num_frames": 1, "fps": 1, "description": "1344 × 768"},
)
IMAGE_STEPS = 30
IMAGE_CFG = 4.0
IMAGE_SHIFT = 3.0
IMAGE_JOB_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}\Z")


def validate_image_payload(payload: object) -> dict:
    required = {"job_id", "prompt", "width", "height", "seed", "mode", "workflow"}
    if not isinstance(payload, dict) or not required.issubset(payload) or set(payload) - required - {"gpu"}:
        raise ValueError("生图参数缺失或包含不支持的字段")
    if payload["mode"] != IMAGE_MODE or payload["workflow"] != IMAGE_WORKFLOW:
        raise ValueError("生图模式需要 Z-Image 工作流")
    if not isinstance(payload["job_id"], str) or not IMAGE_JOB_ID.fullmatch(payload["job_id"]):
        raise ValueError("任务编号无效")
    if not isinstance(payload["prompt"], str) or not payload["prompt"].strip() or len(payload["prompt"]) > 2000:
        raise ValueError("提示词需要 1–2000 个字符")
    if any(type(payload[name]) is not int for name in ("width", "height", "seed")):
        raise ValueError("尺寸和种子必须是整数")
    if (payload["width"], payload["height"]) not in {(p["width"], p["height"]) for p in IMAGE_PRESETS}:
        raise ValueError("生图尺寸不支持")
    if not 0 <= payload["seed"] <= 2**32 - 1:
        raise ValueError("种子超出允许范围")
    if "gpu" in payload and payload["gpu"] not in {"L40S", "H100"}:
        raise ValueError("生图显卡无效")
    return dict(payload)


def build_image_workflow(payload: dict) -> dict:
    request = validate_image_payload(payload)
    return {
        "model": {"class_type": "UNETLoader", "inputs": {"unet_name": "z_image_bf16.safetensors", "weight_dtype": "default"}},
        "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen_3_4b.safetensors", "type": "lumina2", "device": "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": "ae.safetensors"}},
        "positive": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": request["prompt"]}},
        "negative": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": ""}},
        "latent": {"class_type": "EmptySD3LatentImage", "inputs": {"width": request["width"], "height": request["height"], "batch_size": 1}},
        "sampling": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["model", 0], "shift": IMAGE_SHIFT}},
        "sampler": {"class_type": "KSampler", "inputs": {
            "model": ["sampling", 0], "positive": ["positive", 0], "negative": ["negative", 0],
            "latent_image": ["latent", 0], "seed": request["seed"], "steps": IMAGE_STEPS,
            "cfg": IMAGE_CFG, "sampler_name": "res_multistep", "scheduler": "simple", "denoise": 1.0,
        }},
        "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["sampler", 0], "vae": ["vae", 0]}},
        "save": {"class_type": "SaveImage", "inputs": {"images": ["decode", 0], "filename_prefix": f"studio/{request['job_id']}"}},
    }


def find_image_output(history: dict, prompt_id: str, output_root: Path, job_id: str) -> Path:
    entry = history.get(prompt_id, {})
    status = entry.get("status", {})
    if status.get("status_str") == "error":
        for kind, value in status.get("messages", []):
            if kind == "execution_error":
                raise RuntimeError(f"ComfyUI 节点 {value.get('node_type', '未知')} 执行失败（{value.get('exception_type', '运行错误')}）")
        raise RuntimeError("ComfyUI 生图失败")
    if not status.get("completed"):
        raise LookupError("任务尚未完成")
    root = output_root.resolve()
    candidates = set()
    for output in entry.get("outputs", {}).values():
        for file in output.get("images", []):
            filename, subfolder = file.get("filename", ""), file.get("subfolder", "")
            if not isinstance(filename, str) or not isinstance(subfolder, str):
                raise RuntimeError("图片输出路径格式无效")
            if file.get("type") != "output" or not filename.endswith(".png"):
                continue
            if "/" in filename or "\\" in filename or not filename.startswith(f"{job_id}_"):
                raise RuntimeError("图片输出不属于当前任务")
            path = (root / subfolder / filename).resolve()
            if not path.is_relative_to(root) or not path.is_file():
                raise RuntimeError("图片输出路径无效")
            candidates.add(path)
    if len(candidates) != 1:
        raise RuntimeError("生成完成但未找到唯一 PNG 文件")
    return candidates.pop()
