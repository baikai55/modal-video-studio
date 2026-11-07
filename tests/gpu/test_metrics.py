"""Exercise the actual worker body locally with fake ComfyUI and media tools.

The raw decorated functions below are invoked as ordinary Python functions.
No Modal function is submitted, no GPU is allocated, and no model is loaded.
"""

import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from gpu import modal_app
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

    def media_command(command, **kwargs):
        if command[0] == "ffprobe":
            clock.advance(0.75)
            return SimpleNamespace(stdout=json.dumps({"streams": [{"width": 768, "height": 512, "nb_frames": "124", "avg_frame_rate": "24/1"}]}))
        if command[0] == "ffmpeg":
            clock.advance(1.5)
            Path(command[-1]).write_bytes(b"synthetic test MP4" * 100)
            return SimpleNamespace(returncode=0)
        raise AssertionError("Unexpected subprocess")

    monkeypatch.setattr(modal_app, "_request", request)
    monkeypatch.setattr(modal_app.subprocess, "run", media_command)
    return SimpleNamespace(instance=instance, generate=lambda value: generate(instance, value), starts=starts, clock=clock, commit=commit, user_class=user_class)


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
