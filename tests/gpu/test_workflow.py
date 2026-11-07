import base64
import io
import json
import struct

import pytest
from PIL import Image

from gpu.models import check_model_cache, validate_safetensors
from gpu.workflow import build_workflow, decode_image, find_video_output, model_files, validate_payload


def request(**updates):
    result = {"job_id": "job-123", "prompt": "  一束暖光落在书桌上。\n镜头缓慢向前。  ", "width": 768, "height": 512, "num_frames": 124, "fps": 24, "seed": 42}
    result.update(updates)
    return result


def by_type(graph, name):
    return [node for node in graph.values() if node["class_type"] == name]


def png():
    data = io.BytesIO()
    Image.new("RGB", (16, 12), "blue").save(data, "PNG")
    return base64.b64encode(data.getvalue()).decode()


def test_base_preserves_prompt_and_is_not_distilled():
    payload = request()
    graph = build_workflow(payload)
    inputs = by_type(graph, "MiniMaxH3ImageToVideo")[0]["inputs"]
    assert inputs["prompt"] == payload["prompt"]
    assert (inputs["width"], inputs["height"], inputs["length"]) == (768, 512, 124)
    assert by_type(graph, "BasicScheduler")[0]["inputs"]["steps"] == 20
    assert not by_type(graph, "LoraLoaderModelOnly")
    assert not by_type(graph, "ComfySwitchNode")
    assert by_type(graph, "CreateVideo")[0]["inputs"]["audio"]
    for node in graph.values():
        for value in node["inputs"].values():
            if isinstance(value, list):
                assert value[0] in graph


def test_two_graphs_are_independent_and_standard_keeps_base():
    graph = build_workflow(request())
    standard = build_workflow(request(width=960, height=544, seed=100))
    assert by_type(standard, "MiniMaxH3ImageToVideo")[0]["inputs"]["width"] == 960
    assert by_type(graph, "RandomNoise")[0]["inputs"]["noise_seed"] == 42
    assert by_type(standard, "BasicScheduler")[0]["inputs"]["steps"] == 20


@pytest.mark.parametrize("with_image", [False, True])
def test_hd_preserves_canvas_frames_and_optional_first_frame(with_image):
    payload = request(width=1344, height=768)
    if with_image:
        payload["image_base64"] = png()
    graph = build_workflow(payload, image_name="job-123.png" if with_image else None)
    inputs = by_type(graph, "MiniMaxH3ImageToVideo")[0]["inputs"]
    assert (inputs["width"], inputs["height"], inputs["length"]) == (1344, 768, 124)
    assert ("first_frame" in inputs) is with_image
    assert "last_frame" not in inputs
    assert by_type(graph, "BasicScheduler")[0]["inputs"]["steps"] == 20
    assert by_type(graph, "CreateVideo")[0]["inputs"]["fps"] == 24


def test_image_uses_core_first_frame_and_only_normalized_filename():
    graph = build_workflow(request(image_base64=png()), image_name="job-123.png")
    condition = by_type(graph, "MiniMaxH3ImageToVideo")[0]["inputs"]
    assert condition["first_frame"] == ["studio_input", 0]
    assert graph["studio_input"]["inputs"]["image"] == "job-123.png"
    with pytest.raises(ValueError):
        build_workflow(request(image_base64=png()), image_name="../outside.png")
    with pytest.raises(ValueError):
        build_workflow(request(image_base64=png()))


def test_fast_is_explicit_eight_steps_and_rejects_image():
    graph = build_workflow(request(), "fast")
    assert by_type(graph, "BasicScheduler")[0]["inputs"]["steps"] == 8
    assert "fastvideo" in by_type(graph, "UNETLoader")[0]["inputs"]["unet_name"]
    # Keep the export's V2 video/audio sigma shift and attention patches intact.
    assert by_type(graph, "MiniMaxH3SigmaShift")[0]["inputs"]["shift_video"] == 10
    with pytest.raises(ValueError, match="仅启用文生视频"):
        build_workflow(request(image_base64=png()), "fast", "job-123.png")


@pytest.mark.parametrize("updates", [
    {"job_id": "../escape"}, {"job_id": "x/y"}, {"job_id": "x\\y"},
    {"prompt": "  "}, {"prompt": "x" * 2001}, {"seed": True}, {"seed": -1},
    {"seed": 2147483648}, {"width": 960.0}, {"num_frames": 121},
    {"num_frames": 107}, {"fps": 30}, {"width": 1920, "height": 1088},
    {"image_base64": ""}, {"image_base64": 5}, {"arbitrary_workflow": {}},
])
def test_invalid_parameters_do_not_build_graph(updates):
    with pytest.raises(ValueError):
        validate_payload(request(**updates))


def test_image_normalization_and_invalid_file():
    normalized = decode_image(png())
    with Image.open(io.BytesIO(normalized)) as image:
        assert image.mode == "RGB"
        assert image.size == (16, 12)
    for content in ("not base64!", base64.b64encode(b"not an image").decode()):
        with pytest.raises(ValueError):
            decode_image(content)


def history(filename="job-123_00001_.mp4", subfolder="studio", completed=True):
    return {"prompt-id": {"status": {"completed": completed, "status_str": "success"}, "outputs": {"92": {"images": [{"filename": filename, "subfolder": subfolder, "type": "output"}]}}}}


def test_output_comes_from_this_completed_job(tmp_path):
    folder = tmp_path / "studio"
    folder.mkdir()
    output = folder / "job-123_00001_.mp4"
    output.write_bytes(b"test")
    assert find_video_output(history(), "prompt-id", tmp_path, "job-123") == output
    with pytest.raises(LookupError):
        find_video_output(history(completed=False), "prompt-id", tmp_path, "job-123")
    with pytest.raises(RuntimeError, match="当前任务"):
        find_video_output(history("another_00001_.mp4"), "prompt-id", tmp_path, "job-123")
    with pytest.raises(RuntimeError, match="路径无效"):
        find_video_output(history(subfolder="../other"), "prompt-id", tmp_path, "job-123")


def test_worker_error_does_not_leak_prompt_or_treat_old_output_as_success(tmp_path):
    entry = history()
    entry["prompt-id"]["status"] = {"completed": False, "status_str": "error", "messages": [["execution_error", {"node_type": "CLIPLoader", "exception_type": "OutOfMemoryError", "exception_message": "private prompt"}]]}
    with pytest.raises(RuntimeError, match="CLIPLoader") as error:
        find_video_output(entry, "prompt-id", tmp_path, "job-123")
    assert "private prompt" not in str(error.value)


def safetensor(path):
    header = json.dumps({"x": {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]}}).encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = struct.pack("<Q", len(header)) + header + b"\0" * 4
    path.write_bytes(data)
    return len(data)


def test_cache_requires_all_expected_files_and_exact_file_size(tmp_path):
    with pytest.raises(RuntimeError, match="尚未准备"):
        check_model_cache(tmp_path)
    files = {}
    for repo, filename in model_files():
        size = safetensor(tmp_path / "models" / filename)
        files[filename] = {"repo": repo, "revision": "a" * 40, "size": size}
    (tmp_path / "model-manifest.json").write_text(json.dumps({"schema": 1, "files": files}))
    assert check_model_cache(tmp_path)["files"] == files
    target = tmp_path / "models" / model_files()[0][1]
    target.write_bytes(target.read_bytes()[:-1])
    with pytest.raises(RuntimeError, match="大小不符"):
        check_model_cache(tmp_path)


def test_safetensor_invalid_payload_length(tmp_path):
    path = tmp_path / "bad.safetensors"
    safetensor(path)
    path.write_bytes(path.read_bytes() + b"extra")
    with pytest.raises(RuntimeError, match="数据区长度不符"):
        validate_safetensors(path, path.stat().st_size)
