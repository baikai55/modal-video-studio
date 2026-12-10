"""Download public checkpoints on a CPU function, never during GPU startup."""

from __future__ import annotations

import json
import os
import struct
from pathlib import Path

from gpu.workflow import COMFY_COMMIT, FP8_MODEL, TURBO_LORA, model_files
from gpu.options import FP8, TURBO
from gpu.image_workflow import (
    IMAGE_WORKFLOW, H3_IMAGE_WORKFLOW, IMAGE_MODEL, H3_IMAGE_MODEL,
    IMAGE_TEXT_ENCODER, H3_IMAGE_TEXT_ENCODER,
    IMAGE_LORAS,
)

MANIFEST = "model-manifest.json"
IMAGE_REVISION = "94d47a468ec820d29a5dc09d4642539d76d49542"
IMAGE_ENCODER_REVISION = "f3b6fc678771ca5a983c9dd4d5946f666c14c467"
# Repository, revision, source filename, local filename, size.
IMAGE_FILES = (
    ("Comfy-Org/z_image", IMAGE_REVISION, "split_files/diffusion_models/z_image_bf16.safetensors",
     "diffusion_models/z_image_bf16.safetensors", 12309866400),
    ("BennyDaBall/Qwen3-4b-Z-Image-Turbo-AbliteratedV1", IMAGE_ENCODER_REVISION, "model.safetensors",
     f"text_encoders/{IMAGE_TEXT_ENCODER}", 8044982080),
    ("Comfy-Org/z_image", IMAGE_REVISION, "split_files/vae/ae.safetensors",
     "vae/ae.safetensors", 335304388),
)
H3_IMAGE_REVISION = "bacff39403ac8e4a4cb6e34d5a130455b3da3bf2"
H3_IMAGE_ENCODER_REVISION = "e8967f6a39ea5b4939a1aff81be3e8706490c0e8"
H3_IMAGE_FILES = (
    ("Comfy-Org/MiniMax-H3-Image", H3_IMAGE_REVISION, "diffusion_models/minimax_h3_image_pruned_int8_convrot.safetensors",
     "diffusion_models/minimax_h3_image_pruned_int8_convrot.safetensors", 20979314802),
    ("ethanfel/Qwen3-VL-32B-Ultra-Heretic-H3-ComfyUI-INT8-ConvRot", H3_IMAGE_ENCODER_REVISION, H3_IMAGE_TEXT_ENCODER,
     f"text_encoders/{H3_IMAGE_TEXT_ENCODER}", 26363476151),
    ("Comfy-Org/MiniMax-H3-Image", H3_IMAGE_REVISION, "vae/minimax_h3_image_vae_fp16.safetensors",
     "vae/minimax_h3_image_vae_fp16.safetensors", 1168505312),
)
ACCELERATED_FILES = (
    (FP8, "Comfy-Org/MiniMax-H3", "54472221d27c695fca9621b0c3ed52f06c4af707",
     "diffusion_models/" + FP8_MODEL, "", 20958205608),
    (TURBO, "lightx2v/Minimax-h3-Turbo", "30f485ed874aa44c8183348ad361c5eabad318da",
     TURBO_LORA, "loras", 1956193000),
)


def accelerated_weights(root: Path, workflow: str | None = None, *, prepare: bool = False) -> None:
    for variants, repo, revision, filename, folder, size in ACCELERATED_FILES:
        if workflow is not None and workflow not in variants:
            continue
        directory = root / "models" / folder
        path = directory / filename
        if prepare and not path.is_file():
            from huggingface_hub import hf_hub_download
            hf_hub_download(repo, filename, revision=revision, local_dir=directory)
        validate_safetensors(path, size)


def validate_safetensors(path: Path, expected_size: int) -> None:
    if type(expected_size) is not int or expected_size < 10 or not path.is_file() or path.stat().st_size != expected_size:
        raise RuntimeError(f"模型文件大小不符：{path.name}")
    with path.open("rb") as stream:
        header_length = struct.unpack("<Q", stream.read(8))[0]
        if not 2 <= header_length <= min(100 * 1024 * 1024, expected_size - 8):
            raise RuntimeError(f"模型文件头无效：{path.name}")
        header = json.loads(stream.read(header_length))
    end = expected_size - 8 - header_length
    tensors = [v for k, v in header.items() if k != "__metadata__"]
    if not tensors or max(t["data_offsets"][1] for t in tensors) != end:
        raise RuntimeError(f"模型数据区长度不符：{path.name}")


def image_weights(root: Path, workflow: str = IMAGE_WORKFLOW, *, prepare: bool = False, lora_ids: list[str] | tuple[str, ...] = ()) -> dict:
    if workflow == IMAGE_WORKFLOW:
        selected, model = IMAGE_FILES, IMAGE_MODEL
    elif workflow == H3_IMAGE_WORKFLOW:
        selected, model = H3_IMAGE_FILES, H3_IMAGE_MODEL
    else:
        raise ValueError("生图工作流无效")
    selected = list(selected)
    for lora_id in lora_ids:
        if lora_id not in IMAGE_LORAS[workflow]:
            raise ValueError("该 LoRA 不适用于当前生图模型")
        lora = IMAGE_LORAS[workflow][lora_id]
        selected.append((lora["repo"], lora["revision"], lora["source_filename"], f"loras/{lora['filename']}", lora["size"]))
    files = []
    for repo, revision, source_filename, filename, size in selected:
        target = root / "models" / filename
        if prepare and not target.is_file():
            from huggingface_hub import hf_hub_download
            downloaded = Path(hf_hub_download(
                repo, source_filename,
                revision=revision, local_dir=root / workflow,
            ))
            target.parent.mkdir(parents=True, exist_ok=True)
            downloaded.replace(target)
        validate_safetensors(target, size)
        files.append({"filename": filename, "repo": repo, "revision": revision,
                      "source_filename": source_filename, "size": size})
    return {"ready": True, "model": model, "files": files}


def prepare_model_cache(root: Path, include_fast: bool = False, refresh: bool = False, include_reference: bool = False) -> dict:
    from huggingface_hub import HfApi, hf_hub_download

    root.mkdir(parents=True, exist_ok=True)
    manifest_path = root / MANIFEST
    previous = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    previous_files = previous.get("files", {})
    manifest = {"schema": 1, "comfy_commit": COMFY_COMMIT, "files": dict(previous_files)}
    selected = dict.fromkeys((
        *model_files("base"),
        *(model_files("fast") if include_fast else ()),
        *(model_files("reference") if include_reference else ()),
    ))
    api = HfApi(token=os.environ.get("HF_TOKEN") or False)
    repos = {}
    for repo, filename in selected:
        if repo not in repos:
            revisions = {v["revision"] for v in previous_files.values() if v.get("repo") == repo}
            if len(revisions) > 1 and not refresh:
                raise RuntimeError("同一模型仓库的缓存 revision 不一致；不能混用参考模型")
            pinned = next(iter(revisions), "main")
            info = api.model_info(repo, revision="main" if refresh else pinned, files_metadata=True)
            repos[repo] = info
        info = repos[repo]
        siblings = {item.rfilename: item for item in info.siblings}
        if filename not in siblings or not siblings[filename].size:
            raise RuntimeError(f"官方模型仓库缺少预期文件：{filename}")
        expected_size = siblings[filename].size
        target = Path(hf_hub_download(repo, filename, revision=info.sha, local_dir=root / "models", token=os.environ.get("HF_TOKEN") or False))
        validate_safetensors(target, expected_size)
        metadata = {"repo": repo, "filename": filename, "revision": info.sha, "size": expected_size}
        lfs = getattr(siblings[filename], "lfs", None)
        if lfs:
            metadata["upstream_sha256"] = getattr(lfs, "sha256", None)
        manifest["files"][filename] = metadata
    temp = root / f"{MANIFEST}.tmp"
    temp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(manifest_path)
    return manifest


def check_model_cache(root: Path, profile: str = "base") -> dict:
    path = root / MANIFEST
    if not path.is_file():
        raise RuntimeError("模型缓存尚未准备；请先运行不使用 GPU 的 prepare_models 函数")
    manifest = json.loads(path.read_text())
    if manifest.get("schema") != 1:
        raise RuntimeError("模型缓存清单格式不支持")
    revisions = {}
    for repo, filename in model_files(profile):
        item = manifest.get("files", {}).get(filename, {})
        if item.get("repo") != repo or not item.get("revision"):
            raise RuntimeError(f"模型缓存清单缺少文件：{filename}")
        if repo in revisions and revisions[repo] != item["revision"]:
            raise RuntimeError("同一模型仓库的缓存 revision 不一致；请重新准备缓存")
        revisions[repo] = item["revision"]
        validate_safetensors(root / "models" / filename, item["size"])
    return manifest
