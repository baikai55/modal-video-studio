from __future__ import annotations

import json
import math
import subprocess
import tempfile
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

VIDEO_FPS = 24
VIDEO_AUDIO_SAMPLE_RATE = 32000
VIDEO_AUDIO_CHANNELS = 2
VIDEO_MAX_FRAMES = 125
VIDEO_MIN_SECONDS = 2.0
VIDEO_MAX_SECONDS = VIDEO_MAX_FRAMES / VIDEO_FPS
VIDEO_DURATION_TOLERANCE = 1 / VIDEO_FPS
VIDEO_MAX_SIDE = 960
VIDEO_INPUT_MAX_SIDE = 4096
VIDEO_INPUT_MAX_PIXELS = 4096 * 2160
VIDEO_PROCESS_TIMEOUT = 90
VIDEO_PROBE_TIMEOUT = 15
VIDEO_EXTENSIONS = {".mp4", ".mov", ".webm"}


class VideoUploadError(ValueError):
    def __init__(self, message: str, status_code: int = 415):
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class NormalizedVideo:
    data: bytes
    width: int
    height: int
    duration: float
    fps: float
    num_frames: int
    has_audio: bool = False


def _run(command: list[str], timeout: int) -> bytes:
    try:
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                stdin=subprocess.DEVNULL, timeout=timeout, check=False,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except FileNotFoundError:
        raise VideoUploadError("服务器尚未安装视频处理组件，请联系管理员", 503) from None
    except subprocess.TimeoutExpired:
        raise VideoUploadError("视频处理超时，请压缩视频后重试", 422) from None
    if result.returncode:
        raise VideoUploadError("视频无法解码或转码，请上传有效的 MP4、MOV 或 WebM 文件")
    return result.stdout


def probe_video(path: Path) -> dict:
    output = _run([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
        "-format_whitelist", "mov,matroska,webm", "-show_entries",
        "format=format_name,duration:stream=codec_type,codec_name,width,height,avg_frame_rate,r_frame_rate,duration,nb_frames,pix_fmt,sample_rate,channels",
        "-of", "json", str(path),
    ], VIDEO_PROBE_TIMEOUT)
    try:
        result = json.loads(output)
        if not isinstance(result, dict):
            raise ValueError
        return result
    except (ValueError, TypeError):
        raise VideoUploadError("无法读取视频信息，请重新导出视频") from None


def video_metadata(probe: dict, *, normalized: bool = False) -> dict:
    try:
        streams = probe.get("streams", [])
        videos = [stream for stream in streams if stream.get("codec_type") == "video"]
        audios = [stream for stream in streams if stream.get("codec_type") == "audio"]
        if len(videos) != 1 or len(audios) > 1:
            raise ValueError
        video = videos[0]
        format_info = probe.get("format", {})
        formats = set(format_info.get("format_name", "").split(","))
        if not formats & {"mov", "mp4", "matroska", "webm"}:
            raise ValueError
        width, height = int(video["width"]), int(video["height"])
        durations = [float(value) for value in (video.get("duration"), format_info.get("duration"))
                     if value not in (None, "N/A")]
        duration = max(durations)
        fps = 0.0
        for rate in (video.get("avg_frame_rate"), video.get("r_frame_rate")):
            try:
                candidate = float(Fraction(rate))
            except (ValueError, TypeError, ZeroDivisionError, OverflowError):
                continue
            if math.isfinite(candidate) and candidate > 0:
                fps = candidate
                break
        if not math.isfinite(duration) or not math.isfinite(fps) or duration <= 0 or fps <= 0:
            raise ValueError
        frames = int(video["nb_frames"]) if video.get("nb_frames") not in (None, "N/A") else None
    except (ValueError, TypeError, KeyError, ZeroDivisionError, OverflowError):
        raise VideoUploadError("视频信息不完整或格式不受支持，请重新导出为 MP4") from None
    if width < 2 or height < 2 or max(width, height) > VIDEO_INPUT_MAX_SIDE or width * height > VIDEO_INPUT_MAX_PIXELS:
        raise VideoUploadError("视频分辨率过大，请压缩到 4096×2160 像素以内", 413)
    if duration < VIDEO_MIN_SECONDS or duration > VIDEO_MAX_SECONDS + VIDEO_DURATION_TOLERANCE:
        raise VideoUploadError("参考视频需为 2–5.2 秒，请先剪成 2–5 秒片段后上传", 422)
    if normalized:
        if (not formats & {"mov", "mp4"} or video.get("codec_name") != "h264"
                or video.get("pix_fmt") != "yuv420p" or len(streams) != 1 + len(audios)
                or max(width, height) > VIDEO_MAX_SIDE or width % 2 or height % 2
                or abs(fps - VIDEO_FPS) > 0.001 or frames is None or not 48 <= frames <= VIDEO_MAX_FRAMES):
            raise VideoUploadError("视频规范化校验失败，请重新导出后上传", 422)
        if audios:
            audio = audios[0]
            if (audio.get("codec_name") != "aac" or str(audio.get("sample_rate")) != str(VIDEO_AUDIO_SAMPLE_RATE)
                    or audio.get("channels") != VIDEO_AUDIO_CHANNELS):
                raise VideoUploadError("参考视频音轨规范化校验失败，请重新导出后上传", 422)
    return {"width": width, "height": height, "duration": duration, "fps": fps,
            "num_frames": frames, "has_audio": bool(audios)}


def normalize_video(raw: bytes, filename: str, scratch_root: Path, max_output_bytes: int) -> NormalizedVideo:
    suffix = Path(filename or "").suffix.lower()
    if suffix not in VIDEO_EXTENSIONS:
        raise VideoUploadError("仅支持 MP4、MOV 或 WebM 视频")
    scratch_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="video-", dir=scratch_root) as directory:
        source = Path(directory) / f"source{suffix}"
        target = Path(directory) / "normalized.mp4"
        source.write_bytes(raw)
        source_metadata = video_metadata(probe_video(source))
        _run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-protocol_whitelist", "file,pipe", "-format_whitelist", "mov,matroska,webm",
            "-threads", "2", "-i", str(source), "-map", "0:v:0", "-map", "0:a:0?", "-sn", "-dn",
            "-map_metadata", "-1", "-vf",
            f"scale=w='min({VIDEO_MAX_SIDE},iw)':h='min({VIDEO_MAX_SIDE},ih)':force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1,fps={VIDEO_FPS}",
            "-frames:v", str(VIDEO_MAX_FRAMES), "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "23", "-pix_fmt", "yuv420p", "-threads", "2", "-filter_threads", "1",
            "-c:a", "aac", "-b:a", "96k", "-ar", str(VIDEO_AUDIO_SAMPLE_RATE), "-ac", str(VIDEO_AUDIO_CHANNELS),
            "-t", str(VIDEO_MAX_SECONDS),
            "-movflags", "+faststart", "-fs", str(max_output_bytes + 1), str(target),
        ], VIDEO_PROCESS_TIMEOUT)
        if not target.is_file() or not 0 < target.stat().st_size <= max_output_bytes:
            raise VideoUploadError("视频处理后超过 20 MiB，请先压缩视频", 413)
        metadata = video_metadata(probe_video(target), normalized=True)
        if metadata["has_audio"] != source_metadata["has_audio"]:
            raise VideoUploadError("参考视频音轨未完整保留，请重新导出后上传", 422)
        expected_duration = min(source_metadata["duration"], VIDEO_MAX_SECONDS)
        if metadata["duration"] < expected_duration - 2 / VIDEO_FPS:
            raise VideoUploadError("视频未完整转码，请压缩后重新上传", 422)
        return NormalizedVideo(data=target.read_bytes(), **metadata)
