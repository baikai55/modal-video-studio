"""Pinned ComfyUI image graphs; user prompts pass through unchanged."""

from __future__ import annotations

from pathlib import Path
import math
import re

IMAGE_MODE = "text-image"
IMAGE_EDIT_MODE = "image-edit"
IMAGE_MODES = {IMAGE_MODE, IMAGE_EDIT_MODE}
IMAGE_WORKFLOW = "z-image"
H3_IMAGE_WORKFLOW = "h3-image"
IMAGE_WORKFLOWS = {IMAGE_WORKFLOW, H3_IMAGE_WORKFLOW}
IMAGE_MODEL = "Z-Image"
H3_IMAGE_MODEL = "MiniMax H3-Image"
H3_IMAGE_COMFY_COMMIT = "989d93d0d968e704c589ce0146bb18c77f6b50cc"
MAX_IMAGE_REFERENCE_IMAGES = 16
IMAGE_PRESETS = tuple(
    {"id": preset_id, "label": label, "width": width, "height": height,
     "num_frames": 1, "fps": 1, "description": description}
    for preset_id, label, width, height, description in (
        ("image-square", "方形", 1024, 1024, "1024 × 1024"),
        ("image-portrait", "竖屏人像", 768, 1344, "768 × 1344"),
        ("image-landscape", "横屏", 1344, 768, "1344 × 768"),
        ("image-square-hd", "方形 · 1536", 1536, 1536, "更多细节，生成耗时增加。"),
        ("image-square-2k", "方形 · 2K", 2048, 2048, "更多细节，生成耗时增加。"),
        ("image-portrait-2k", "竖屏 · 2K", 1152, 2048, "适合竖屏人像和壁纸。"),
        ("image-landscape-2k", "横屏 · 2K", 2048, 1152, "适合横屏场景和壁纸。"),
        ("image-landscape-4-3", "横屏 · 4:3", 1152, 864, "4:3 构图。"),
        ("image-portrait-3-4", "竖屏 · 3:4", 864, 1152, "3:4 构图。"),
        ("image-landscape-3-2", "横屏 · 3:2", 1248, 832, "3:2 摄影构图。"),
        ("image-portrait-2-3", "竖屏 · 2:3", 832, 1248, "2:3 摄影构图。"),
    )
)
H3_IMAGE_PRESETS = tuple(
    {"id": preset_id, "label": label, "width": width, "height": height,
     "num_frames": 1, "fps": 1, "description": "约 16 MP，原生生成；耗时、显存和费用增加。" if "4k" in preset_id else "约 4 MP，适合先试提示词和编辑效果。"}
    for preset_id, label, width, height in (
        ("h3-image-square", "方形 · 2K", 2048, 2048),
        ("h3-image-portrait", "竖屏 · 2K", 1536, 2720),
        ("h3-image-landscape", "横屏 · 2K", 2720, 1536),
        ("h3-image-square-4k", "方形 · 4K", 4096, 4096),
        ("h3-image-portrait-4k", "竖屏 · 4K", 3072, 5472),
        ("h3-image-landscape-4k", "横屏 · 4K", 5472, 3072),
        ("h3-image-landscape-4-3", "横屏 · 4:3", 2304, 1728),
        ("h3-image-portrait-3-4", "竖屏 · 3:4", 1728, 2304),
        ("h3-image-landscape-3-2", "横屏 · 3:2", 2496, 1664),
        ("h3-image-portrait-2-3", "竖屏 · 2:3", 1664, 2496),
        ("h3-image-landscape-21-9", "横屏 · 21:9", 3136, 1344),
    )
)
IMAGE_STEPS = 30
IMAGE_CFG = 4.0
IMAGE_SHIFT = 3.0
H3_IMAGE_STEPS = 6
H3_IMAGE_CFG = 1.0
IMAGE_JOB_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}\Z")
MAX_ENCODED_IMAGE_LENGTH = 4 * ((10 * 1024 * 1024 + 2) // 3)
Z_IMAGE_EDIT_DENOISE = 0.55
IMAGE_PARAMETER_LIMITS = {
    "steps": {"min": 1, "max": 100, "step": 1},
    "cfg": {"min": 0, "max": 100, "step": 0.1},
    "shift": {"min": 0, "max": 100, "step": 0.1},
    "denoise": {"min": 0, "max": 1, "step": 0.05},
}
# Stock choices are identical in the two pinned ComfyUI versions.
IMAGE_SAMPLERS = (
    "euler", "euler_cfg_pp", "euler_ancestral", "euler_ancestral_cfg_pp", "heun", "heunpp2",
    "exp_heun_2_x0", "exp_heun_2_x0_sde", "dpm_2", "dpm_2_ancestral", "lms", "dpm_fast",
    "dpm_adaptive", "dpmpp_2s_ancestral", "dpmpp_2s_ancestral_cfg_pp", "dpmpp_sde", "dpmpp_sde_gpu",
    "dpmpp_2m", "dpmpp_2m_cfg_pp", "dpmpp_2m_sde", "dpmpp_2m_sde_gpu", "dpmpp_2m_sde_heun",
    "dpmpp_2m_sde_heun_gpu", "dpmpp_3m_sde", "dpmpp_3m_sde_gpu", "ddpm", "lcm", "ipndm", "ipndm_v",
    "deis", "cfgpp_ud10_ab", "res_multistep", "res_multistep_cfg_pp", "res_multistep_ancestral",
    "res_multistep_ancestral_cfg_pp", "gradient_estimation", "gradient_estimation_cfg_pp", "er_sde",
    "seeds_2", "seeds_3", "sa_solver", "sa_solver_pece", "ddim", "uni_pc", "uni_pc_bh2",
)
IMAGE_SCHEDULERS = ("simple", "sgm_uniform", "karras", "exponential", "ddim_uniform", "beta", "normal", "linear_quadratic", "kl_optimal")
IMAGE_MIN_PIXELS = 512 * 512
IMAGE_MAX_SIDE = 8192
IMAGE_MAX_RATIO = 3
IMAGE_RATIO_SIZES = {
    "1K": {"1:1": (1024, 1024), "3:2": (1536, 1024), "2:3": (1024, 1536),
           "16:9": (1280, 720), "9:16": (720, 1280), "4:3": (1024, 768), "3:4": (768, 1024), "21:9": (1920, 816)},
    "2K": {"1:1": (2048, 2048), "3:2": (2160, 1440), "2:3": (1440, 2160),
           "16:9": (2560, 1440), "9:16": (1440, 2560), "4:3": (2048, 1536), "3:4": (1536, 2048), "21:9": (3120, 1344)},
    "4K": {"1:1": (2880, 2880), "3:2": (3456, 2304), "2:3": (2304, 3456),
           "16:9": (3840, 2160), "9:16": (2160, 3840), "4:3": (3200, 2400), "3:4": (2400, 3200), "21:9": (3840, 1648)},
}


def default_image_parameters(workflow: str, mode: str) -> dict:
    if workflow not in IMAGE_WORKFLOWS or mode not in IMAGE_MODES:
        raise ValueError("生图模式或工作流无效")
    if workflow == H3_IMAGE_WORKFLOW:
        return {"steps": H3_IMAGE_STEPS, "cfg": H3_IMAGE_CFG, "sampler_name": "euler", "scheduler": "simple"}
    parameters = {"steps": IMAGE_STEPS, "cfg": IMAGE_CFG, "sampler_name": "res_multistep",
                  "scheduler": "simple", "shift": IMAGE_SHIFT, "negative_prompt": ""}
    if mode == IMAGE_EDIT_MODE:
        parameters["denoise"] = Z_IMAGE_EDIT_DENOISE
    return parameters


def image_parameter_options(workflow: str) -> dict:
    defaults = {mode: default_image_parameters(workflow, mode) for mode in sorted(IMAGE_MODES)}
    return {"defaults": defaults, "samplers": IMAGE_SAMPLERS, "schedulers": IMAGE_SCHEDULERS,
            "limits": {name: limits for name, limits in IMAGE_PARAMETER_LIMITS.items()
                       if any(name in parameters for parameters in defaults.values())}}


def normalize_image_parameters(workflow: str, mode: str, values: object = None) -> dict:
    defaults = default_image_parameters(workflow, mode)
    if values is None:
        return defaults
    if not isinstance(values, dict):
        raise ValueError("生图参数必须是对象")
    unsupported = set(values) - defaults.keys()
    if unsupported:
        raise ValueError("当前模型或模式不支持这些生图参数：" + ", ".join(sorted(map(str, unsupported))))
    parameters = {**defaults, **values}
    for name, limits in IMAGE_PARAMETER_LIMITS.items():
        if name not in parameters:
            continue
        value = parameters[name]
        if (type(value) not in (int, float) or name == "steps" and type(value) is not int
                or not limits["min"] <= value <= limits["max"]):
            raise ValueError(f"生图参数 {name} 必须是 {limits['min']}–{limits['max']} 之间的{'整数' if name == 'steps' else '数字'}")
        if name != "steps":
            parameters[name] = float(value)
    for name, options in (("sampler_name", IMAGE_SAMPLERS), ("scheduler", IMAGE_SCHEDULERS)):
        if not isinstance(parameters[name], str) or parameters[name] not in options:
            raise ValueError(f"生图参数 {name} 无效，请选择可用项")
    if "negative_prompt" in parameters and (not isinstance(parameters["negative_prompt"], str)
                                              or len(parameters["negative_prompt"]) > 2000):
        raise ValueError("负面提示词必须是最多 2000 字符的文本")
    return parameters


def image_size_options(workflow: str) -> dict:
    if workflow not in IMAGE_WORKFLOWS:
        raise ValueError("生图工作流无效")
    alignment = 16 if workflow == IMAGE_WORKFLOW else 32
    levels = ["1K", "2K"] if workflow == IMAGE_WORKFLOW else ["1K", "2K", "4K"]
    return {"alignment": alignment, "min_pixels": IMAGE_MIN_PIXELS,
            "max_pixels": 2048 * 2048 if workflow == IMAGE_WORKFLOW else 5472 * 3072,
            "max_side": IMAGE_MAX_SIDE, "max_ratio": IMAGE_MAX_RATIO,
            "default_size": 1024 if workflow == IMAGE_WORKFLOW else 2048,
            "levels": levels, "ratios": list(IMAGE_RATIO_SIZES["1K"]),
            "sizes": {level: {ratio: {"width": math.floor(width / alignment + 0.5) * alignment,
                                     "height": math.floor(height / alignment + 0.5) * alignment}
                               for ratio, (width, height) in IMAGE_RATIO_SIZES[level].items()} for level in levels}}


def validate_image_size(workflow: str, width: int, height: int) -> None:
    options = image_size_options(workflow)
    if any(type(side) is not int or not options["alignment"] <= side <= options["max_side"]
           or side % options["alignment"] for side in (width, height)):
        raise ValueError(f"图片宽高必须是 {options['alignment']} 的倍数，且不超过 {options['max_side']} 像素")
    if max(width, height) > IMAGE_MAX_RATIO * min(width, height):
        raise ValueError("图片宽高比不能超过 3:1，请重新选择尺寸")
    if not options["min_pixels"] <= width * height <= options["max_pixels"]:
        raise ValueError(f"图片总像素需在 {options['min_pixels']:,}–{options['max_pixels']:,} 之间")


def auto_image_size(workflow: str, source: tuple[int, int] | None = None) -> tuple[int, int]:
    options = image_size_options(workflow)
    if source is None:
        return options["default_size"], options["default_size"]
    width, height = source
    if workflow == H3_IMAGE_WORKFLOW:
        short_edge = min(width, height)
        scale = min(max(short_edge, 1024), 2048) / short_edge
        size = tuple(math.floor(side * scale / options["alignment"] + 0.5) * options["alignment"] for side in source)
    else:
        scale = min(1.0, math.sqrt(options["max_pixels"] / (width * height)))
        size = tuple(math.floor(side * scale / options["alignment"]) * options["alignment"] for side in source)
    validate_image_size(workflow, *size)
    return size


def image_presets(workflow: str) -> tuple[dict, ...]:
    if workflow == IMAGE_WORKFLOW:
        return IMAGE_PRESETS
    if workflow == H3_IMAGE_WORKFLOW:
        return H3_IMAGE_PRESETS
    raise ValueError("生图工作流无效")


def validate_image_payload(payload: object) -> dict:
    required = {"job_id", "prompt", "width", "height", "seed", "mode", "workflow"}
    if not isinstance(payload, dict) or not required.issubset(payload) or set(payload) - required - {"gpu", "reference_images_base64", "image_parameters"}:
        raise ValueError("生图参数缺失或包含不支持的字段")
    mode, workflow = payload["mode"], payload["workflow"]
    if not isinstance(mode, str) or not isinstance(workflow, str) or mode not in IMAGE_MODES or workflow not in IMAGE_WORKFLOWS:
        raise ValueError("生图模式或工作流无效")
    references = payload.get("reference_images_base64", [])
    reference_limit = 1 if workflow == IMAGE_WORKFLOW else MAX_IMAGE_REFERENCE_IMAGES
    if not isinstance(references, list) or len(references) > reference_limit:
        raise ValueError(f"该图片工作流最多支持 {reference_limit} 张参考图")
    if (mode == IMAGE_EDIT_MODE) != bool(references):
        raise ValueError("文生图不能带入参考图，图片编辑需要至少一张参考图")
    if any(not isinstance(value, str) or not value or len(value) > MAX_ENCODED_IMAGE_LENGTH for value in references):
        raise ValueError("参考图片内容无效或超过大小限制")
    if not isinstance(payload["job_id"], str) or not IMAGE_JOB_ID.fullmatch(payload["job_id"]):
        raise ValueError("任务编号无效")
    if not isinstance(payload["prompt"], str) or not payload["prompt"].strip() or len(payload["prompt"]) > 2000:
        raise ValueError("提示词需要 1–2000 个字符")
    if any(type(payload[name]) is not int for name in ("width", "height", "seed")):
        raise ValueError("尺寸和种子必须是整数")
    validate_image_size(workflow, payload["width"], payload["height"])
    if not 0 <= payload["seed"] <= 2**32 - 1:
        raise ValueError("种子超出允许范围")
    if "gpu" in payload and payload["gpu"] not in {"L40S", "H100"}:
        raise ValueError("生图显卡无效")
    if workflow == H3_IMAGE_WORKFLOW and payload.get("gpu") != "H100":
        raise ValueError("H3-Image 需要 H100 显卡")
    request = dict(payload)
    if "image_parameters" in request:
        request["image_parameters"] = normalize_image_parameters(workflow, mode, request["image_parameters"])
    return request


def build_image_workflow(payload: dict, reference_image_names: list[str] | None = None) -> dict:
    request = validate_image_payload(payload)
    parameters = request["image_parameters"] if "image_parameters" in request else default_image_parameters(request["workflow"], request["mode"])
    names = reference_image_names or []
    expected_names = [f"{request['job_id']}-ref-{index + 1}.png" for index in range(len(request.get("reference_images_base64", [])))]
    if names != expected_names:
        raise ValueError("图片编辑的参考图文件与任务不匹配")
    if request["workflow"] == H3_IMAGE_WORKFLOW:
        graph = {
            "model": {"class_type": "UNETLoader", "inputs": {"unet_name": "minimax_h3_image_pruned_int8_convrot.safetensors", "weight_dtype": "default"}},
            "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors", "type": "minimax", "device": "default"}},
            "vae": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_image_vae_fp16.safetensors"}},
            "conditioning": {"class_type": "MiniMaxH3ImageConditioning", "inputs": {
                "clip": ["clip", 0], "vae": ["vae", 0], "prompt": request["prompt"],
                "width": request["width"], "height": request["height"],
                **{f"images.image_{index + 1}": [f"reference_{index + 1}", 0] for index in range(len(names))},
            }},
            "negative": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["conditioning", 0]}},
            "sampler": {"class_type": "KSampler", "inputs": {
                "model": ["model", 0], "positive": ["conditioning", 0], "negative": ["negative", 0],
                "latent_image": ["conditioning", 1], "seed": request["seed"], "steps": parameters["steps"],
                "cfg": parameters["cfg"], "sampler_name": parameters["sampler_name"], "scheduler": parameters["scheduler"], "denoise": 1.0,
            }},
            "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["sampler", 0], "vae": ["vae", 0]}},
            "save": {"class_type": "SaveImage", "inputs": {"images": ["decode", 0], "filename_prefix": f"studio/{request['job_id']}"}},
        }
        graph.update({f"reference_{index + 1}": {"class_type": "LoadImage", "inputs": {"image": name}}
                      for index, name in enumerate(names)})
        return graph
    graph = {
        "model": {"class_type": "UNETLoader", "inputs": {"unet_name": "z_image_bf16.safetensors", "weight_dtype": "default"}},
        "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen_3_4b.safetensors", "type": "lumina2", "device": "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": "ae.safetensors"}},
        "positive": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": request["prompt"]}},
        "negative": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": parameters["negative_prompt"]}},
        "latent": {"class_type": "EmptySD3LatentImage", "inputs": {"width": request["width"], "height": request["height"], "batch_size": 1}},
        "sampling": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["model", 0], "shift": parameters["shift"]}},
        "sampler": {"class_type": "KSampler", "inputs": {
            "model": ["sampling", 0], "positive": ["positive", 0], "negative": ["negative", 0],
            "latent_image": ["latent", 0], "seed": request["seed"], "steps": parameters["steps"],
            "cfg": parameters["cfg"], "sampler_name": parameters["sampler_name"], "scheduler": parameters["scheduler"], "denoise": 1.0,
        }},
        "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["sampler", 0], "vae": ["vae", 0]}},
        "save": {"class_type": "SaveImage", "inputs": {"images": ["decode", 0], "filename_prefix": f"studio/{request['job_id']}"}},
    }
    if request["mode"] == IMAGE_EDIT_MODE:
        graph["reference"] = {"class_type": "LoadImage", "inputs": {"image": names[0]}}
        graph["resize"] = {"class_type": "ImageScale", "inputs": {"image": ["reference", 0], "upscale_method": "bicubic",
                            "width": request["width"], "height": request["height"], "crop": "center"}}
        graph["latent"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["resize", 0], "vae": ["vae", 0]}}
        graph["sampler"]["inputs"]["denoise"] = parameters["denoise"]
    return graph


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
