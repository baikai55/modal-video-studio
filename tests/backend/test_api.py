from __future__ import annotations

import io
import time
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.app import create_app
from backend.config import Settings
from backend.database import now
from backend.provider import ProviderError

PASSWORD = "test-password-at-least-12"
VIDEO = b"\x00\x00\x00\x18ftypmp42" + b"0" * 64


class StubProvider:
    """Deliberately synthetic bytes are confined to unit tests."""

    def __init__(self, ready=True, pending=False, result=None):
        self.ready = ready
        self.pending = pending
        self.result = result or {"output_path": "jobs/example.mp4", "metrics": {"generation_seconds": 1.25}}
        self.submissions = []
        self.polls = []

    def configured(self):
        return self.ready

    def submit(self, payload):
        self.submissions.append(payload)
        return "fc-test-id"

    def poll(self, call_id):
        self.polls.append(call_id)
        return None if self.pending else self.result

    def download(self, output_path, target, max_bytes):
        target.write_bytes(VIDEO)
        return len(VIDEO)


@pytest.fixture
def settings(tmp_path):
    return Settings(
        data_dir=tmp_path / "data", static_dir=tmp_path / "static", admin_password=PASSWORD,
        cookie_secure=False, provider="fake", worker_enabled=False, poll_seconds=0.01,
        min_free_disk_bytes=0,
    )


@pytest.fixture
def api(settings):
    app = create_app(settings, StubProvider())
    with TestClient(app) as client:
        yield client, app


def login(client):
    response = client.post("/api/auth/login", json={"password": PASSWORD})
    assert response.status_code == 200
    return response


def create_job(client, **extra):
    return client.post("/api/jobs", json={"prompt": "雨后街道，镜头慢慢向前", "preset_id": "preview", **extra})


def wait_job(client, job_id, target="succeeded"):
    for _ in range(100):
        response = client.get(f"/api/jobs/{job_id}")
        if response.json()["status"] == target:
            return response.json()
        time.sleep(0.025)
    pytest.fail(f"Task did not become {target}: {response.json()}")


def test_authentication_cookie_logout_and_protected_files(api):
    client, app = api
    assert client.get("/api/health").json() == {"status": "ok"}
    assert client.get("/api/auth/session").json() == {"authenticated": False}
    assert client.get("/api/jobs").status_code == 401
    assert client.get("/api/uploads/" + "a" * 32).status_code == 401
    assert client.get("/api/jobs/" + "a" * 32 + "/video").status_code == 401
    assert client.post("/api/auth/login", json={"password": "wrong"}).status_code == 401
    response = login(client)
    assert "HttpOnly" in response.headers["set-cookie"]
    assert "SameSite=strict" in response.headers["set-cookie"]
    saved_cookie = client.cookies.get("mvs_session")
    assert client.get("/api/auth/session").json()["authenticated"] is True
    assert client.post("/api/auth/logout").status_code == 200
    client.cookies.set("mvs_session", saved_cookie)
    assert client.get("/api/jobs").status_code == 401


def test_login_rate_limit_and_csrf(api):
    client, _ = api
    assert client.post("/api/auth/login", json={"password": PASSWORD}, headers={"Origin": "https://evil.invalid"}).status_code == 403
    for _ in range(5):
        assert client.post("/api/auth/login", json={"password": "wrong"}).status_code == 401
    response = client.post("/api/auth/login", json={"password": PASSWORD})
    assert response.status_code == 429
    assert response.headers["retry-after"] == "900"


def test_configured_public_url_allows_proxy_origin(settings):
    with TestClient(create_app(replace(settings, public_url="https://video.example.com"), StubProvider())) as client:
        assert client.post("/api/auth/login", json={"password": PASSWORD}, headers={"Origin": "https://video.example.com"}).status_code == 200


def test_missing_provider_blocks_dispatch(settings):
    with TestClient(create_app(settings, StubProvider(ready=False))) as client:
        login(client)
        assert client.get("/api/status").json()["configured"] is False
        assert create_job(client).status_code == 503


def test_parameters_queue_limit_and_cancel(api):
    client, _ = api
    login(client)
    for values in ({"prompt": " "}, {"seed": -1}, {"seed": 1.0}, {"seed": 2**32}, {"preset_id": "huge"}, {"input_id": "../../etc/passwd"}):
        assert create_job(client, **values).status_code == 422
    assert create_job(client, input_id="a" * 32).status_code == 404
    jobs = [create_job(client).json() for _ in range(5)]
    assert create_job(client).status_code == 429
    assert client.post(f"/api/jobs/{jobs[0]['id']}/cancel").json()["status"] == "cancelled"
    assert client.delete(f"/api/jobs/{jobs[1]['id']}").status_code == 409
    assert client.delete(f"/api/jobs/{jobs[0]['id']}").json() == {"deleted": True}
    assert create_job(client).status_code == 201
    assert client.get("/api/jobs?limit=101").status_code == 422
    assert "call_id" not in jobs[0]
    assert "output_path" not in jobs[0]
    presets = client.get("/api/presets").json()["presets"]
    assert all((p["num_frames"] - 5) % 17 == 0 for p in presets)


@pytest.mark.parametrize("preset_id,width,height", [
    ("preview", 768, 512), ("standard", 960, 544), ("hd", 1344, 768),
])
def test_preset_dimensions_are_advertised_and_persisted(api, preset_id, width, height):
    client, app = api
    login(client)
    presets = {preset["id"]: preset for preset in client.get("/api/presets").json()["presets"]}
    assert set(presets) == {"preview", "standard", "hd", "fullhd", "portrait-preview", "portrait-standard", "portrait-hd", "portrait-fullhd", "square"}
    fields = ("width", "height", "num_frames", "fps")
    expected = (width, height, 124, 24)
    assert tuple(presets[preset_id][field] for field in fields) == expected
    response = create_job(client, preset_id=preset_id, seed=42)
    assert response.status_code == 201
    job = response.json()
    stored = app.state.database.job(job["id"])
    fetched = client.get(f"/api/jobs/{job['id']}").json()
    for record in (job, stored, fetched):
        assert record["preset_id"] == preset_id
        assert tuple(record[field] for field in fields) == expected
    with app.state.database.connection() as connection:
        ledger = connection.execute("SELECT preset_id FROM usage_ledger WHERE job_id=?", (job["id"],)).fetchone()
        assert ledger["preset_id"] == preset_id


def image_bytes():
    output = io.BytesIO()
    image = Image.new("RGB", (100, 50), "#0f8080")
    image.save(output, "PNG")
    return output.getvalue()


def test_upload_is_decoded_and_normalized_not_trusting_extension(api):
    client, _ = api
    login(client)
    assert client.post("/api/uploads", files={"file": ("cat.png", b"<script>bad</script>", "image/png")}).status_code == 415
    response = client.post("/api/uploads", files={"file": ("../../escape.png", image_bytes(), "image/png")})
    assert response.status_code == 201
    upload = response.json()
    assert (upload["width"], upload["height"]) == (100, 50)
    image = client.get(upload["url"])
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/jpeg"
    assert image.content.startswith(b"\xff\xd8")
    assert client.get("/api/uploads/invalid").status_code == 404
    assert create_job(client, input_id=upload["id"]).status_code == 201


def test_actual_upload_size_limit_without_relying_on_filename(settings):
    with TestClient(create_app(replace(settings, max_upload_bytes=100), StubProvider())) as client:
        login(client)
        assert client.post("/api/uploads", files={"file": ("small.png", b"x" * 101)}).status_code == 413


def test_chunked_body_cannot_bypass_actual_request_limit(api):
    client, _ = api
    login(client)
    response = client.post(
        "/api/jobs", content=iter([b"x" * 66000, b"y" * 66000]),
        headers={"Content-Type": "application/json", "Transfer-Encoding": "chunked"},
    )
    assert response.status_code == 413


def test_two_server_instances_only_one_dispatches(settings):
    first_provider, second_provider = StubProvider(pending=True), StubProvider(pending=True)
    running = replace(settings, worker_enabled=True)
    with TestClient(create_app(running, first_provider)) as first:
        login(first)
        job_id = create_job(first).json()["id"]
        wait_job(first, job_id, "running")
        with TestClient(create_app(running, second_provider)) as second:
            login(second)
            assert second.get(f"/api/jobs/{job_id}").json()["status"] == "running"
            time.sleep(0.05)
    assert len(first_provider.submissions) == 1
    assert second_provider.submissions == []


def test_job_success_range_download_and_delete(settings):
    provider = StubProvider()
    app = create_app(replace(settings, worker_enabled=True), provider)
    with TestClient(app) as client:
        login(client)
        upload = client.post("/api/uploads", files={"file": ("image.png", image_bytes())}).json()
        response = create_job(client, input_id=upload["id"], seed=42)
        job = wait_job(client, response.json()["id"])
        assert len(provider.submissions) == 1
        assert provider.submissions[0]["image_base64"]
        assert job["seed"] == 42
        assert job["metrics"] == {"generation_seconds": 1.25, "output_bytes": len(VIDEO)}
        assert "total_seconds" not in job["metrics"]  # no invented measurement
        video = client.get(job["video_url"], headers={"Range": "bytes=0-11"})
        assert video.status_code == 206
        assert video.content == VIDEO[:12]
        assert video.headers["cache-control"] == "private, no-cache, must-revalidate"
        assert "attachment" in client.get(job["download_url"]).headers["content-disposition"]
        assert client.post(f"/api/jobs/{job['id']}/cancel").status_code == 409
        assert client.delete(f"/api/jobs/{job['id']}").status_code == 200
        assert not list((settings.data_dir / "outputs").glob("*.mp4"))
        assert client.get(upload["url"]).status_code == 404


def test_running_job_resumes_after_restart_without_new_submission(settings):
    initial = create_app(settings, StubProvider())
    with TestClient(initial) as client:
        login(client)
        job_id = create_job(client).json()["id"]
    initial.state.database.update_job(job_id, status="running", started_at=now(), call_id="fc-already-started")
    provider = StubProvider()
    with TestClient(create_app(replace(settings, worker_enabled=True), provider)) as client:
        login(client)
        wait_job(client, job_id)
    assert provider.submissions == []
    assert provider.polls == ["fc-already-started"]


def test_unknown_dispatch_window_never_auto_retries(settings):
    initial = create_app(settings, StubProvider())
    with TestClient(initial) as client:
        login(client)
        job_id = create_job(client).json()["id"]
    initial.state.database.update_job(job_id, status="starting", started_at=now())
    provider = StubProvider()
    with TestClient(create_app(replace(settings, worker_enabled=True), provider)) as client:
        login(client)
        job = wait_job(client, job_id, "failed")
        assert "无法确认远端" in job["error"]
    assert provider.submissions == []


def test_malicious_provider_path_rejected_and_raw_errors_not_exposed(settings):
    provider = StubProvider(result={"output_path": "../../secret.mp4"})
    with TestClient(create_app(replace(settings, worker_enabled=True), provider)) as client:
        login(client)
        job_id = create_job(client).json()["id"]
        job = wait_job(client, job_id, "failed")
        assert "路径" in job["error"]
        assert not list((settings.data_dir / "outputs").glob("*"))


def test_static_files_cannot_escape_root(api, settings):
    client, _ = api
    settings.static_dir.mkdir()
    (settings.static_dir / "index.html").write_text("<html>studio</html>")
    (settings.static_dir.parent / "secret.txt").write_text("hidden")
    assert client.get("/").status_code == 200
    assert client.get("/nested/page").status_code == 200
    assert client.get("/%2e%2e/secret.txt").status_code == 404
    assert client.get("/api/not-found").status_code == 404
    assert client.get("/absent.js").status_code == 404


def test_html_entrypoints_revalidate_without_disabling_hashed_asset_cache(api, settings):
    client, _ = api
    settings.static_dir.mkdir()
    (settings.static_dir / "index.html").write_text('<html><script src="/assets/app-abc123.js"></script></html>')
    (settings.static_dir / "assets").mkdir()
    (settings.static_dir / "assets" / "app-abc123.js").write_text("console.log('current build');")
    for path in ("/", "/index.html", "/nested/page", "/?review=reference"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-cache, must-revalidate"
    asset = client.get("/assets/app-abc123.js")
    assert asset.status_code == 200
    assert "etag" in asset.headers
    assert "no-cache" not in asset.headers.get("cache-control", "")
    assert "no-store" not in asset.headers.get("cache-control", "")
    assert client.get("/api/health").headers["cache-control"] == "no-store"


def test_password_change_invalidates_previous_session(settings):
    with TestClient(create_app(settings, StubProvider())) as client:
        login(client)
        cookie = client.cookies.get("mvs_session")
    changed = replace(settings, admin_password="new-strong-password-123")
    with TestClient(create_app(changed, StubProvider())) as client:
        client.cookies.set("mvs_session", cookie)
        assert client.get("/api/jobs").status_code == 401
