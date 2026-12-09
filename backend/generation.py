from __future__ import annotations

import json
import re
from typing import Literal

from gpu.image_workflow import IMAGE_MODE, IMAGE_EDIT_MODE, IMAGE_MODES, IMAGE_MODEL, H3_IMAGE_MODEL, H3_IMAGE_WORKFLOW, MAX_IMAGE_REFERENCE_IMAGES

GenerationMode = Literal["text", "image", "keyframes", "reference", "motion", "edit", "text-image", "image-edit"]
REFERENCE_MODES = {"reference", "motion", "edit"}
MODES = {"text", "image", "keyframes", *IMAGE_MODES, *REFERENCE_MODES}
MAX_REFERENCE_IMAGES = 4
UPLOAD_ID = re.compile(r"^[a-f0-9]{32}$")
MIN_DURATION_SECONDS = 5
MAX_DURATION_SECONDS = 15
DEFAULT_DURATION_SECONDS = 5
VIDEO_FPS = 24
FRAME_INTERVAL = 17
FRAME_OFFSET = 5


def frames_for_duration(seconds: int) -> int:
    requested = seconds * VIDEO_FPS
    return requested + (FRAME_OFFSET - requested) % FRAME_INTERVAL


def model_for_mode(mode: str, workflow: str = "original") -> str:
    if mode in IMAGE_MODES:
        return H3_IMAGE_MODEL if workflow == H3_IMAGE_WORKFLOW else IMAGE_MODEL
    return "MiniMax H3 Ref2VA" if mode in REFERENCE_MODES else "MiniMax H3 FL2VA"


def reference_ids(row: dict) -> list[str]:
    value = row.get("reference_image_ids") or []
    return json.loads(value) if isinstance(value, str) else list(value)


def selected_uploads(row: dict) -> list[tuple[str, str]]:
    selected = [(row[key], "image") for key in ("input_id", "end_input_id") if row.get(key)]
    selected.extend((value, "image") for value in reference_ids(row))
    if row.get("reference_video_id"):
        selected.append((row["reference_video_id"], "video"))
    return selected


def validate_selection(mode: str, input_id: str | None, end_input_id: str | None,
                       references: list[str], video_id: str | None, *, workflow: str = "original") -> None:
    ids = [value for value in [input_id, end_input_id, *references, video_id] if value is not None]
    if any(not isinstance(value, str) or not UPLOAD_ID.fullmatch(value) for value in ids):
        raise ValueError("素材编号无效")
    if len(ids) != len(set(ids)):
        raise ValueError("同一任务不能重复选择相同素材")
    reference_limit = (1 if workflow == "z-image" else MAX_IMAGE_REFERENCE_IMAGES) if mode == IMAGE_EDIT_MODE else MAX_REFERENCE_IMAGES
    if mode not in MODES or len(references) > reference_limit:
        raise ValueError("生成方式或参考图片数量无效")
    if mode in {"text", IMAGE_MODE}:
        valid = not ids
    elif mode == IMAGE_EDIT_MODE:
        valid = not input_id and not end_input_id and not video_id and 1 <= len(references) <= reference_limit
    elif mode == "image":
        valid = bool(input_id) and not end_input_id and not references and not video_id
    elif mode == "keyframes":
        valid = bool(input_id and end_input_id) and not references and not video_id
    else:
        valid = not input_id and not end_input_id and 1 <= len(references) <= MAX_REFERENCE_IMAGES
        if mode in {"motion", "edit"}:
            valid = valid and bool(video_id)
    if not valid:
        raise ValueError("素材与生成方式不匹配，请检查首尾图片、参考图片和参考视频")
