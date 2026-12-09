"""Workflows exposed by the studio and consumed by the GPU worker."""

from gpu.image_workflow import IMAGE_MODE, IMAGE_MODES, IMAGE_WORKFLOW, IMAGE_WORKFLOWS

ORIGINAL = "original"
REFERENCE_MODES = {"reference", "motion", "edit"}
ALL_MODES = ["text", "image", "keyframes", "reference", "motion", "edit"]
WORKFLOWS = {
    ORIGINAL: "INT8 · 20 步 · PyTorch",
    "sage-int8": "INT8 · 20 步 · SageAttention",
    "sage-fp8": "FP8 · 20 步 · SageAttention",
    "turbo-int8": "INT8 · 四步 Turbo · SageAttention",
    "turbo-fp8": "FP8 · 四步 Turbo · SageAttention",
    "z-image": "Z-Image · BF16 · 30 步",
    "h3-image": "MiniMax H3-Image · INT8 · 6 步",
}
TURBO = {"turbo-int8", "turbo-fp8"}
FP8 = {"sage-fp8", "turbo-fp8"}
REFERENCE_WORKFLOWS = TURBO | FP8


def validate_workflow(workflow: str, mode: str) -> None:
    if not isinstance(workflow, str) or workflow not in WORKFLOWS:
        raise ValueError("工作流无效")
    if (workflow in IMAGE_WORKFLOWS) != (mode in IMAGE_MODES):
        raise ValueError("生图和视频需要选择各自的工作流")
    if workflow == IMAGE_WORKFLOW and mode != IMAGE_MODE:
        raise ValueError("Z-Image 只支持文生图，图片编辑请选择 H3-Image")
    if workflow in REFERENCE_WORKFLOWS and mode not in REFERENCE_MODES:
        raise ValueError("该工作流需要图片参考、动作迁移或视频编辑模式")
