"""Download public checkpoints on a CPU function, never during GPU startup."""

from __future__ import annotations

import json
import os
import struct
from pathlib import Path

from gpu.workflow import COMFY_COMMIT, model_files

MANIFEST = "model-manifest.json"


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
