"""Offline contracts for reference inputs, the official graph, and CPU caching."""

import base64
import hashlib
import json
import struct
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from gpu.models import check_model_cache, prepare_model_cache
from gpu.templates.export_reference import SOURCE_SHA256, encoded_api
from gpu.workflow import MAX_VIDEO_BYTES, TEMPLATES, build_workflow, decode_video, model_files, payload_mode, task_profile, validate_payload, validate_video_file


def request(**updates):
    value = {"job_id": "ref-test", "prompt": "  让 <Picture 1> 的人模仿 <Video 1> 的动作。\n保留背景。  ",
             "width": 768, "height": 512, "num_frames": 124, "fps": 24, "seed": 17}
    value.update(updates)
    return value


def by_type(graph, kind):
    return [node for node in graph.values() if node["class_type"] == kind]


def test_api_is_reproducible_from_the_exact_official_source():
    folder = Path(__file__).parents[2] / "gpu" / "templates"
    source = (folder / "h3_reference_source.json").read_bytes()
    assert hashlib.sha256(source).hexdigest() == SOURCE_SHA256
    name, expected = TEMPLATES["reference"]
    api = (folder / name).read_bytes()
    assert encoded_api(source) == api
    assert hashlib.sha256(api).hexdigest() == expected
    with pytest.raises(ValueError, match="hash"):
        encoded_api(source + b" ")


@pytest.mark.parametrize("mode,fields,profile", [
    ("text", {}, "base"),
    ("image", {"image_base64": "encoded"}, "base"),
    ("keyframes", {"image_base64": "start", "end_image_base64": "end"}, "base"),
    ("reference", {"reference_images_base64": ["first", "second"]}, "reference"),
    ("motion", {"reference_images_base64": ["person"], "reference_video_base64": "video"}, "reference"),
    ("edit", {"reference_images_base64": ["person"], "reference_video_base64": "video"}, "reference"),
])
def test_modes_select_their_task_checkpoint(mode, fields, profile):
    value = request(mode=mode, **fields)
    assert validate_payload(value) == value
    assert task_profile(value) == profile


def test_legacy_mode_is_inferred_without_changing_payload_or_fingerprint():
    value = request()
    assert payload_mode(value) == "text"
    assert validate_payload(value) == value
    value["image_base64"] = "encoded"
    assert payload_mode(value) == "image"
    assert "mode" not in validate_payload(value)


@pytest.mark.parametrize("updates", [
    {"mode": None}, {"mode": []}, {"mode": "unknown"},
    {"mode": "image"}, {"mode": "keyframes", "image_base64": "first"},
    {"mode": "keyframes", "end_image_base64": "last"},
    {"mode": "text", "image_base64": "image"},
    {"mode": "image", "image_base64": "image", "end_image_base64": "last"},
    {"mode": "reference", "reference_images_base64": []},
    {"mode": "reference", "reference_images_base64": "image"},
    {"mode": "reference", "reference_images_base64": ["image"] * 5},
    {"mode": "reference", "reference_images_base64": [None]},
    {"mode": "reference", "reference_images_base64": ["image"], "image_base64": "unexpected"},
    {"mode": "motion", "reference_images_base64": ["image"]},
    {"mode": "edit", "reference_video_base64": "video"},
    {"mode": "edit", "reference_images_base64": ["image"], "reference_video_base64": ""},
    {"mode": "edit", "reference_images_base64": ["image"], "reference_video_base64": 123},
    {"mode": "reference", "reference_images_base64": [""]},
    {"mode": "text", "reference_video_use_audio": True},
    {"mode": "reference", "reference_images_base64": ["image"], "reference_video_use_audio": True},
    {"reference_video_use_audio": 1}, {"reference_video_use_audio": None},
])
def test_mismatched_or_invalid_inputs_are_rejected(updates):
    with pytest.raises(ValueError):
        validate_payload(request(**updates))


def test_keyframes_use_first_and_last_frame_without_changing_prompt():
    value = request(mode="keyframes", image_base64="first", end_image_base64="last")
    graph = build_workflow(value, image_name="ref-test.png", end_image_name="ref-test-end.png")
    inputs = by_type(graph, "MiniMaxH3ImageToVideo")[0]["inputs"]
    assert inputs["first_frame"] == ["studio_input", 0]
    assert inputs["last_frame"] == ["studio_end", 0]
    assert inputs["prompt"] == value["prompt"]
    assert "fl2va" in by_type(graph, "UNETLoader")[0]["inputs"]["unet_name"]
    with pytest.raises(ValueError, match="尾帧"):
        build_workflow(value, image_name="ref-test.png", end_image_name="../outside.png")


@pytest.mark.parametrize("mode,with_video", [("reference", False), ("reference", True), ("motion", True), ("edit", True)])
@pytest.mark.parametrize("width,height", [(768, 512), (960, 544), (1344, 768)])
def test_reference_graph_keeps_official_sampling_and_order(mode, with_video, width, height):
    names = [f"ref-test-ref-{i + 1}.png" for i in range(4)]
    value = request(mode=mode, width=width, height=height, reference_images_base64=["one", "two", "three", "four"])
    if with_video:
        value["reference_video_base64"] = "video"
    graph = build_workflow(value, reference_image_names=names, reference_video_name="ref-test-ref.mp4" if with_video else None)
    inputs = by_type(graph, "MiniMaxH3ReferenceToVideo")[0]["inputs"]
    assert inputs["prompt"] == value["prompt"]
    assert (inputs["width"], inputs["height"], inputs["length"], inputs["ref_image_size"]) == (width, height, 124, "match")
    for i, name in enumerate(names):
        assert inputs[f"ref_images.ref_image_{i}"] == [f"studio_ref_{i + 1}", 0]
        assert graph[f"studio_ref_{i + 1}"]["inputs"]["image"] == name
    assert ("ref_videos.ref_video_0" in inputs) is with_video
    assert not any(key.startswith(("ref_audios", "ref_video_audios")) for key in inputs)
    assert by_type(graph, "CreateVideo")[0]["inputs"]["audio"]
    scheduler = by_type(graph, "BasicScheduler")[0]["inputs"]
    assert (scheduler["steps"], scheduler["scheduler"], scheduler["denoise"]) == (20, "simple", 1)
    assert by_type(graph, "KSamplerSelect")[0]["inputs"]["sampler_name"] == "res_multistep"
    assert "ref2va" in by_type(graph, "UNETLoader")[0]["inputs"]["unet_name"]
    assert not by_type(graph, "LoraLoaderModelOnly")
    assert not by_type(graph, "ComfySwitchNode")
    assert len(by_type(graph, "LoadImage")) == 4
    for node in graph.values():
        for value in node["inputs"].values():
            if isinstance(value, list):
                assert value[0] in graph


def test_reference_files_must_match_the_prevalidated_local_names():
    value = request(mode="motion", reference_images_base64=["person"], reference_video_base64="video")
    with pytest.raises(ValueError, match="列表"):
        build_workflow(value, reference_image_names=["../person.png"], reference_video_name="ref-test-ref.mp4")
    with pytest.raises(ValueError, match="视频"):
        build_workflow(value, reference_image_names=["ref-test-ref-1.png"], reference_video_name="https://example.com/video.mp4")


@pytest.mark.parametrize("mode", ["reference", "motion", "edit"])
def test_soundtrack_uses_the_video_paired_reference_slot(mode):
    value = request(mode=mode, reference_images_base64=["person"], reference_video_base64="video", reference_video_use_audio=True)
    graph = build_workflow(value, reference_image_names=["ref-test-ref-1.png"], reference_video_name="ref-test-ref.mp4")
    inputs = by_type(graph, "MiniMaxH3ReferenceToVideo")[0]["inputs"]
    assert inputs["ref_videos.ref_video_0"] == ["studio_frames", 0]
    assert inputs["ref_video_audios.ref_video_audio_0"] == ["studio_frames", 1]
    assert "ref_audios.ref_audio_0" not in inputs
    assert inputs["prompt"] == value["prompt"]


def probe_metadata(**stream_changes):
    stream = {"codec_type": "video", "codec_name": "h264", "width": 960, "height": 544, "nb_read_frames": "72", "nb_frames": "72",
              "duration": "3", "avg_frame_rate": "24/1", "r_frame_rate": "24/1"}
    stream.update(stream_changes)
    return {"streams": [stream], "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2", "duration": "3"}}


def test_mp4_decode_rejects_urls_invalid_magic_and_oversize():
    content = b"\0\0\0\x18ftypisom\0\0\0\0"
    assert decode_video(base64.b64encode(content).decode()) == content
    for invalid in ("https://example.com/movie.mp4", "!invalid!", base64.b64encode(b"#EXTM3U\nhttp://example.com").decode()):
        with pytest.raises(ValueError):
            decode_video(invalid)
    with pytest.raises(ValueError, match="20 MiB"):
        decode_video("A" * (4 * ((MAX_VIDEO_BYTES + 2) // 3) + 1))


def test_ffprobe_cannot_access_network_and_uses_decoded_frame_count(monkeypatch, tmp_path):
    calls = []
    def probe(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(stdout=json.dumps(probe_metadata()))
    monkeypatch.setattr("gpu.workflow.subprocess.run", probe)
    validate_video_file(tmp_path / "local.mp4")
    command, kwargs = calls[0]
    assert command[command.index("-protocol_whitelist") + 1] == "file,pipe"
    assert command[command.index("-format_whitelist") + 1] == "mov"
    assert "-count_frames" in command
    assert kwargs["timeout"] == 30 and kwargs["check"] is True


@pytest.mark.parametrize("stream_changes", [
    {"codec_name": "hevc"}, {"codec_type": "audio"}, {"width": 1920},
    {"height": 0}, {"avg_frame_rate": "30/1"}, {"r_frame_rate": "48/1"},
    {"nb_read_frames": "126", "nb_frames": "126", "duration": "5.25"},
    {"nb_read_frames": "47", "nb_frames": "47", "duration": "1.96"},
    {"duration": "20"}, {"nb_read_frames": "71"},
])
def test_invalid_video_streams_cannot_reach_comfy(monkeypatch, tmp_path, stream_changes):
    monkeypatch.setattr("gpu.workflow.subprocess.run", lambda *a, **k: SimpleNamespace(stdout=json.dumps(probe_metadata(**stream_changes))))
    with pytest.raises(ValueError):
        validate_video_file(tmp_path / "input.mp4")


def test_invalid_soundtrack_or_probe_timeout_is_rejected(monkeypatch, tmp_path):
    metadata = probe_metadata()
    metadata["streams"].append({"codec_type": "audio", "codec_name": "aac"})
    monkeypatch.setattr("gpu.workflow.subprocess.run", lambda *a, **k: SimpleNamespace(stdout=json.dumps(metadata)))
    with pytest.raises(ValueError, match="AAC"):
        validate_video_file(tmp_path / "input.mp4")
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("ffprobe", 30)
    monkeypatch.setattr("gpu.workflow.subprocess.run", timeout)
    with pytest.raises(ValueError, match="无法校验"):
        validate_video_file(tmp_path / "input.mp4")


def test_missing_soundtrack_cannot_be_used_as_audio_reference(monkeypatch, tmp_path):
    monkeypatch.setattr("gpu.workflow.subprocess.run", lambda *a, **k: SimpleNamespace(stdout=json.dumps(probe_metadata())))
    with pytest.raises(ValueError, match="没有音轨"):
        validate_video_file(tmp_path / "input.mp4", use_audio=True)


@pytest.mark.parametrize("use_audio", [True, False])
def test_optional_aac_track_is_accepted_whether_used_or_ignored(monkeypatch, tmp_path, use_audio):
    metadata = probe_metadata()
    metadata["streams"].append({"codec_type": "audio", "codec_name": "aac", "sample_rate": "32000", "channels": 2, "duration": "3.02"})
    monkeypatch.setattr("gpu.workflow.subprocess.run", lambda *a, **k: SimpleNamespace(stdout=json.dumps(metadata)))
    validate_video_file(tmp_path / "input.mp4", use_audio=use_audio)


@pytest.mark.parametrize("audio_changes", [{"codec_name": "opus"}, {"sample_rate": "48000"}, {"channels": 6}, {"duration": "600"}])
def test_non_normalized_audio_is_rejected(monkeypatch, tmp_path, audio_changes):
    metadata = probe_metadata()
    audio = {"codec_type": "audio", "codec_name": "aac", "sample_rate": "32000", "channels": 2, "duration": "3"}
    metadata["streams"].append({**audio, **audio_changes})
    monkeypatch.setattr("gpu.workflow.subprocess.run", lambda *a, **k: SimpleNamespace(stdout=json.dumps(metadata)))
    with pytest.raises(ValueError):
        validate_video_file(tmp_path / "input.mp4", use_audio=True)


def test_video_max_frame_boundary_agrees_with_backend(monkeypatch, tmp_path):
    metadata = probe_metadata(nb_frames="125", nb_read_frames="125", duration=str(125 / 24))
    monkeypatch.setattr("gpu.workflow.subprocess.run", lambda *a, **k: SimpleNamespace(stdout=json.dumps(metadata)))
    validate_video_file(tmp_path / "input.mp4")


def safetensor(path):
    header = json.dumps({"x": {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]}}).encode()
    data = struct.pack("<Q", len(header)) + header + b"\0" * 4
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return len(data)


def test_reference_cache_adds_one_checkpoint_at_the_existing_revision(monkeypatch, tmp_path):
    revision = "54472221d27c695fca9621b0c3ed52f06c4af707"
    files = {}
    for repo, filename in model_files("base"):
        size = safetensor(tmp_path / "models" / filename)
        files[filename] = {"repo": repo, "revision": revision, "filename": filename, "size": size}
    (tmp_path / "model-manifest.json").write_text(json.dumps({"schema": 1, "files": files}))
    selected = dict.fromkeys((*model_files("base"), *model_files("reference")))
    metadata_calls, downloads = [], []
    class Api:
        def __init__(self, **kwargs):
            pass
        def model_info(self, repo, **kwargs):
            metadata_calls.append((repo, kwargs))
            return SimpleNamespace(sha=revision, siblings=[SimpleNamespace(rfilename=name, size=size, lfs=None) for _, name in selected])
    def download(repo, filename, **kwargs):
        downloads.append((filename, kwargs["revision"]))
        path = kwargs["local_dir"] / filename
        if not path.exists():
            safetensor(path)
        return str(path)
    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(HfApi=Api, hf_hub_download=download))
    manifest = prepare_model_cache(tmp_path, include_reference=True)
    assert len(metadata_calls) == 1
    assert metadata_calls[0][1]["revision"] == revision
    assert len(downloads) == 5 and all(item[1] == revision for item in downloads)
    assert len(manifest["files"]) == 5
    assert check_model_cache(tmp_path, "base") == manifest
    assert check_model_cache(tmp_path, "reference") == manifest
    ref_filename = model_files("reference")[-1][1]
    manifest["files"][ref_filename]["revision"] = "b" * 40
    (tmp_path / "model-manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(RuntimeError, match="revision"):
        check_model_cache(tmp_path, "reference")
    with pytest.raises(RuntimeError, match="revision"):
        prepare_model_cache(tmp_path, include_reference=True)
