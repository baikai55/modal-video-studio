from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import secrets
import shutil
import time
import uuid
import warnings
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from .config import PRESETS, Settings
from .billing import BillingReader
from .database import Database, now, public_job
from .provider import ModalProvider, OfflineProvider, Provider
from .request_limits import RequestLimitMiddleware
from .security import hash_password, token_digest, verify_password
from .worker import JobWorker, safe_file
from .usage import usage_report

COOKIE_NAME = "mvs_session"
TERMINAL_STATES = {"succeeded", "failed", "cancelled"}
logger = logging.getLogger("modal_video_studio.api")


class LoginBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=1, max_length=1024)


class JobBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field(min_length=1, max_length=2000)
    preset_id: Literal["preview", "standard", "hd"]
    seed: Annotated[StrictInt, Field(ge=0, le=2147483647)] | None = None
    input_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")

    @field_validator("prompt")
    @classmethod
    def nonempty_prompt(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("请输入视频描述")
        return value


def valid_id(value: str) -> None:
    if len(value) != 32 or any(char not in "0123456789abcdef" for char in value):
        raise HTTPException(404, "未找到该记录")


def create_app(settings: Settings | None = None, provider: Provider | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    settings.validate()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    (settings.data_dir / "uploads").mkdir(exist_ok=True)
    (settings.data_dir / "outputs").mkdir(exist_ok=True)
    database = Database(settings.data_dir / "studio.sqlite3", settings)
    database.initialize()
    provider = provider or (ModalProvider(settings) if settings.provider == "modal" else OfflineProvider())
    worker = JobWorker(database, provider, settings)
    billing = BillingReader(database, settings, provider)
    password_hash = settings.admin_password_hash or (
        hash_password(settings.admin_password) if settings.admin_password else ""
    )
    password_version = hashlib.sha256((settings.admin_password_hash or settings.admin_password).encode()).hexdigest()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if settings.worker_enabled:
            await worker.start()
        yield
        await worker.stop()

    app = FastAPI(title="Modal Video Studio", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.database = database
    app.state.worker = worker
    app.state.settings = settings
    app.add_middleware(RequestLimitMiddleware, max_upload_bytes=settings.max_upload_bytes)

    @app.middleware("http")
    async def boundaries(request: Request, call_next):
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            if request.url.path.startswith("/api/") and request.url.path not in {"/api/auth/login", "/api/auth/logout"}:
                if not authenticated(request):
                    return JSONResponse({"detail": "请先登录工作台"}, status_code=401)
            origin = request.headers.get("origin")
            if origin:
                parsed = urlsplit(origin)
                request_origin = f"{request.url.scheme}://{request.url.netloc}"
                allowed = {request_origin}
                if settings.public_url:
                    allowed.add(settings.public_url)
                if parsed.scheme not in {"http", "https"} or origin.rstrip("/") not in allowed:
                    return JSONResponse({"detail": "请求来源不匹配，请从本站页面操作"}, status_code=403)
            raw_size = request.headers.get("content-length")
            if raw_size:
                try:
                    too_large = int(raw_size) > settings.max_upload_bytes + 1024 * 1024
                except ValueError:
                    return JSONResponse({"detail": "请求长度无效"}, status_code=400)
                if too_large:
                    return JSONResponse({"detail": "请求文件过大，图片最多 10 MiB"}, status_code=413)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; "
            "object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        )
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        return JSONResponse({"detail": "请求参数无效，请检查描述、图片、预设和种子范围"}, status_code=422)

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception):
        logger.error("Request failed (%s)", type(exc).__name__)
        return JSONResponse({"detail": "服务暂时无法处理请求，请稍后重试"}, status_code=500)

    def authenticated(request: Request) -> bool:
        raw = request.cookies.get(COOKIE_NAME, "")
        if not raw or len(raw) > 256 or not password_hash:
            return False
        with database.connection() as connection:
            found = connection.execute(
                "SELECT 1 FROM sessions WHERE token_hash=? AND expires_at>? AND password_version=?",
                (token_digest(raw), time.time(), password_version),
            ).fetchone()
        return bool(found)

    def require_auth(request: Request) -> None:
        if not authenticated(request):
            raise HTTPException(401, "请先登录工作台")

    auth = [Depends(require_auth)]

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/auth/session")
    def session(request: Request):
        return {"authenticated": authenticated(request)}

    @app.post("/api/auth/login")
    async def login(body: LoginBody, request: Request, response: Response):
        if not password_hash:
            raise HTTPException(503, "管理员尚未配置工作台密码")
        client = request.client.host if request.client else "unknown"
        timestamp = time.time()
        with database.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("DELETE FROM login_attempts WHERE created_at < ?", (timestamp - 3600,))
            count = connection.execute(
                "SELECT COUNT(*) FROM login_attempts WHERE client=? AND created_at>?", (client, timestamp - 900)
            ).fetchone()[0]
            total = connection.execute("SELECT COUNT(*) FROM login_attempts").fetchone()[0]
            if count >= 5 or total >= 60:
                raise HTTPException(429, "尝试次数过多，请 15 分钟后重试", headers={"Retry-After": "900"})
            connection.execute("INSERT INTO login_attempts(client, created_at) VALUES (?,?)", (client, timestamp))
        verified = await asyncio.to_thread(verify_password, body.password, password_hash)
        if not verified:
            raise HTTPException(401, "密码不正确")
        token = secrets.token_urlsafe(32)
        with database.connection() as connection:
            connection.execute("DELETE FROM sessions WHERE expires_at < ? OR password_version != ?", (timestamp, password_version))
            connection.execute("DELETE FROM login_attempts WHERE client=?", (client,))
            connection.execute(
                "INSERT INTO sessions(token_hash,expires_at,password_version) VALUES (?,?,?)",
                (token_digest(token), timestamp + settings.session_seconds, password_version),
            )
        response.set_cookie(
            COOKIE_NAME, token, max_age=settings.session_seconds, httponly=True,
            secure=settings.cookie_secure, samesite="strict", path="/",
        )
        return {"authenticated": True}

    @app.post("/api/auth/logout")
    def logout(request: Request, response: Response):
        raw = request.cookies.get(COOKIE_NAME)
        if raw:
            with database.connection() as connection:
                connection.execute("DELETE FROM sessions WHERE token_hash=?", (token_digest(raw),))
        response.delete_cookie(COOKIE_NAME, path="/", secure=settings.cookie_secure, httponly=True, samesite="strict")
        return {"authenticated": False}

    @app.get("/api/status", dependencies=auth)
    def status():
        with database.connection() as connection:
            counts = dict(connection.execute("SELECT status, COUNT(*) FROM jobs GROUP BY status").fetchall())
            metrics = connection.execute("SELECT metrics FROM jobs WHERE status='succeeded'").fetchall()
        configured = provider.configured()
        if settings.provider == "fake":
            message = "离线测试模式：没有调用 GPU，不会生成真实视频。"
        elif not configured:
            message = "等待配置 Modal 凭据和部署 GPU 服务，当前不能提交生成。"
        else:
            message = "Modal 配置已载入；首次调用可能需要加载模型。连接与生成效果以实际任务为准。"
        return {
            "provider": settings.provider, "configured": configured, "model": settings.model,
            "gpu": settings.gpu, "max_concurrent": 1,
            "active_jobs": counts.get("starting", 0) + counts.get("running", 0),
            "queued_jobs": counts.get("queued", 0),
            "output_bytes": sum(int(json.loads(row[0] or "{}").get("output_bytes", 0)) for row in metrics),
            "message": message,
        }

    @app.get("/api/presets", dependencies=auth)
    def presets():
        return {"presets": PRESETS, "model": settings.model}

    @app.get("/api/usage", dependencies=auth)
    def usage(
        month: str | None = Query(default=None, pattern=r"^20\d{2}-(0[1-9]|1[0-2])$"),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ):
        return usage_report(database, settings, month, limit, offset)

    @app.get("/api/usage/billing", dependencies=auth)
    def official_billing(refresh: bool = False):
        return billing.read(refresh=refresh)

    def normalize_image(raw: bytes) -> tuple[bytes, int, int]:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(raw)) as image:
                    if image.format not in {"JPEG", "PNG", "WEBP"}:
                        raise HTTPException(415, "仅支持 PNG、JPEG 或 WebP 图片")
                    if getattr(image, "n_frames", 1) > 1:
                        raise HTTPException(415, "请上传单张静态图片")
                    if image.width * image.height > settings.max_upload_pixels:
                        raise HTTPException(413, "图片像素过大，请缩小到 2400 万像素以内")
                    image.load()
                    converted = ImageOps.exif_transpose(image).convert("RGB")
                    converted.thumbnail((4096, 4096), Image.Resampling.LANCZOS)
                    output = io.BytesIO()
                    converted.save(output, format="JPEG", quality=95, optimize=True)
                    normalized = output.getvalue()
                    if len(normalized) > settings.max_upload_bytes:
                        raise HTTPException(413, "图片处理后仍过大，请先压缩图片")
                    return normalized, converted.width, converted.height
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise HTTPException(415, "图片无法解码或尺寸超限，请上传有效的 PNG、JPEG 或 WebP") from None

    @app.post("/api/uploads", dependencies=auth, status_code=201)
    async def upload(file: UploadFile = File(...)):
        try:
            raw = await file.read(settings.max_upload_bytes + 1)
            if not raw or len(raw) > settings.max_upload_bytes:
                raise HTTPException(413, "图片为空或超过 10 MiB")
            normalized, width, height = await asyncio.to_thread(normalize_image, raw)
            upload_id = uuid.uuid4().hex
            path = settings.data_dir / "uploads" / f"{upload_id}.jpg"
            with database.connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                used = connection.execute("SELECT COALESCE(SUM(bytes),0) FROM uploads").fetchone()[0]
                if used + len(normalized) > settings.max_upload_storage_bytes:
                    raise HTTPException(409, "上传图片存储已满，请清理历史任务或联系管理员")
                if shutil.disk_usage(settings.data_dir).free < settings.min_free_disk_bytes + len(normalized):
                    raise HTTPException(507, "服务器磁盘空间不足")
                path.write_bytes(normalized)
                try:
                    connection.execute(
                        "INSERT INTO uploads VALUES (?,?,?,?,?,?)",
                        (upload_id, f"uploads/{upload_id}.jpg", width, height, len(normalized), now()),
                    )
                except BaseException:
                    path.unlink(missing_ok=True)
                    raise
            return {"id": upload_id, "url": f"/api/uploads/{upload_id}", "width": width, "height": height}
        finally:
            await file.close()

    @app.get("/api/uploads/{upload_id}", dependencies=auth)
    def uploaded_file(upload_id: str):
        valid_id(upload_id)
        with database.connection() as connection:
            row = connection.execute("SELECT path FROM uploads WHERE id=?", (upload_id,)).fetchone()
        if not row:
            raise HTTPException(404, "未找到图片")
        path = safe_file(settings.data_dir, row["path"])
        if not path.is_file():
            raise HTTPException(404, "图片文件已不存在")
        return FileResponse(path, media_type="image/jpeg")

    @app.post("/api/jobs", dependencies=auth, status_code=201)
    def create_job(body: JobBody):
        if not provider.configured():
            raise HTTPException(503, "Modal 尚未配置，暂时不能提交生成")
        preset = next(preset for preset in PRESETS if preset["id"] == body.preset_id)
        job_id = uuid.uuid4().hex
        seed = body.seed if body.seed is not None else secrets.randbelow(2147483648)
        with database.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            queued = connection.execute("SELECT COUNT(*) FROM jobs WHERE status='queued'").fetchone()[0]
            if queued >= settings.max_queue:
                raise HTTPException(429, "队列已满，请等待现有任务完成后再提交")
            if body.input_id and not connection.execute("SELECT 1 FROM uploads WHERE id=?", (body.input_id,)).fetchone():
                raise HTTPException(404, "输入图片不存在，请重新上传")
            connection.execute(
                """INSERT INTO jobs(id,status,prompt,preset_id,seed,input_id,created_at,width,height,num_frames,fps)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (job_id, "queued", body.prompt, body.preset_id, seed, body.input_id, now(),
                 preset["width"], preset["height"], preset["num_frames"], preset["fps"]),
            )
            database.record_usage(connection, connection.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())
        return public_job(database.job(job_id))

    @app.get("/api/jobs", dependencies=auth)
    def list_jobs(limit: int = Query(default=30, ge=1, le=100)):
        with database.connection() as connection:
            rows = connection.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return {"jobs": [public_job(dict(row)) for row in rows]}

    def get_job_or_404(job_id: str) -> dict:
        valid_id(job_id)
        row = database.job(job_id)
        if not row:
            raise HTTPException(404, "未找到该任务")
        return row

    @app.get("/api/jobs/{job_id}", dependencies=auth)
    def get_job(job_id: str):
        return public_job(get_job_or_404(job_id))

    @app.post("/api/jobs/{job_id}/cancel", dependencies=auth)
    def cancel_job(job_id: str):
        valid_id(job_id)
        with database.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT status FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row:
                raise HTTPException(404, "未找到该任务")
            if row["status"] != "queued":
                raise HTTPException(409, "只能取消尚未开始的排队任务，运行中的任务不能在此即时停止")
            connection.execute("UPDATE jobs SET status='cancelled',completed_at=? WHERE id=?", (now(), job_id))
            database.record_usage(connection, connection.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())
        return public_job(database.job(job_id))

    @app.delete("/api/jobs/{job_id}", dependencies=auth)
    def delete_job(job_id: str):
        valid_id(job_id)
        cleanup_paths = []
        with database.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row:
                raise HTTPException(404, "未找到该任务")
            if row["status"] not in TERMINAL_STATES:
                raise HTTPException(409, "任务尚未结束，请先等待完成或取消排队")
            if row["output_path"]:
                cleanup_paths.append(safe_file(settings.data_dir, row["output_path"]))
            database.record_usage(connection, row)
            connection.execute("UPDATE usage_ledger SET deleted=1 WHERE job_id=?", (job_id,))
            connection.execute("DELETE FROM jobs WHERE id=?", (job_id,))
            if row["input_id"] and not connection.execute("SELECT 1 FROM jobs WHERE input_id=?", (row["input_id"],)).fetchone():
                upload_row = connection.execute("SELECT path FROM uploads WHERE id=?", (row["input_id"],)).fetchone()
                if upload_row:
                    cleanup_paths.append(safe_file(settings.data_dir, upload_row["path"]))
                    connection.execute("DELETE FROM uploads WHERE id=?", (row["input_id"],))
        for path in cleanup_paths:
            path.unlink(missing_ok=True)
        return {"deleted": True}

    def video_file(job_id: str) -> Path:
        row = get_job_or_404(job_id)
        if row["status"] != "succeeded" or not row["output_path"]:
            raise HTTPException(409, "视频尚未生成完成")
        path = safe_file(settings.data_dir, row["output_path"])
        if not path.is_file():
            raise HTTPException(404, "视频文件已不存在")
        return path

    @app.get("/api/jobs/{job_id}/video", dependencies=auth)
    def play_video(job_id: str):
        return FileResponse(video_file(job_id), media_type="video/mp4", content_disposition_type="inline")

    @app.get("/api/jobs/{job_id}/download", dependencies=auth)
    def download_video(job_id: str):
        return FileResponse(video_file(job_id), media_type="video/mp4", filename=f"h3-{job_id[:8]}.mp4")

    @app.get("/{full_path:path}", include_in_schema=False)
    def frontend(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(404, "接口不存在")
        static_root = settings.static_dir.resolve()
        path = (static_root / full_path).resolve()
        if not path.is_relative_to(static_root):
            raise HTTPException(404, "页面不存在")
        if path.is_file():
            return FileResponse(path)
        if full_path and Path(full_path).suffix:
            raise HTTPException(404, "文件不存在")
        index = static_root / "index.html"
        if index.is_file():
            return FileResponse(index)
        return HTMLResponse("<html lang='zh-CN'><meta charset='utf-8'><title>视频工作台</title><p>服务已启动，前端资源尚未构建。</p></html>", status_code=503)

    return app


app = create_app()
