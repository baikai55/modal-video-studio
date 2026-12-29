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
IMAGE_TEXT_ENCODER = "qwen_3_4b_z_image_abliterated_v1.safetensors"
H3_IMAGE_TEXT_ENCODER = "qwen3vl_32b_h3_ultra_uncensored_heretic_int8_convrot.safetensors"
H3_IMAGE_COMFY_COMMIT = "989d93d0d968e704c589ce0146bb18c77f6b50cc"
MAX_IMAGE_REFERENCE_IMAGES = 16
MAX_PROMPT_LENGTH = 5000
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
IMAGE_LORA_STRENGTH_LIMITS = {"min": 0, "max": 2, "step": 0.05}
IMAGE_LORAS = {
    IMAGE_WORKFLOW: {
        "z-realism": {
            "label": "写实增强", "description": "偏写实肤质与摄影光影；以 Turbo 训练，基础版效果待实测。",
            "trigger": "Realism", "default_strength": 0.6,
            "modes": (IMAGE_MODE, IMAGE_EDIT_MODE), "min_reference_images": 0,
            "repo": "suayptalha/Z-Image-Turbo-Realism-LoRA", "revision": "8dc179cb56844d4ddc6e4527c30e98347eeae971",
            "source_filename": "pytorch_lora_weights.safetensors", "filename": "z-image-realism.safetensors", "size": 85094800,
        },
        "z-hands": {
            "label": "手部优化", "description": "针对手部形态与细节的社区 LoRA，效果待实测。",
            "trigger": "", "default_strength": 0.6,
            "modes": (IMAGE_MODE, IMAGE_EDIT_MODE), "min_reference_images": 0,
            "repo": "o3oyilin/Z-Image-Hands-LoRA_V2", "revision": "1c59477091770d7dcbf61e4339df2cc54432958e",
            "source_filename": "【Z-Image】手部优化 _ 手部细节 Z-Image-Hands-LoRA_V2.safetensors",
            "filename": "z-image-hands-v2.safetensors", "size": 170127328,
        },
        "z-nsfw-master": {
            "label": "NSFW", "description": "推荐强度 0.3；0.7 时身体比例变形。",
            "trigger": "", "default_strength": 0.3,
            "modes": (IMAGE_MODE, IMAGE_EDIT_MODE), "min_reference_images": 0,
            "repo": "qqnyanddld/nsfw-z-image-lora", "revision": "0e952ed5331c093eeb3092c4bbee8f970976ed28",
            "source_filename": "lora-nsfw1.safetensors", "filename": "z-nsfw-master.safetensors", "size": 621346936,
        },
    },
    H3_IMAGE_WORKFLOW: {
        "h3-people-realism": {
            "label": "人像写实", "description": "偏近景人脸、肤质与光影；以视频训练，生图效果待实测。",
            "trigger": "r34l1sm", "default_strength": 0.7,
            "modes": (IMAGE_MODE, IMAGE_EDIT_MODE), "min_reference_images": 0,
            "repo": "fal/MiniMax-H3-Realism-People-LoRA", "revision": "039cc8579d7aa357a882d7f4111b25da4f72dccc",
            "source_filename": "h3-realism-people-t2v-i2v-r2v.safetensors", "filename": "h3-people-realism.safetensors", "size": 131229656,
        },
        "h3-pose-transfer": {
            "label": "普通姿态迁移", "description": "用于图片编辑：图1放姿势参考，图2放目标人物。",
            "trigger": "", "default_strength": 1.0,
            "modes": (IMAGE_EDIT_MODE,), "min_reference_images": 2,
            "repo": "Z4z3/Minimax-H3-Image-Pose-Transfer-Lora", "revision": "fade0973a1a8532f2a46e35e1c04e534a9cff956",
            "source_filename": "minimax-h3-image_pose-transfer_v2.safetensors", "filename": "h3-image-pose-transfer-v2.safetensors", "size": 298292984,
        },
        "h3-anatomy": {
            "label": "NSFW", "description": "全身与中景构图的私密解剖细节；推荐强度 0.7，0.5 亦可且差异细微；作者建议 16MP、8MP 为下限，2K 预设约 4MP 低于建议范围。",
            "trigger": "", "default_strength": 0.7,
            "modes": (IMAGE_MODE, IMAGE_EDIT_MODE), "min_reference_images": 0,
            "repo": "fdfsde/h3-image-lora-mirror", "revision": "eea8633fc84365edc730ef9a2c3ef425e693e20d",
            "source_filename": "h3i_female_anatomy_v2.safetensors", "filename": "h3-anatomy.safetensors", "size": 310168376,
        },
    },
}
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
    defaults = {mode: {**default_image_parameters(workflow, mode), "loras": []} for mode in sorted(IMAGE_MODES)}
    return {"defaults": defaults, "samplers": IMAGE_SAMPLERS, "schedulers": IMAGE_SCHEDULERS,
            "loras": [{"id": lora_id, **{key: value[key] for key in (
                "label", "description", "trigger", "default_strength", "modes", "min_reference_images",
            )}} for lora_id, value in IMAGE_LORAS[workflow].items()],
            "lora_strength_limits": IMAGE_LORA_STRENGTH_LIMITS,
            "limits": {name: limits for name, limits in IMAGE_PARAMETER_LIMITS.items()
                       if any(name in parameters for parameters in defaults.values())}}


def normalize_image_parameters(workflow: str, mode: str, values: object = None) -> dict:
    defaults = default_image_parameters(workflow, mode)
    if values is None:
        return defaults
    if not isinstance(values, dict):
        raise ValueError("生图参数必须是对象")
    unsupported = set(values) - defaults.keys() - {"loras"}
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
    if "loras" in parameters:
        if not isinstance(parameters["loras"], list):
            raise ValueError("LoRA 选择必须是列表")
        selected, seen = [], set()
        for selection in parameters["loras"]:
            if not isinstance(selection, dict) or set(selection) != {"id", "strength"}:
                raise ValueError("每个 LoRA 必须包含 id 和 strength")
            lora_id, strength = selection["id"], selection["strength"]
            if not isinstance(lora_id, str) or lora_id not in IMAGE_LORAS[workflow]:
                raise ValueError("该 LoRA 不适用于当前生图模型")
            if mode not in IMAGE_LORAS[workflow][lora_id]["modes"]:
                raise ValueError("该 LoRA 不支持当前生成方式")
            if lora_id in seen:
                raise ValueError("不能重复选择同一个 LoRA")
            if type(strength) not in (int, float) or not IMAGE_LORA_STRENGTH_LIMITS["min"] <= strength <= IMAGE_LORA_STRENGTH_LIMITS["max"]:
                raise ValueError("LoRA 强度必须是 0–2 之间的数字")
            selected.append({"id": lora_id, "strength": float(strength)})
            seen.add(lora_id)
        parameters["loras"] = selected
    return parameters


def validate_image_lora_references(workflow: str, parameters: dict, reference_count: int) -> None:
    for selection in parameters.get("loras", []):
        lora = IMAGE_LORAS[workflow][selection["id"]]
        if reference_count < lora["min_reference_images"]:
            raise ValueError(f"{lora['label']}需要至少 {lora['min_reference_images']} 张参考图")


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
    if not isinstance(payload["prompt"], str) or not payload["prompt"].strip() or len(payload["prompt"]) > MAX_PROMPT_LENGTH:
        raise ValueError(f"提示词需要 1–{MAX_PROMPT_LENGTH} 个字符")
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
        validate_image_lora_references(workflow, request["image_parameters"], len(references))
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
            "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": H3_IMAGE_TEXT_ENCODER, "type": "minimax", "device": "default"}},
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
        add_image_loras(graph, request["workflow"], parameters.get("loras", []))
        return graph
    graph = {
        "model": {"class_type": "UNETLoader", "inputs": {"unet_name": "z_image_bf16.safetensors", "weight_dtype": "default"}},
        "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": IMAGE_TEXT_ENCODER, "type": "lumina2", "device": "default"}},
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
    add_image_loras(graph, request["workflow"], parameters.get("loras", []))
    return graph


def add_image_loras(graph: dict, workflow: str, selections: list[dict]) -> None:
    model = ["model", 0]
    for index, selection in enumerate(selections):
        node_id = f"lora_{index + 1}"
        graph[node_id] = {"class_type": "LoraLoaderModelOnly", "inputs": {
            "model": model, "lora_name": IMAGE_LORAS[workflow][selection["id"]]["filename"],
            "strength_model": selection["strength"],
        }}
        model = [node_id, 0]
    target = "sampler" if workflow == H3_IMAGE_WORKFLOW else "sampling"
    graph[target]["inputs"]["model"] = model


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
