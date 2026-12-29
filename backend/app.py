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
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator, model_validator

from .config import PRESETS, Settings
from gpu.image_workflow import IMAGE_MODE, IMAGE_MODES, IMAGE_PRESETS, H3_IMAGE_PRESETS, IMAGE_WORKFLOW, IMAGE_WORKFLOWS, H3_IMAGE_WORKFLOW, MAX_IMAGE_REFERENCE_IMAGES, MAX_PROMPT_LENGTH, image_presets, image_size_options, image_parameter_options, normalize_image_parameters, validate_image_lora_references, validate_image_size, auto_image_size
from gpu.options import ALL_MODES, ORIGINAL, REFERENCE_WORKFLOWS, WORKFLOWS, validate_workflow
from .billing import BillingReader
from .database import Database, now, public_job, referenced_upload_ids
from .provider import ModalProvider, OfflineProvider, Provider
from .request_limits import RequestLimitMiddleware, request_limit
from .generation import DEFAULT_DURATION_SECONDS, MIN_DURATION_SECONDS, MAX_DURATION_SECONDS, GenerationMode, MAX_REFERENCE_IMAGES, REFERENCE_MODES, frames_for_duration, selected_uploads, validate_selection
from .video_uploads import VideoUploadError, normalize_video
from .security import hash_password, token_digest, verify_password
from .worker import JobWorker, safe_file
from .usage import usage_report

COOKIE_NAME = "mvs_session"
TERMINAL_STATES = {"succeeded", "failed", "cancelled"}
MIN_SHARE_KEY_LENGTH = 4
MAX_SHARE_KEY_LENGTH = 128
MEDIA_CACHE_CONTROL = "private, no-cache, must-revalidate"
logger = logging.getLogger("modal_video_studio.api")


class LoginBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str | None = Field(default=None, min_length=1, max_length=1024)
    key: str | None = Field(default=None, min_length=MIN_SHARE_KEY_LENGTH, max_length=MAX_SHARE_KEY_LENGTH)

    @model_validator(mode="after")
    def one_credential(self):
        if (self.password is None) == (self.key is None):
            raise ValueError("请填写管理员密码或分享 Key，不能同时填写")
        return self


def share_name(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if not value:
        raise ValueError("请填写 Key 备注")
    return value


def share_secret(value: str | None) -> str | None:
    if value is not None and any(char.isspace() for char in value):
        raise ValueError("Key 不能包含空白字符")
    return value


class ShareKeyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    key: str = Field(min_length=MIN_SHARE_KEY_LENGTH, max_length=MAX_SHARE_KEY_LENGTH)
    _name = field_validator("name")(share_name)
    _key = field_validator("key")(share_secret)


class ShareKeyPatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=80)
    key: str | None = Field(default=None, min_length=MIN_SHARE_KEY_LENGTH, max_length=MAX_SHARE_KEY_LENGTH)
    enabled: StrictBool | None = None
    _name = field_validator("name")(share_name)
    _key = field_validator("key")(share_secret)

    @model_validator(mode="after")
    def has_change(self):
        if not any(value is not None for value in (self.name, self.key, self.enabled)):
            raise ValueError("请填写需要修改的内容")
        return self


class JobBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field(min_length=1, max_length=MAX_PROMPT_LENGTH)
    preset_id: str = Field(min_length=1, max_length=40)
    width: StrictInt | None = None
    height: StrictInt | None = None
    workflow: str = ORIGINAL
    gpu: str | None = None
    image_parameters: dict[str, object] | None = None
    duration_seconds: Annotated[StrictInt, Field(ge=MIN_DURATION_SECONDS, le=MAX_DURATION_SECONDS)] = DEFAULT_DURATION_SECONDS
    seed: Annotated[StrictInt, Field(ge=0, le=2147483647)] | None = None
    input_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    mode: GenerationMode | None = None
    end_input_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    reference_image_ids: list[Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]] = Field(default_factory=list, max_length=MAX_IMAGE_REFERENCE_IMAGES)
    reference_video_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    reference_video_use_audio: StrictBool = False

    @model_validator(mode="after")
    def matching_inputs(self):
        self.mode = self.mode or ("image" if self.input_id else "text")
        validate_workflow(self.workflow, self.mode)
        validate_selection(self.mode, self.input_id, self.end_input_id, self.reference_image_ids, self.reference_video_id, workflow=self.workflow)
        if self.mode in IMAGE_MODES:
            self.image_parameters = normalize_image_parameters(self.workflow, self.mode, self.image_parameters)
            validate_image_lora_references(self.workflow, self.image_parameters, len(self.reference_image_ids))
        elif self.image_parameters is not None:
            raise ValueError("视频任务不支持生图参数")
        presets = image_presets(self.workflow) if self.mode in IMAGE_MODES else PRESETS
        if self.mode in IMAGE_MODES and self.preset_id == "image-custom":
            validate_image_size(self.workflow, self.width, self.height)
        elif self.width is not None or self.height is not None:
            raise ValueError("只有自定义图片尺寸可以提交宽高")
        elif not (self.mode in IMAGE_MODES and self.preset_id == "image-auto") and not any(preset["id"] == self.preset_id for preset in presets):
            raise ValueError("生成规格与生成方式不匹配，请重新选择")
        if self.mode in IMAGE_MODES and self.duration_seconds != DEFAULT_DURATION_SECONDS:
            raise ValueError("生图不支持视频时长")
        if self.reference_video_use_audio and (self.mode not in REFERENCE_MODES or not self.reference_video_id):
            raise ValueError("原声参考需要选择含声音的参考视频")
        return self

    @field_validator("prompt")
    @classmethod
    def nonempty_prompt(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("请输入画面描述")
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
    app.add_middleware(RequestLimitMiddleware, max_upload_bytes=settings.max_upload_bytes,
                       max_video_upload_bytes=settings.max_video_upload_bytes)
    video_slots = asyncio.Semaphore(1)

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
                    length = int(raw_size)
                    if length < 0:
                        raise ValueError
                    too_large = length > request_limit(request.url.path, settings.max_upload_bytes, settings.max_video_upload_bytes)
                except ValueError:
                    return JSONResponse({"detail": "请求长度无效"}, status_code=400)
                if too_large:
                    return JSONResponse({"detail": f"请求内容过大：图片最多 10 MiB，视频最多 50 MiB，描述最多 {MAX_PROMPT_LENGTH} 字"}, status_code=413)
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
            response.headers.setdefault("Cache-Control", "no-store")
        elif response.headers.get("content-type", "").startswith("text/html"):
            response.headers["Cache-Control"] = "no-cache, must-revalidate"
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        if request.url.path == "/api/auth/login":
            message = "请填写管理员密码或4–128位分享 Key，不能同时填写"
        elif request.url.path.startswith("/api/share-keys"):
            message = "备注需1–80个字符，Key需4–128个非空白字符；修改时请填写至少一项"
        else:
            message = "请求参数无效，请检查描述、生成方式、素材组合、预设、种子和生图参数范围"
            for error in exc.errors():
                reason = error.get("ctx", {}).get("error")
                if isinstance(reason, ValueError) and str(reason).startswith(("生图参数", "当前模型或模式不支持这些生图参数", "负面提示词", "视频任务不支持生图参数")):
                    message = str(reason)
                    break
        return JSONResponse({"detail": message}, status_code=422)

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception):
        logger.error("Request failed (%s)", type(exc).__name__)
        return JSONResponse({"detail": "服务暂时无法处理请求，请稍后重试"}, status_code=500)

    def current_identity(request: Request) -> dict | None:
        raw = request.cookies.get(COOKIE_NAME, "")
        if not raw or len(raw) > 256 or not password_hash:
            return None
        with database.connection() as connection:
            row = connection.execute(
                """SELECT sessions.share_key_id, sessions.password_version,
                          share_keys.name, share_keys.enabled, share_keys.key_hash
                   FROM sessions LEFT JOIN share_keys ON share_keys.id=sessions.share_key_id
                   WHERE token_hash=? AND expires_at>?""",
                (token_digest(raw), time.time()),
            ).fetchone()
        if not row:
            return None
        if row["share_key_id"] is None:
            if row["password_version"] != password_version:
                return None
            return {"role": "admin", "name": "管理员", "share_key_id": None}
        if not row["enabled"] or row["password_version"] != row["key_hash"]:
            return None
        return {"role": "guest", "name": row["name"], "share_key_id": row["share_key_id"]}

    def authenticated(request: Request) -> bool:
        return current_identity(request) is not None

    def require_auth(request: Request) -> dict:
        identity = current_identity(request)
        if identity is None:
            raise HTTPException(401, "请先登录工作台")
        return identity

    def require_admin(identity: dict = Depends(require_auth)) -> dict:
        if identity["role"] != "admin":
            raise HTTPException(403, "仅管理员可以使用此功能")
        return identity

    def can_access(row: dict, identity: dict) -> bool:
        return identity["role"] == "admin" or row["share_key_id"] == identity["share_key_id"]

    def check_share_key(connection, share_key_id: str | None) -> None:
        if share_key_id is not None and not connection.execute(
            "SELECT 1 FROM share_keys WHERE id=? AND enabled=1", (share_key_id,)
        ).fetchone():
            raise HTTPException(401, "分享 Key 已失效，请重新登录")

    auth = [Depends(require_auth)]
    admin = [Depends(require_admin)]

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/auth/session")
    def session(request: Request):
        identity = current_identity(request)
        if identity is None:
            return {"authenticated": False}
        return {"authenticated": True, "role": identity["role"], "name": identity["name"]}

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
        share_key_id = None
        identity_name = "管理员"
        session_version = password_version
        if body.password is not None:
            verified = await asyncio.to_thread(verify_password, body.password, password_hash)
        else:
            with database.connection() as connection:
                share_key = connection.execute(
                    "SELECT id,name,key_hash FROM share_keys WHERE key_hash=? AND enabled=1",
                    (token_digest(body.key),),
                ).fetchone()
            verified = share_key is not None
            if verified:
                share_key_id = share_key["id"]
                identity_name = share_key["name"]
                session_version = share_key["key_hash"]
        if not verified:
            message = "密码不正确" if body.password is not None else "Key 不正确或已被禁用"
            raise HTTPException(401, message)
        token = secrets.token_urlsafe(32)
        with database.connection() as connection:
            connection.execute("DELETE FROM sessions WHERE expires_at < ? OR (share_key_id IS NULL AND password_version != ?)", (timestamp, password_version))
            connection.execute("DELETE FROM login_attempts WHERE client=?", (client,))
            if share_key_id is not None and not connection.execute(
                "SELECT 1 FROM share_keys WHERE id=? AND enabled=1 AND key_hash=?",
                (share_key_id, session_version),
            ).fetchone():
                raise HTTPException(401, "分享 Key 已失效，请重新登录")
            connection.execute(
                "INSERT INTO sessions(token_hash,expires_at,password_version,share_key_id) VALUES (?,?,?,?)",
                (token_digest(token), timestamp + settings.session_seconds, session_version, share_key_id),
            )
        response.set_cookie(
            COOKIE_NAME, token, max_age=settings.session_seconds, httponly=True,
            secure=settings.cookie_secure, samesite="strict", path="/",
        )
        return {"authenticated": True, "role": "admin" if share_key_id is None else "guest", "name": identity_name}

    @app.post("/api/auth/logout")
    def logout(request: Request, response: Response):
        raw = request.cookies.get(COOKIE_NAME)
        if raw:
            with database.connection() as connection:
                connection.execute("DELETE FROM sessions WHERE token_hash=?", (token_digest(raw),))
        response.delete_cookie(COOKIE_NAME, path="/", secure=settings.cookie_secure, httponly=True, samesite="strict")
        return {"authenticated": False}

    @app.get("/api/share-keys", dependencies=admin)
    def list_share_keys():
        with database.connection() as connection:
            rows = connection.execute("SELECT id,name,enabled,created_at FROM share_keys ORDER BY created_at DESC").fetchall()
        return {"keys": [{**dict(row), "enabled": bool(row["enabled"])} for row in rows]}

    @app.post("/api/share-keys", dependencies=admin, status_code=201)
    def create_share_key(body: ShareKeyBody):
        key_id = uuid.uuid4().hex
        created_at = now()
        digest = token_digest(body.key)
        with database.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if connection.execute("SELECT 1 FROM share_keys WHERE key_hash=?", (digest,)).fetchone():
                raise HTTPException(409, "这个 Key 已经存在，请换一个")
            connection.execute("INSERT INTO share_keys(id,name,key_hash,created_at) VALUES (?,?,?,?)",
                               (key_id, body.name, digest, created_at))
        return {"id": key_id, "name": body.name, "enabled": True, "created_at": created_at}

    @app.patch("/api/share-keys/{key_id}", dependencies=admin)
    def update_share_key(key_id: str, body: ShareKeyPatchBody):
        valid_id(key_id)
        with database.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if not connection.execute("SELECT 1 FROM share_keys WHERE id=?", (key_id,)).fetchone():
                raise HTTPException(404, "未找到该 Key")
            if body.name is not None:
                connection.execute("UPDATE share_keys SET name=? WHERE id=?", (body.name, key_id))
            if body.key is not None:
                digest = token_digest(body.key)
                if connection.execute("SELECT 1 FROM share_keys WHERE key_hash=? AND id!=?", (digest, key_id)).fetchone():
                    raise HTTPException(409, "这个 Key 已经存在，请换一个")
                connection.execute("UPDATE share_keys SET key_hash=? WHERE id=?", (digest, key_id))
            if body.enabled is not None:
                connection.execute("UPDATE share_keys SET enabled=? WHERE id=?", (int(body.enabled), key_id))
            if body.key is not None or body.enabled is False:
                connection.execute("DELETE FROM sessions WHERE share_key_id=?", (key_id,))
            row = connection.execute("SELECT id,name,enabled,created_at FROM share_keys WHERE id=?", (key_id,)).fetchone()
        return {**dict(row), "enabled": bool(row["enabled"])}

    @app.delete("/api/share-keys/{key_id}", dependencies=admin)
    def delete_share_key(key_id: str):
        valid_id(key_id)
        with database.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if not connection.execute("SELECT 1 FROM share_keys WHERE id=?", (key_id,)).fetchone():
                raise HTTPException(404, "未找到该 Key")
            connection.execute("DELETE FROM sessions WHERE share_key_id=?", (key_id,))
            connection.execute("UPDATE jobs SET share_key_id=NULL WHERE share_key_id=?", (key_id,))
            connection.execute("UPDATE uploads SET share_key_id=NULL WHERE share_key_id=?", (key_id,))
            connection.execute("DELETE FROM share_keys WHERE id=?", (key_id,))
        return {"deleted": True}

    @app.get("/api/status", dependencies=auth)
    def status(identity: dict = Depends(require_auth)):
        with database.connection() as connection:
            counts = dict(connection.execute("SELECT status, COUNT(*) FROM jobs GROUP BY status").fetchall())
            metrics = connection.execute("SELECT metrics FROM jobs WHERE status='succeeded' AND (? OR share_key_id=?)",
                                         (identity["role"] == "admin", identity["share_key_id"])).fetchall()
        configured = provider.configured()
        if settings.provider == "fake":
            message = "离线测试模式：没有调用 GPU，不会生成真实作品。"
        elif not configured:
            message = "等待配置 Modal 凭据和部署 GPU 服务，当前不能提交生成。"
        else:
            message = "Modal 配置已载入；首次调用可能需要加载模型。连接与生成效果以实际任务为准。"
        return {
            "provider": settings.provider, "configured": configured, "model": settings.model,
            "gpu": settings.gpu, "max_concurrent": 1,
            "active_jobs": sum(counts.get(state, 0) for state in ("starting", "running", "recovering")),
            "queued_jobs": counts.get("queued", 0),
            "output_bytes": sum(int(json.loads(row[0] or "{}").get("output_bytes", 0)) for row in metrics),
            "message": message,
        }

    @app.get("/api/presets", dependencies=auth)
    def presets():
        workflows = []
        for key, label in WORKFLOWS.items():
            # 原版 PyTorch 工作流不再作为新任务选项；注册表保留它，
            # 历史任务的校验、派发和结果回放仍使用 original。
            if key == ORIGINAL:
                continue
            if key not in {ORIGINAL, *IMAGE_WORKFLOWS} and not settings.sage_image_id:
                continue
            modes = [mode for mode in ALL_MODES if mode != IMAGE_MODE]
            if key in IMAGE_WORKFLOWS:
                modes = sorted(IMAGE_MODES)
            elif key in REFERENCE_WORKFLOWS:
                modes = sorted(REFERENCE_MODES)
            workflows.append({"id": key, "label": label, "modes": modes})
        return {"presets": PRESETS, "image_presets": IMAGE_PRESETS, "h3_image_presets": H3_IMAGE_PRESETS,
                "image_size_options": {key: image_size_options(key) for key in IMAGE_WORKFLOWS}, "model": settings.model, "workflows": workflows,
                "image_parameter_options": {key: image_parameter_options(key) for key in IMAGE_WORKFLOWS},
                "gpus": settings.selectable_gpus, "default_gpu": settings.gpu}

    @app.get("/api/usage", dependencies=admin)
    def usage(
        month: str | None = Query(default=None, pattern=r"^20\d{2}-(0[1-9]|1[0-2])$"),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ):
        return usage_report(database, settings, month, limit, offset)

    @app.get("/api/usage/billing", dependencies=admin)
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

    def save_upload(data: bytes, width: int, height: int, *, kind: str = "image",
                    duration: float | None = None, fps: float | None = None, num_frames: int | None = None,
                    has_audio: bool = False, share_key_id: str | None) -> dict:
        upload_id = uuid.uuid4().hex
        suffix = ".mp4" if kind == "video" else ".jpg"
        relative = f"uploads/{upload_id}{suffix}"
        path = settings.data_dir / relative
        try:
            with database.connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                check_share_key(connection, share_key_id)
                used = connection.execute("SELECT COALESCE(SUM(bytes),0) FROM uploads").fetchone()[0]
                if used + len(data) > settings.max_upload_storage_bytes:
                    raise HTTPException(409, "上传素材空间已满，请到作品页清理闲置素材，或删除不再需要的作品")
                if shutil.disk_usage(settings.data_dir).free < settings.min_free_disk_bytes + len(data):
                    raise HTTPException(507, "服务器磁盘空间不足")
                path.write_bytes(data)
                connection.execute(
                    """INSERT INTO uploads(id,path,width,height,bytes,created_at,kind,duration,fps,num_frames,has_audio,share_key_id)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (upload_id, relative, width, height, len(data), now(), kind, duration, fps, num_frames, int(has_audio), share_key_id),
                )
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return {"id": upload_id, "url": f"/api/uploads/{upload_id}", "width": width, "height": height,
                "kind": kind, "duration": duration, "fps": fps, "num_frames": num_frames, "bytes": len(data), "has_audio": has_audio}

    @app.post("/api/uploads", dependencies=auth, status_code=201)
    async def upload(file: UploadFile = File(...), identity: dict = Depends(require_auth)):
        try:
            raw = await file.read(settings.max_upload_bytes + 1)
            if not raw or len(raw) > settings.max_upload_bytes:
                raise HTTPException(413, "图片为空或超过 10 MiB")
            normalized, width, height = await asyncio.to_thread(normalize_image, raw)
            return await asyncio.to_thread(save_upload, normalized, width, height, share_key_id=identity["share_key_id"])
        finally:
            await file.close()

    @app.post("/api/uploads/video", dependencies=auth, status_code=201)
    async def upload_video(file: UploadFile = File(...), identity: dict = Depends(require_auth)):
        try:
            if video_slots.locked():
                raise HTTPException(429, "正在处理另一个参考视频，请稍后再上传")
            async with video_slots:
                raw = await file.read(settings.max_video_upload_bytes + 1)
                if not raw or len(raw) > settings.max_video_upload_bytes:
                    raise HTTPException(413, "视频为空或超过 50 MiB")
                if shutil.disk_usage(settings.data_dir).free < settings.min_free_disk_bytes + len(raw) + settings.max_normalized_video_bytes:
                    raise HTTPException(507, "服务器磁盘空间不足")
                try:
                    normalized = await asyncio.to_thread(normalize_video, raw, file.filename or "",
                                                         settings.data_dir / "scratch", settings.max_normalized_video_bytes)
                except VideoUploadError as exc:
                    raise HTTPException(exc.status_code, str(exc)) from None
                return await asyncio.to_thread(save_upload, normalized.data, normalized.width, normalized.height,
                                               kind="video", duration=normalized.duration,
                                               fps=normalized.fps, num_frames=normalized.num_frames, has_audio=normalized.has_audio,
                                               share_key_id=identity["share_key_id"])
        finally:
            await file.close()

    @app.get("/api/uploads/unused", dependencies=auth)
    def unused_uploads(identity: dict = Depends(require_auth)):
        with database.connection() as connection:
            connection.execute("BEGIN")
            used_ids = referenced_upload_ids(connection)
            rows = connection.execute("""SELECT id,kind,width,height,bytes,created_at FROM uploads
                                         WHERE share_key_id IS ? ORDER BY created_at DESC,id DESC""",
                                      (identity["share_key_id"],))
            return {"uploads": [dict(row) for row in rows if row["id"] not in used_ids]}

    @app.delete("/api/uploads/{upload_id}", dependencies=auth)
    def delete_unused_upload(upload_id: str, identity: dict = Depends(require_auth)):
        valid_id(upload_id)
        with database.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT path FROM uploads WHERE id=? AND share_key_id IS ?",
                                     (upload_id, identity["share_key_id"])).fetchone()
            if not row:
                raise HTTPException(404, "未找到该素材")
            if upload_id in referenced_upload_ids(connection):
                raise HTTPException(409, "已有任务使用这份素材，请保留")
            path = safe_file(settings.data_dir, row["path"])
            connection.execute("DELETE FROM uploads WHERE id=?", (upload_id,))
            path.unlink(missing_ok=True)
        return {"deleted": True}

    @app.get("/api/uploads/{upload_id}", dependencies=auth)
    def uploaded_file(upload_id: str, identity: dict = Depends(require_auth)):
        valid_id(upload_id)
        with database.connection() as connection:
            row = connection.execute("SELECT path,kind,share_key_id FROM uploads WHERE id=?", (upload_id,)).fetchone()
        if not row or not can_access(row, identity):
            raise HTTPException(404, "未找到素材")
        path = safe_file(settings.data_dir, row["path"])
        if not path.is_file():
            raise HTTPException(404, "素材文件已不存在")
        return FileResponse(path, media_type="video/mp4" if row["kind"] == "video" else "image/jpeg",
                            content_disposition_type="inline")

    @app.post("/api/jobs", dependencies=auth, status_code=201)
    def create_job(body: JobBody, identity: dict = Depends(require_auth)):
        if not provider.configured():
            raise HTTPException(503, "Modal 尚未配置，暂时不能提交生成")
        is_image = body.mode in IMAGE_MODES
        presets = image_presets(body.workflow) if is_image else PRESETS
        preset = None if is_image and body.preset_id in {"image-auto", "image-custom"} else next(preset for preset in presets if preset["id"] == body.preset_id)
        gpu = settings.gpu if body.gpu is None else body.gpu
        if gpu not in settings.selectable_gpus:
            raise HTTPException(422, "请选择可用显卡")
        if is_image and gpu not in {"L40S", "H100"}:
            raise HTTPException(422, "生图仅支持 L40S 或 H100")
        if body.workflow == H3_IMAGE_WORKFLOW and gpu != "H100":
            raise HTTPException(422, "H3-Image 需要 H100 显卡")
        if body.workflow not in {ORIGINAL, *IMAGE_WORKFLOWS} and (not settings.sage_image_id or gpu not in {"L40S", "H100"}):
            raise HTTPException(422, "该加速工作流需要已部署 SageAttention 的 L40S 或 H100")
        job_id = uuid.uuid4().hex
        seed = body.seed if body.seed is not None else secrets.randbelow(2147483648)
        with database.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            check_share_key(connection, identity["share_key_id"])
            queued = connection.execute("SELECT COUNT(*) FROM jobs WHERE status='queued'").fetchone()[0]
            if queued >= settings.max_queue:
                raise HTTPException(429, "队列已满，请等待现有任务完成后再提交")
            first_reference_size = None
            for upload_id, kind in selected_uploads(body.model_dump()):
                upload = connection.execute("SELECT kind,path,has_audio,share_key_id,width,height FROM uploads WHERE id=?", (upload_id,)).fetchone()
                if not upload or not can_access(upload, identity) or not safe_file(settings.data_dir, upload["path"]).is_file():
                    raise HTTPException(404, "输入素材不存在，请重新上传")
                if upload["kind"] != kind:
                    raise HTTPException(422, "素材类型不匹配，请在图片位置选择图片、视频位置选择视频")
                if kind == "video" and body.reference_video_use_audio and not upload["has_audio"]:
                    raise HTTPException(422, "参考视频没有音轨，请关闭原声参考或上传含声音的视频")
                if body.reference_image_ids and upload_id == body.reference_image_ids[0]:
                    first_reference_size = (upload["width"], upload["height"])
            if preset is None:
                try:
                    width, height = auto_image_size(body.workflow, first_reference_size) if body.preset_id == "image-auto" else (body.width, body.height)
                    validate_image_size(body.workflow, width, height)
                except ValueError as exc:
                    raise HTTPException(422, str(exc)) from None
                preset = {"width": width, "height": height, "fps": 1}
            connection.execute(
                """INSERT INTO jobs(id,status,prompt,preset_id,seed,input_id,created_at,width,height,num_frames,fps,
                mode,end_input_id,reference_image_ids,reference_video_id,reference_video_use_audio,share_key_id,workflow,gpu,image_parameters)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (job_id, "queued", body.prompt, body.preset_id, seed, body.input_id, now(),
                 preset["width"], preset["height"], 1 if is_image else frames_for_duration(body.duration_seconds), preset["fps"], body.mode,
                 body.end_input_id, json.dumps(body.reference_image_ids), body.reference_video_id, int(body.reference_video_use_audio),
                 identity["share_key_id"], body.workflow, gpu, json.dumps(body.image_parameters) if is_image else None),
            )
            database.record_usage(connection, connection.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())
        return public_job(database.job(job_id))

    @app.get("/api/jobs", dependencies=auth)
    def list_jobs(limit: int = Query(default=30, ge=1, le=100), before: str | None = Query(default=None, max_length=80),
                  identity: dict = Depends(require_auth)):
        cursor_time, cursor_id = "", ""
        if before is not None:
            cursor_time, _, cursor_id = before.partition("|")
            try:
                datetime.fromisoformat(cursor_time)
            except ValueError:
                raise HTTPException(422, "作品分页位置无效") from None
            if len(cursor_id) != 32 or any(c not in "0123456789abcdef" for c in cursor_id):
                raise HTTPException(422, "作品分页位置无效")
        with database.connection() as connection:
            rows = connection.execute("""SELECT jobs.*, COALESCE(uploads.has_audio,0) AS reference_video_has_audio,
                                              share_keys.name AS owner_name
                                       FROM jobs LEFT JOIN uploads ON uploads.id=jobs.reference_video_id
                                       LEFT JOIN share_keys ON share_keys.id=jobs.share_key_id
                                       WHERE (? OR jobs.share_key_id=?)
                                         AND (? IS NULL OR (jobs.created_at,jobs.id) < (?,?))
                                       ORDER BY jobs.created_at DESC,jobs.id DESC LIMIT ?""",
                                      (identity["role"] == "admin", identity["share_key_id"], before, cursor_time, cursor_id, limit + 1)).fetchall()
        page = [public_job(dict(row)) for row in rows[:limit]]
        cursor = f"{page[-1]['created_at']}|{page[-1]['id']}" if len(rows) > limit else None
        return {"jobs": page, "next_cursor": cursor}

    def get_job_or_404(job_id: str, identity: dict) -> dict:
        valid_id(job_id)
        row = database.job(job_id)
        if not row or not can_access(row, identity):
            raise HTTPException(404, "未找到该任务")
        return row

    @app.get("/api/jobs/{job_id}", dependencies=auth)
    def get_job(job_id: str, identity: dict = Depends(require_auth)):
        return public_job(get_job_or_404(job_id, identity))

    @app.post("/api/jobs/{job_id}/recover", dependencies=auth, status_code=202)
    def recover_job(job_id: str, identity: dict = Depends(require_auth)):
        valid_id(job_id)
        with database.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT status,call_id,share_key_id FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row or not can_access(row, identity):
                raise HTTPException(404, "未找到该任务")
            if row["status"] != "failed" or not row["call_id"]:
                raise HTTPException(409, "仅可取回已派发且标为失败的原任务")
            if not provider.configured():
                raise HTTPException(503, "Modal 尚未配置，暂时无法取回作品")
            connection.execute("UPDATE jobs SET status='recovering',completed_at=NULL,error=NULL WHERE id=?", (job_id,))
            database.record_usage(connection, connection.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())
        return public_job(get_job_or_404(job_id, identity))

    @app.post("/api/jobs/{job_id}/cancel", dependencies=auth)
    def cancel_job(job_id: str, identity: dict = Depends(require_auth)):
        valid_id(job_id)
        with database.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT status,share_key_id FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row or not can_access(row, identity):
                raise HTTPException(404, "未找到该任务")
            if row["status"] != "queued":
                raise HTTPException(409, "只能取消尚未开始的排队任务，运行中的任务不能在此即时停止")
            connection.execute("UPDATE jobs SET status='cancelled',completed_at=? WHERE id=?", (now(), job_id))
            database.record_usage(connection, connection.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())
        return public_job(database.job(job_id))

    @app.delete("/api/jobs/{job_id}", dependencies=auth)
    def delete_job(job_id: str, identity: dict = Depends(require_auth)):
        valid_id(job_id)
        cleanup_paths = []
        with database.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row or not can_access(row, identity):
                raise HTTPException(404, "未找到该任务")
            if row["status"] not in TERMINAL_STATES:
                raise HTTPException(409, "任务尚未结束，请先等待完成或取消排队")
            if row["output_path"]:
                cleanup_paths.append(safe_file(settings.data_dir, row["output_path"]))
            database.record_usage(connection, row)
            connection.execute("UPDATE usage_ledger SET deleted=1 WHERE job_id=?", (job_id,))
            connection.execute("DELETE FROM jobs WHERE id=?", (job_id,))
            remaining_ids = referenced_upload_ids(connection)
            for upload_id, _ in selected_uploads(dict(row)):
                if upload_id in remaining_ids:
                    continue
                upload_row = connection.execute("SELECT path FROM uploads WHERE id=?", (upload_id,)).fetchone()
                if upload_row:
                    cleanup_paths.append(safe_file(settings.data_dir, upload_row["path"]))
                    connection.execute("DELETE FROM uploads WHERE id=?", (upload_id,))
        for path in cleanup_paths:
            path.unlink(missing_ok=True)
        return {"deleted": True}

    def output_file(job_id: str, identity: dict, *, image: bool) -> Path:
        row = get_job_or_404(job_id, identity)
        if (row["mode"] in IMAGE_MODES) != image:
            raise HTTPException(404, "未找到该类型的作品")
        if row["status"] != "succeeded" or not row["output_path"]:
            raise HTTPException(409, "作品尚未生成完成")
        path = safe_file(settings.data_dir, row["output_path"])
        if not path.is_file():
            raise HTTPException(404, "作品文件已不存在")
        return path

    def inline_media_response(path: Path, media_type: str, request: Request) -> Response:
        response = FileResponse(path, media_type=media_type, content_disposition_type="inline",
                                headers={"Cache-Control": MEDIA_CACHE_CONTROL}, stat_result=path.stat())
        if_none_match = request.headers.get("if-none-match")
        if if_none_match is not None:
            unchanged = any(tag.strip().removeprefix("W/") in {"*", response.headers["etag"]}
                            for tag in if_none_match.split(","))
        else:
            unchanged = request.headers.get("if-modified-since") == response.headers["last-modified"]
        if unchanged:
            return Response(status_code=304, headers={name: response.headers[name]
                            for name in ("cache-control", "etag", "last-modified")})
        return response

    @app.get("/api/jobs/{job_id}/video", dependencies=auth)
    def play_video(job_id: str, request: Request, identity: dict = Depends(require_auth)):
        return inline_media_response(output_file(job_id, identity, image=False), "video/mp4", request)

    @app.get("/api/jobs/{job_id}/image", dependencies=auth)
    def view_image(job_id: str, request: Request, identity: dict = Depends(require_auth)):
        return inline_media_response(output_file(job_id, identity, image=True), "image/png", request)

    @app.post("/api/jobs/{job_id}/use-as-input", dependencies=auth, status_code=201)
    def use_as_input(job_id: str, identity: dict = Depends(require_auth)):
        path = output_file(job_id, identity, image=True)
        try:
            raw = path.read_bytes()
        except OSError:
            raise HTTPException(404, "作品文件已不存在") from None
        normalized, width, height = normalize_image(raw)
        return save_upload(normalized, width, height, share_key_id=identity["share_key_id"])

    @app.get("/api/jobs/{job_id}/download", dependencies=auth)
    def download_video(job_id: str, identity: dict = Depends(require_auth)):
        row = get_job_or_404(job_id, identity)
        is_image = row["mode"] in IMAGE_MODES
        return FileResponse(output_file(job_id, identity, image=is_image),
                            media_type="image/png" if is_image else "video/mp4",
                            filename=f"{row['workflow']}-{job_id[:8]}.png" if is_image else f"h3-{job_id[:8]}.mp4")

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
