"""Reproduce the API graph from the pinned official, flat R2V UI template.

Source: Comfy-Org/workflow_templates, commit
21d7cc4fb9afd983957f2d2d6b1d583860ccb40b,
templates/video_minimax_h3_r2v.json. That commit has no R2V benchmark export.

Links are copied from the source verbatim. Widget names follow the corresponding
core node schemas at ComfyUI 1332fabfcc507aa7c548cd5152071ed494c207e8.
UI-only upload and seed-control widgets are explicitly ignored. This conversion
does not choose a sampler, change a prompt, or create a different model pipeline.
Run this file with Python to reproduce h3_reference_api.json offline.
"""

import hashlib
import json
from pathlib import Path

SOURCE_SHA256 = "0d8dd06afee5b348063817d6eed8b212720684eb3f09062601c826eb980cefeb"
WIDGET_NAMES = {
    "SaveVideo": ("filename_prefix", "format", "codec"),
    "ResolutionSelector": ("aspect_ratio", "megapixels", "multiple"),
    "VAELoader": ("vae_name",),
    "VAEDecodeAudio": (), "VAEDecode": (),
    "KSamplerSelect": ("sampler_name",),
    "BasicScheduler": ("scheduler", "steps", "denoise"),
    "SamplerCustomAdvanced": (), "BasicGuider": (),
    "UNETLoader": ("unet_name", "weight_dtype"),
    "CLIPLoader": ("clip_name", "type", "device"),
    "RandomNoise": ("noise_seed", None),
    "CreateVideo": ("fps", "bit_depth"),
    "ComfyMathExpression": ("expression",),
    "PrimitiveFloat": ("value",),
    "MiniMaxH3ReferenceToVideo": ("prompt", "width", "height", "length", "ref_image_size"),
    "LoadImage": ("image", None),
    "PrimitiveStringMultiline": ("value",),
    "ComfySwitchNode": ("switch",),
    "PrimitiveInt": ("value", None),
    "LoraLoaderModelOnly": ("lora_name", "strength_model"),
    "PrimitiveBoolean": ("value",),
}


def export_api(raw: bytes) -> dict:
    if hashlib.sha256(raw).hexdigest() != SOURCE_SHA256:
        raise ValueError("Official R2V source hash differs")
    source = json.loads(raw)
    links = {link[0]: link for link in source["links"]}
    graph = {}
    for node in source["nodes"]:
        kind = node["type"]
        if kind == "MarkdownNote":
            continue
        names = WIDGET_NAMES[kind]
        values = node.get("widgets_values") or []
        if len(names) != len(values):
            raise ValueError(f"Unexpected {kind} widget schema")
        inputs = {name: value for name, value in zip(names, values) if name is not None}
        if kind == "SaveVideo":
            inputs["format.codec"] = inputs["codec"]
        for slot, item in enumerate(node.get("inputs", [])):
            if item.get("link") is not None:
                _, upstream, upstream_slot, target, target_slot, _ = links[item["link"]]
                if (target, target_slot) != (node["id"], slot):
                    raise ValueError("Source link target differs")
                inputs[item["name"]] = [str(upstream), upstream_slot]
        graph[str(node["id"])] = {"inputs": inputs, "class_type": kind}
    return graph


def encoded_api(raw: bytes) -> bytes:
    return (json.dumps(export_api(raw), ensure_ascii=False, indent=2) + "\n").encode("utf-8")


if __name__ == "__main__":
    folder = Path(__file__).parent
    result = encoded_api((folder / "h3_reference_source.json").read_bytes())
    (folder / "h3_reference_api.json").write_bytes(result)
    print(hashlib.sha256(result).hexdigest())
