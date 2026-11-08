from __future__ import annotations

import base64
import json
import sqlite3
import subprocess
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend import video_uploads
from backend.app import create_app
from backend.config import Settings
from backend.database import Database, now
from backend.provider import ProviderError
from backend.security import hash_password
from backend.video_uploads import NormalizedVideo, VideoUploadError

PASSWORD = "reference-test-password"
PASSWORD_HASH = hash_password(PASSWORD)
VIDEO = b"\x00\x00\x00\x18ftypmp42" + b"0" * 64  # Synthetic only in unit tests.


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path / "data", static_dir=tmp_path / "static",
                    admin_password_hash=PASSWORD_HASH, cookie_secure=False,
                    provider="fake", worker_enabled=False, min_free_disk_bytes=0, max_queue=20)


@pytest.fixture
def api(settings):
    app = create_app(settings, SimpleNamespace(configured=lambda: True))
    with TestClient(app) as client:
        client.post("/api/auth/login", json={"password": PASSWORD})
        yield client, app


def upload_record(app, kind="image", *, has_audio=False):
    upload_id = uuid.uuid4().hex
    path = f"uploads/{upload_id}.{'mp4' if kind == 'video' else 'jpg'}"
    data = VIDEO if kind == "video" else b"image-for-payload-test"
    (app.state.settings.data_dir / path).write_bytes(data)
    with app.state.database.connection() as db:
        db.execute("INSERT INTO uploads(id,path,width,height,bytes,created_at,kind,has_audio) VALUES(?,?,?,?,?,?,?,?)",
                   (upload_id, path, 640, 360, len(data), now(), kind, int(has_audio)))
    return upload_id


def job(client, **values):
    return client.post("/api/jobs", json={"prompt": "人物向镜头挥手", "preset_id": "preview", **values})


def remove(client, job_id):
    assert client.post(f"/api/jobs/{job_id}/cancel").status_code == 200
    assert client.delete(f"/api/jobs/{job_id}").status_code == 200


def test_all_modes_legacy_inference_models_and_worker_payload(api):
    client, app = api
    a, b, c = [upload_record(app) for _ in range(3)]
    video = upload_record(app, "video")
    selections = [
        ({}, "text", set()),
        ({"input_id": a}, "image", {"image_base64"}),
        ({"mode": "keyframes", "input_id": a, "end_input_id": b}, "keyframes", {"image_base64", "end_image_base64"}),
        ({"mode": "reference", "reference_image_ids": [a, b, c]}, "reference", {"reference_images_base64"}),
        ({"mode": "reference", "reference_image_ids": [b], "reference_video_id": video}, "reference", {"reference_images_base64", "reference_video_base64"}),
        ({"mode": "motion", "reference_image_ids": [a], "reference_video_id": video}, "motion", {"reference_images_base64", "reference_video_base64"}),
        ({"mode": "edit", "reference_image_ids": [c], "reference_video_id": video}, "edit", {"reference_images_base64", "reference_video_base64"}),
    ]
    for selection, mode, keys in selections:
        response = job(client, **selection)
        assert response.status_code == 201, response.text
        public = response.json()
        assert public["mode"] == mode
        assert public["reference_video_use_audio"] is False
        assert public["reference_image_ids"] == selection.get("reference_image_ids", [])
        assert public["model"] == f"MiniMax H3 {'Ref2VA' if mode in {'reference', 'motion', 'edit'} else 'FL2VA'}"
        stored = app.state.database.job(public["id"])
        payload = app.state.worker.payload(stored)
        assert payload["mode"] == mode
        assert payload["reference_video_use_audio"] is False
        assert {key for key in payload if key.endswith("base64")} == keys
        assert not any(key.endswith("_id") and key != "job_id" for key in payload)
        assert "uploads/" not in json.dumps(payload)
        if "reference_video_base64" in payload:
            assert base64.b64decode(payload["reference_video_base64"]) == VIDEO
        if "reference_images_base64" in payload:
            assert len(payload["reference_images_base64"]) == len(selection["reference_image_ids"])
        with app.state.database.connection() as db:
            assert db.execute("SELECT model FROM usage_ledger WHERE job_id=?", (public["id"],)).fetchone()[0] == public["model"]


def test_invalid_mode_combinations_missing_and_wrong_asset_types(api):
    client, app = api
    a = upload_record(app)
    video = upload_record(app, "video")
    invalid = [
        {"mode": "text", "input_id": a}, {"mode": "image"}, {"mode": "keyframes", "input_id": a},
        {"mode": "keyframes", "input_id": a, "end_input_id": a},
        {"mode": "reference", "reference_image_ids": []},
        {"mode": "reference", "reference_image_ids": [a, a]},
        {"mode": "reference", "reference_image_ids": [uuid.uuid4().hex for _ in range(5)]},
        {"mode": "reference", "reference_image_ids": [a], "input_id": a},
        {"mode": "motion", "reference_image_ids": [a]},
        {"mode": "edit", "reference_video_id": video},
        {"mode": "keyframes", "input_id": a, "end_input_id": "../escape"},
        {"mode": "reference", "reference_image_ids": ["https://example.com/a.jpg"]},
        {"mode": "reference", "reference_image_ids": [True]},
        {"mode": "reference", "reference_image_ids": [video]},
        {"mode": "motion", "reference_image_ids": [a], "reference_video_id": upload_record(app)},
        {"mode": "image", "input_id": video},
    ]
    for selection in invalid:
        assert job(client, **selection).status_code == 422, selection
    assert job(client, mode="reference", reference_image_ids=["a" * 32]).status_code == 404
    assert job(client, mode="reference", reference_image_ids=[a], reference_video_id="b" * 32).status_code == 404


def test_delete_preserves_assets_used_in_other_roles_then_cleans_last_reference(api):
    client, app = api
    a, b, c = [upload_record(app) for _ in range(3)]
    video = upload_record(app, "video")
    first = job(client, mode="keyframes", input_id=a, end_input_id=b).json()["id"]
    second = job(client, mode="reference", reference_image_ids=[b], reference_video_id=video).json()["id"]
    third = job(client, mode="motion", reference_image_ids=[a, c], reference_video_id=video).json()["id"]
    remove(client, first)
    assert all(client.get(f"/api/uploads/{value}").status_code == 200 for value in [a, b, c, video])
    remove(client, second)
    assert client.get(f"/api/uploads/{b}").status_code == 404
    assert client.get(f"/api/uploads/{video}").status_code == 200
    remove(client, third)
    assert all(client.get(f"/api/uploads/{value}").status_code == 404 for value in [a, b, c, video])
    with app.state.database.connection() as db:
        assert db.execute("SELECT COUNT(*) FROM uploads").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM usage_ledger WHERE deleted=1").fetchone()[0] == 3


def test_reference_audio_opt_in_requires_real_audio_and_valid_mode(api):
    client, app = api
    image = upload_record(app)
    silent = upload_record(app, "video")
    audio = upload_record(app, "video", has_audio=True)
    unused_audio = job(client, mode="reference", reference_image_ids=[image], reference_video_id=audio).json()
    assert unused_audio["reference_video_has_audio"] is True
    assert unused_audio["reference_video_use_audio"] is False
    assert client.get(f"/api/jobs/{unused_audio['id']}").json()["reference_video_has_audio"] is True
    assert client.get("/api/jobs").json()["jobs"][0]["reference_video_has_audio"] is True
    assert job(client, reference_video_use_audio=True).status_code == 422
    assert job(client, mode="image", input_id=image, reference_video_use_audio=True).status_code == 422
    assert job(client, mode="reference", reference_image_ids=[image], reference_video_use_audio=True).status_code == 422
    assert job(client, mode="motion", reference_image_ids=[image], reference_video_id=silent,
               reference_video_use_audio=True).status_code == 422
    assert job(client, mode="motion", reference_image_ids=[image], reference_video_id=audio,
               reference_video_use_audio="true").status_code == 422
    for mode in ("reference", "motion", "edit"):
        response = job(client, mode=mode, reference_image_ids=[image], reference_video_id=audio,
                       reference_video_use_audio=True)
        assert response.status_code == 201
        public = response.json()
        assert public["reference_video_use_audio"] is True
        stored = app.state.database.job(public["id"])
        assert app.state.worker.payload(stored)["reference_video_use_audio"] is True
    with app.state.database.connection() as db:
        db.execute("UPDATE uploads SET has_audio=0 WHERE id=?", (audio,))
    with pytest.raises(ProviderError, match="没有音轨"):
        app.state.worker.payload(stored)


def test_worker_rejects_changed_missing_and_wrong_kind_input(api):
    client, app = api
    a = upload_record(app)
    created = job(client, input_id=a).json()["id"]
    stored = app.state.database.job(created)
    with app.state.database.connection() as db:
        path = db.execute("SELECT path FROM uploads WHERE id=?", (a,)).fetchone()[0]
        db.execute("UPDATE uploads SET kind='video' WHERE id=?", (a,))
    with pytest.raises(ProviderError, match="类型"):
        app.state.worker.payload(stored)
    with app.state.database.connection() as db:
        db.execute("UPDATE uploads SET kind='image' WHERE id=?", (a,))
    (app.state.settings.data_dir / path).write_bytes(b"changed")
    with pytest.raises(ProviderError, match="发生变化"):
        app.state.worker.payload(stored)
    (app.state.settings.data_dir / path).unlink()
    with pytest.raises(ProviderError, match="不存在"):
        app.state.worker.payload(stored)


def test_legacy_schema_migration_is_idempotent_and_preserves_ledger(settings):
    settings.data_dir.mkdir()
    database = Database(settings.data_dir / "legacy.sqlite3", settings)
    first, second, upload = (uuid.uuid4().hex for _ in range(3))
    timestamp = now()
    with sqlite3.connect(database.path) as db:
        db.executescript("""
            CREATE TABLE uploads(id TEXT PRIMARY KEY,path TEXT NOT NULL,width INTEGER NOT NULL,
              height INTEGER NOT NULL,bytes INTEGER NOT NULL,created_at TEXT NOT NULL);
            CREATE TABLE jobs(id TEXT PRIMARY KEY,status TEXT NOT NULL,prompt TEXT NOT NULL,
              preset_id TEXT NOT NULL,seed INTEGER NOT NULL,input_id TEXT,created_at TEXT NOT NULL,
              started_at TEXT,completed_at TEXT,width INTEGER NOT NULL,height INTEGER NOT NULL,
              num_frames INTEGER NOT NULL,fps INTEGER NOT NULL,error TEXT,call_id TEXT,output_path TEXT,metrics TEXT);
        """)
        db.execute("INSERT INTO uploads VALUES(?,?,?,?,?,?)", (upload, "uploads/old.jpg", 100, 100, 10, timestamp))
        for job_id, input_id in ((first, upload), (second, None)):
            db.execute("INSERT INTO jobs(id,status,prompt,preset_id,seed,input_id,created_at,width,height,num_frames,fps) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (job_id, "queued", "old", "preview", 1, input_id, timestamp, 768, 512, 124, 24))
    database.initialize()
    with database.connection() as db:
        db.execute("UPDATE usage_ledger SET model='historic-model',pricing='{}' WHERE job_id=?", (first,))
    database.initialize()
    database.initialize()
    assert database.job(first)["mode"] == "image"
    assert database.job(second)["mode"] == "text"
    assert database.job(first)["reference_image_ids"] == "[]"
    assert database.job(first)["reference_video_use_audio"] == 0
    database.update_job(first, status="failed")
    with database.connection() as db:
        assert db.execute("SELECT kind FROM uploads WHERE id=?", (upload,)).fetchone()[0] == "image"
        assert db.execute("SELECT has_audio FROM uploads WHERE id=?", (upload,)).fetchone()[0] == 0
        assert tuple(db.execute("SELECT model,pricing FROM usage_ledger WHERE job_id=?", (first,)).fetchone()) == ("historic-model", "{}")
        assert db.execute("SELECT COUNT(*) FROM usage_ledger").fetchone()[0] == 2


def test_video_upload_auth_metadata_range_and_normalized_storage(settings, monkeypatch):
    calls = []

    def normalize(raw, filename, scratch, limit):
        calls.append((raw, filename, limit))
        return NormalizedVideo(VIDEO, 640, 360, 3.0, 24.0, 72, has_audio=True)

    monkeypatch.setattr("backend.app.normalize_video", normalize)
    with TestClient(create_app(settings, SimpleNamespace(configured=lambda: True))) as client:
        assert client.post("/api/uploads/video", files={"file": ("video.mp4", b"input")}).status_code == 401
        assert calls == []
        client.post("/api/auth/login", json={"password": PASSWORD})
        result = client.post("/api/uploads/video", files={"file": ("video.mp4", b"input")})
        assert result.status_code == 201, result.text
        upload = result.json()
        assert {key: upload[key] for key in ("kind", "duration", "fps", "num_frames", "width", "height")} == {
            "kind": "video", "duration": 3.0, "fps": 24.0, "num_frames": 72, "width": 640, "height": 360}
        assert upload["bytes"] == len(VIDEO)
        assert upload["has_audio"] is True
        response = client.get(upload["url"], headers={"Range": "bytes=0-11"})
        assert response.status_code == 206
        assert response.content == VIDEO[:12]
        assert response.headers["content-type"] == "video/mp4"
        assert response.headers["cache-control"] == "no-store"
        assert len(calls) == 1
        client.post("/api/auth/logout")
        assert client.get(upload["url"]).status_code == 401


def test_video_upload_length_limits_error_and_no_storage(settings, monkeypatch):
    settings = replace(settings, max_video_upload_bytes=100)

    def bad_video(*args):
        raise VideoUploadError("参考视频需为 2–5.2 秒，请先剪成 2–5 秒片段后上传", 422)

    monkeypatch.setattr("backend.app.normalize_video", bad_video)
    app = create_app(settings, SimpleNamespace(configured=lambda: True))
    with TestClient(app) as client:
        client.post("/api/auth/login", json={"password": PASSWORD})
        assert client.post("/api/uploads/video", files={"file": ("huge.mp4", b"x" * 101)}).status_code == 413
        assert client.post("/api/uploads/video", files={"file": ("empty.mp4", b"")}).status_code == 413
        response = client.post("/api/uploads/video", files={"file": ("long.mp4", b"x")})
        assert response.status_code == 422 and "先剪" in response.json()["detail"]
        response = client.post("/api/uploads/video", content=iter([b"x" * 600_000, b"x" * 600_000]),
                               headers={"Content-Type": "multipart/form-data; boundary=a", "Transfer-Encoding": "chunked"})
        assert response.status_code == 413
        assert list((settings.data_dir / "uploads").iterdir()) == []
        with app.state.database.connection() as db:
            assert db.execute("SELECT COUNT(*) FROM uploads").fetchone()[0] == 0


def test_video_transcoding_is_off_event_loop_and_single_concurrency(api, monkeypatch):
    client, _ = api
    entered, finish = threading.Event(), threading.Event()

    def normalize(*args):
        entered.set()
        finish.wait(5)
        return NormalizedVideo(VIDEO, 640, 360, 3.0, 24.0, 72)

    monkeypatch.setattr("backend.app.normalize_video", normalize)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(client.post, "/api/uploads/video", files={"file": ("video.mp4", b"x")})
        assert entered.wait(2)
        try:
            second = client.post("/api/uploads/video", files={"file": ("video.mp4", b"x")})
            assert second.status_code == 429
        finally:
            finish.set()
        assert first.result(timeout=2).status_code == 201


def probe(duration=3.0, frames=72, width=640, height=360):
    return {"streams": [{"codec_type": "video", "codec_name": "h264", "pix_fmt": "yuv420p",
                         "width": width, "height": height, "duration": str(duration),
                         "avg_frame_rate": "24/1", "nb_frames": str(frames)}],
            "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2", "duration": str(duration)}}


@pytest.mark.parametrize("duration", [0, 1.9, 5.3, 10, float("nan"), float("inf")])
def test_probe_rejects_bad_video_duration(duration):
    with pytest.raises(VideoUploadError):
        video_uploads.video_metadata(probe(duration=duration))


def test_probe_allows_one_frame_duration_rounding_but_enforces_output_frames():
    video_uploads.video_metadata(probe(duration=125 / 24 + 0.02, frames=125))
    video_uploads.video_metadata(probe(duration=125 / 24, frames=125), normalized=True)
    with pytest.raises(VideoUploadError):
        video_uploads.video_metadata(probe(duration=126 / 24, frames=126), normalized=True)
    with pytest.raises(VideoUploadError):
        video_uploads.video_metadata(probe(width=5000))
    with pytest.raises(VideoUploadError):
        video_uploads.video_metadata({"streams": [], "format": {}})
    audio = probe()
    audio["streams"].append({"codec_type": "audio"})
    with pytest.raises(VideoUploadError):
        video_uploads.video_metadata(audio, normalized=True)
    variable_rate = probe()
    variable_rate["streams"][0].update(avg_frame_rate="0/0", r_frame_rate="30/1")
    assert video_uploads.video_metadata(variable_rate)["fps"] == 30


def test_probe_validates_optional_aac_audio_format():
    audio = probe()
    audio["streams"].append({"codec_type": "audio", "codec_name": "aac", "sample_rate": "32000", "channels": 2})
    assert video_uploads.video_metadata(audio, normalized=True)["has_audio"] is True
    for field, value in (("codec_name", "opus"), ("sample_rate", "48000"), ("channels", 1)):
        invalid = json.loads(json.dumps(audio))
        invalid["streams"][1][field] = value
        with pytest.raises(VideoUploadError):
            video_uploads.video_metadata(invalid, normalized=True)
    audio["streams"].append(dict(audio["streams"][1]))
    with pytest.raises(VideoUploadError):
        video_uploads.video_metadata(audio)


def test_normalization_uses_local_protocols_and_always_cleans_temporary_files(tmp_path, monkeypatch):
    commands = []
    monkeypatch.setattr(video_uploads, "probe_video", lambda path: probe())

    def run(command, timeout):
        commands.append(command)
        from pathlib import Path
        Path(command[-1]).write_bytes(VIDEO)
        return b""

    monkeypatch.setattr(video_uploads, "_run", run)
    result = video_uploads.normalize_video(b"raw", "../../source.MOV", tmp_path, 20 * 1024 * 1024)
    assert result.data == VIDEO
    command = commands[0]
    assert command[command.index("-protocol_whitelist") + 1] == "file,pipe"
    assert command[command.index("-frames:v") + 1] == "125"
    assert "0:a:0?" in command and "libx264" in command and "yuv420p" in command
    assert command[command.index("-ar") + 1] == "32000"
    assert command[command.index("-ac") + 1] == "2"
    assert list(tmp_path.iterdir()) == []

    def fail(*args):
        raise VideoUploadError("视频无法解码")

    monkeypatch.setattr(video_uploads, "probe_video", fail)
    with pytest.raises(VideoUploadError):
        video_uploads.normalize_video(b"bad", "source.mp4", tmp_path, 20 * 1024 * 1024)
    assert list(tmp_path.iterdir()) == []
    with pytest.raises(VideoUploadError):
        video_uploads.normalize_video(b"bad", "source.m3u8", tmp_path, 20 * 1024 * 1024)


def test_process_timeout_failure_missing_binary_never_expose_raw_details(monkeypatch):
    for problem in (subprocess.TimeoutExpired(["private/path"], 1), FileNotFoundError("private/path")):
        def fail(*args, **kwargs):
            raise problem
        monkeypatch.setattr(video_uploads.subprocess, "run", fail)
        with pytest.raises(VideoUploadError) as error:
            video_uploads._run(["ffprobe", "private/path"], 1)
        assert "private" not in str(error.value)
    monkeypatch.setattr(video_uploads.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=1, stdout=b"secret"))
    with pytest.raises(VideoUploadError) as error:
        video_uploads._run(["ffmpeg"], 1)
    assert "secret" not in str(error.value)
