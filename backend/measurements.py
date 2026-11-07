from __future__ import annotations

import math
import re

TIMING_FIELDS = ("startup_seconds", "generation_seconds", "other_seconds", "total_seconds")


def clean_metrics(value: object) -> dict:
    if not isinstance(value, dict):
        return {}
    result = {}
    for key in TIMING_FIELDS:
        duration = value.get(key)
        if type(duration) in {int, float} and math.isfinite(duration) and 0 <= duration <= 7 * 86400:
            result[key] = round(duration, 3)
    size = value.get("output_bytes")
    if type(size) is int and 0 <= size <= 1024**4:
        result["output_bytes"] = size
    if type(value.get("is_cold_start")) is bool:
        result["is_cold_start"] = value["is_cold_start"]
    container_id = value.get("container_id")
    if isinstance(container_id, str) and re.fullmatch(r"[0-9a-f]{32}", container_id):
        result["container_id"] = container_id
    return result
