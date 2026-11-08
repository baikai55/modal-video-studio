"""Exercise the actual worker body locally with fake ComfyUI and media tools.

The raw decorated functions below are invoked as ordinary Python functions.
No Modal function is submitted, no GPU is allocated, and no model is loaded.
"""

import json
import base64
import io
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from gpu import modal_app
from gpu.resources import WorkerResources, WorkerRuntime
from gpu.workflow import build_workflow


def payload(job_id):
    return {"job_id": job_id, "prompt": "一片平静的湖面", "width": 768, "height": 512, "num_frames": 124, "fps": 24, "seed": 7}


class Clock:
    def __init__(self):
        self.now = 100.0

    def advance(self, seconds):
        self.now += seconds


class Process:
    def __init__(self):
        self.exit_code = None

    def poll(self):
        return self.exit_code

    def terminate(self):
        self.exit_code = 0

    def wait(self, timeout):
        return self.exit_code


@pytest.fixture
def runner(tmp_path, monkeypatch):
    clock = Clock()
    monkeypatch.setattr(modal_app.time, "perf_counter", lambda: clock.now)
    monkeypatch.setattr(modal_app, "PROFILE", "base")
    monkeypatch.setattr(modal_app, "OUTPUTS", str(tmp_path / "results"))
    monkeypatch.setattr(modal_app, "LOCAL_INPUT", str(tmp_path / "inputs"))
    monkeypatch.setattr(modal_app, "LOCAL_OUTPUT", str(tmp_path / "comfy"))
    commit = Mock()
    monkeypatch.setattr(modal_app, "outputs", SimpleNamespace(commit=commit))
    cache_profiles = []
    reload = Mock()
    monkeypatch.setattr(modal_app, "weights", SimpleNamespace(reload=reload))
    monkeypatch.setattr(modal_app, "check_model_cache", lambda root, profile: cache_profiles.append(profile))
    user_class = modal_app.VideoWorker._get_user_cls()
    instance = user_class()
    user_class.__dict__["setup"]._get_raw_f()(instance)
    generate = user_class.__dict__["generate"]._get_raw_f()
    starts = []

    def start():
        seconds = 5.125 if not starts else 3.25
        clock.advance(seconds)
        starts.append(seconds)
        instance.process = Process()
        for directory in (modal_app.OUTPUTS, modal_app.LOCAL_INPUT, modal_app.LOCAL_OUTPUT):
            Path(directory).mkdir(parents=True, exist_ok=True)
        return seconds

    monkeypatch.setattr(instance, "_start", start)
    supported = {node["class_type"]: {} for node in build_workflow(payload("schema")).values()}
    supported.update({kind: {} for kind in ("MiniMaxH3ReferenceToVideo", "LoadImage", "LoadVideo", "GetVideoComponents")})
    active = {}

    def request(path, body=None, timeout=10):
        if path == "/object_info":
            clock.advance(0.25)
            return supported
        if path == "/prompt":
            active.update(body)
            clock.advance(11.25)
            return {"prompt_id": "local-test-prompt", "node_errors": {}}
        if path == "/history/local-test-prompt":
            clock.advance(37.5)
            filename = f"{active['client_id']}_00001_.mp4"
            folder = Path(modal_app.LOCAL_OUTPUT) / "studio"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / filename).write_bytes(b"synthetic test output")
            return {"local-test-prompt": {"status": {"completed": True, "status_str": "success"}, "outputs": {"92": {"images": [{"filename": filename, "subfolder": "studio", "type": "output"}]}}}}
        if path == "/history":
            return {}
        raise AssertionError(f"Unexpected local request: {path}")

    media_settings = {"audio": False}
    def media_command(command, **kwargs):
        if command[0] == "ffprobe":
            if "-count_frames" in command:
                streams = [{"codec_type": "video", "codec_name": "h264", "width": 768, "height": 512,
                    "nb_frames": "72", "nb_read_frames": "72", "avg_frame_rate": "24/1", "r_frame_rate": "24/1", "duration": "3.0"}]
                if media_settings["audio"]:
                    streams.append({"codec_type": "audio", "codec_name": "aac", "sample_rate": "32000", "channels": 2, "duration": "3"})
                return SimpleNamespace(stdout=json.dumps({"streams": streams, "format": {"duration": "3.0", "format_name": "mov,mp4,m4a,3gp,3g2,mj2"}}))
            clock.advance(0.75)
            return SimpleNamespace(stdout=json.dumps({"streams": [{"width": 768, "height": 512, "nb_frames": "124", "avg_frame_rate": "24/1"}]}))
        if command[0] == "ffmpeg":
            clock.advance(1.5)
            Path(command[-1]).write_bytes(b"synthetic test MP4" * 100)
            return SimpleNamespace(returncode=0)
        raise AssertionError("Unexpected subprocess")

    monkeypatch.setattr(modal_app, "_request", request)
    monkeypatch.setattr(modal_app.subprocess, "run", media_command)
    return SimpleNamespace(instance=instance, generate=lambda value: generate(instance, value), starts=starts, clock=clock, commit=commit,
                           user_class=user_class, active=active, request=request, cache_profiles=cache_profiles, reload=reload, media_settings=media_settings)


def test_cold_and_hot_calls_measure_only_the_current_start(runner):
    first = runner.generate(payload("first"))["metrics"]
    assert first["is_cold_start"] is True
    assert first["startup_seconds"] == 5.125
    # A stale attribute from a previous run must never enter the next result.
    runner.instance.startup_seconds = 700.0
    second = runner.generate(payload("second"))["metrics"]
    assert second["is_cold_start"] is False
    assert second["startup_seconds"] == 0.0
    assert runner.starts == [5.125]
    assert second["container_id"] == first["container_id"]
    assert runner.commit.call_count == 2
    assert runner.reload.call_count == 1


def test_disjoint_intervals_add_up_and_generation_keeps_its_original_scope(runner):
    metrics = runner.generate(payload("timing"))["metrics"]
    # Submission time and workflow work both belong to generation. We do not
    # relabel either as a measured model-load or pure sampler interval.
    assert metrics["generation_seconds"] == 48.75
    assert metrics["other_seconds"] == 2.5
    assert metrics["total_seconds"] == 56.375
    assert sum(metrics[key] for key in ("startup_seconds", "generation_seconds", "other_seconds")) == pytest.approx(metrics["total_seconds"])
    assert "model_load_seconds" not in metrics
    assert "sampling_seconds" not in metrics


@pytest.mark.parametrize("runtime_name", ["default", "a100-resident"])
def test_actual_comfy_start_keeps_base_flags_and_applies_named_runtime(runner, monkeypatch, tmp_path, runtime_name):
    resources = WorkerResources("A100-80GB", 8, 65536)
    runtime = WorkerRuntime.from_env(resources, {"MODAL_H3_RUNTIME": runtime_name})
    monkeypatch.setattr(modal_app, "RESOURCES", resources)
    monkeypatch.setattr(modal_app, "RUNTIME", runtime)
    # Redirect only the fixed production config path into this test's folder.
    monkeypatch.setattr(modal_app, "Path", lambda path: tmp_path / "model-paths.yaml"
                        if path == "/tmp/studio-model-paths.yaml" else Path(path))
    popen = Mock(return_value=Process())
    monkeypatch.setattr(modal_app.subprocess, "Popen", popen)
    runner.user_class._start(runner.instance)
    command = popen.call_args.args[0]
    assert ("--highvram" in command) is (runtime_name == "a100-resident")
    assert "--gpu-only" not in command
    assert "--enable-dynamic-vram" not in command
    assert "--offline" in command and "--cache-none" in command
    assert command[command.index("--reserve-vram") + 1] == "2"
    assert command[command.index("--listen") + 1] == "127.0.0.1"
    assert modal_app.RESOURCES.cpu_cores == 8


@pytest.mark.parametrize("runtime_name", ["default", "a100-resident"])
def test_resource_diagnostics_are_persisted_separately_from_billable_metrics(runner, monkeypatch, runtime_name):
    resources = WorkerResources("A100-80GB", 8, 65536)
    monkeypatch.setattr(modal_app, "RESOURCES", resources)
    monkeypatch.setattr(modal_app, "RUNTIME", WorkerRuntime.from_env(resources, {"MODAL_H3_RUNTIME": runtime_name}))
    usage = {"available": True, "cpu_seconds": 20, "average_vcpus": 2,
             "sampled_peak_memory_bytes": 1024, "sample_window_seconds": 10}
    sampler = SimpleNamespace(start=lambda: sampler, stop=lambda: dict(usage))
    monkeypatch.setattr(modal_app, "ContainerResourceSampler", lambda: sampler)
    result = runner.generate(payload("resource-observation"))
    assert result["resource_usage"]["average_vcpus"] == 2
    assert result["resource_usage"]["configured_cpu_physical_cores"] == modal_app.RESOURCES.cpu_cores
    assert result["resource_usage"]["configured_runtime"] == runtime_name
    assert result["resource_usage"]["comfy_runtime_flags"] == (["--highvram"] if runtime_name == "a100-resident" else [])
    assert "average_vcpus" not in result["metrics"]
    stored = json.loads((Path(modal_app.OUTPUTS) / "resource-observation.json").read_text())
    assert stored["result"]["resource_usage"] == result["resource_usage"]


def test_restarting_comfy_is_cold_but_does_not_invent_a_new_container(runner):
    first = runner.generate(payload("before-restart"))["metrics"]
    runner.instance.process.exit_code = 1
    second = runner.generate(payload("after-restart"))["metrics"]
    assert runner.starts == [5.125, 3.25]
    assert second["is_cold_start"] is True
    assert second["startup_seconds"] == 3.25
    assert second["container_id"] == first["container_id"]


def test_container_identity_is_random_local_uuid(runner):
    other = runner.user_class()
    runner.user_class.__dict__["setup"]._get_raw_f()(other)
    assert re.fullmatch(r"[0-9a-f]{32}", runner.instance.container_id)
    assert re.fullmatch(r"[0-9a-f]{32}", other.container_id)
    assert other.container_id != runner.instance.container_id


def test_old_completed_record_is_returned_without_remeasurement_or_start(runner):
    request = payload("legacy")
    result = runner.generate(request)
    record_path = Path(modal_app.OUTPUTS) / "legacy.json"
    record = json.loads(record_path.read_text())
    old_metrics = {key: result["metrics"][key] for key in ("generation_seconds", "total_seconds", "output_bytes")}
    record["result"]["metrics"] = old_metrics
    record_path.write_text(json.dumps(record))
    runner.instance.process = None
    runner.clock.advance(1000)
    cached = runner.generate(request)
    assert cached == record["result"]
    assert cached["metrics"] == old_metrics
    assert runner.starts == [5.125]
    assert runner.commit.call_count == 1


def test_legacy_replay_survives_backend_adding_inferred_mode_and_audio_false(runner):
    request = payload("old-upgraded")
    result = runner.generate(request)
    request.update(mode="text", reference_video_use_audio=False)
    assert runner.generate(request) == result
    assert runner.commit.call_count == 1
    assert len(runner.starts) == 1


def encoded_image(color="blue"):
    stream = io.BytesIO()
    Image.new("RGB", (16, 12), color).save(stream, format="PNG")
    return base64.b64encode(stream.getvalue()).decode()


def reference_payload(job_id, mode="motion"):
    return {**payload(job_id), "mode": mode, "reference_images_base64": [encoded_image()],
            "reference_video_base64": base64.b64encode(b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x01").decode()}


def test_same_worker_switches_checkpoint_without_second_live_process(runner):
    first = runner.generate(payload("base"))
    old_process = runner.instance.process
    second = runner.generate(reference_payload("reference"))
    assert old_process.poll() == 0
    assert runner.cache_profiles == ["base", "reference"]
    assert runner.starts == [5.125, 3.25]
    assert second["metrics"]["container_id"] == first["metrics"]["container_id"]
    assert second["metrics"]["is_cold_start"] is True
    inputs = next(n["inputs"] for n in runner.active["prompt"].values() if n["class_type"] == "MiniMaxH3ReferenceToVideo")
    assert inputs["ref_videos.ref_video_0"] == ["studio_frames", 0]
    assert not list(Path(modal_app.LOCAL_INPUT).iterdir())


@pytest.mark.parametrize("field,new_value", [
    ("mode", "edit"),
    ("reference_video_base64", base64.b64encode(b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x02").decode()),
    ("reference_images_base64", [encoded_image("red")]),
    ("reference_video_use_audio", True),
])
def test_reference_replay_refuses_changed_mode_or_media(runner, field, new_value):
    request = reference_payload("replay")
    result = runner.generate(request)
    assert runner.generate(request) == result
    request[field] = new_value
    with pytest.raises(ValueError, match="相同任务编号"):
        runner.generate(request)
    assert runner.commit.call_count == 1
    assert len(runner.starts) == 1


def test_keyframe_replay_includes_end_image(runner):
    request = {**payload("keyframes"), "mode": "keyframes", "image_base64": encoded_image(), "end_image_base64": encoded_image("red")}
    runner.generate(request)
    assert not list(Path(modal_app.LOCAL_INPUT).iterdir())
    request["end_image_base64"] = encoded_image("green")
    with pytest.raises(ValueError, match="相同任务编号"):
        runner.generate(request)


def test_reference_failure_stops_process_and_cleans_all_media(runner, monkeypatch):
    def failing_request(path, body=None, timeout=10):
        if path.startswith("/history/"):
            raise TimeoutError("test timeout")
        return runner.request(path, body, timeout)
    monkeypatch.setattr(modal_app, "_request", failing_request)
    request = reference_payload("failure")
    request["reference_images_base64"] *= 4
    with pytest.raises(TimeoutError):
        runner.generate(request)
    assert runner.instance.process is None
    assert not list(Path(modal_app.LOCAL_INPUT).iterdir())
    assert runner.commit.call_count == 0


def test_invalid_reference_is_rejected_before_start_and_cleaned(runner):
    request = reference_payload("bad-upload")
    request["reference_video_base64"] = base64.b64encode(b"not an mp4").decode()
    with pytest.raises(ValueError, match="MP4"):
        runner.generate(request)
    assert runner.starts == []
    assert not list(Path(modal_app.LOCAL_INPUT).iterdir())


def test_audio_reference_reaches_paired_node_and_keeps_generated_output_audio(runner):
    runner.media_settings["audio"] = True
    request = reference_payload("audio")
    request["reference_video_use_audio"] = True
    runner.generate(request)
    graph = runner.active["prompt"]
    inputs = next(n["inputs"] for n in graph.values() if n["class_type"] == "MiniMaxH3ReferenceToVideo")
    assert inputs["ref_video_audios.ref_video_audio_0"] == ["studio_frames", 1]
    output_audio = next(n["inputs"]["audio"] for n in graph.values() if n["class_type"] == "CreateVideo")
    assert graph[output_audio[0]]["class_type"] == "VAEDecodeAudio"
    assert not list(Path(modal_app.LOCAL_INPUT).iterdir())


def test_missing_requested_audio_fails_before_start_and_cleans_uploads(runner):
    request = reference_payload("silent")
    request["reference_video_use_audio"] = True
    with pytest.raises(ValueError, match="没有音轨"):
        runner.generate(request)
    assert runner.starts == []
    assert not list(Path(modal_app.LOCAL_INPUT).iterdir())
