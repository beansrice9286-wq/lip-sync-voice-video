#!/usr/bin/env python3
"""
lip_sync/main.py — Imagine + FFmpeg only (no ElevenLabs).

CLI:
  python3 lip_sync/main.py info
  python3 lip_sync/main.py prep-audio -i song.wav -d 45 --start 30 -o audio45.wav
  python3 lip_sync/main.py extract -v clip.mp4 -t 1.5,last --format png --outdir frames/
  python3 lip_sync/main.py stitch -a audio45.wav -c a.mp4 b.mp4 -o final.mp4
  python3 lip_sync/main.py pipeline -v source.mp4 -a song.wav -d 45 -o final.mp4

Performance lip-sync path only. Phoneme vendors are forbidden.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

TOOL_VERSION = "1.1.0"

TARGET_W = 1280
TARGET_H = 720
TARGET_FPS = 24
AUDIO_CHANNELS = 2
VIDEO_CRF = 18
VIDEO_PRESET = "medium"
AAC_BITRATE = "192k"
LENGTH_TOLERANCE_S = 0.25
LAST_FRAME_TOKENS = frozenset({"last", "end", "eof"})

# Exact provider ids. Matched as tokens, flags, URLs, and env assignments —
# not as substrings of file paths.
FORBIDDEN_PROVIDERS = (
    "elevenlabs",
    "sync-lipsync",
    "creatify-aurora",
    "heygen-avatar",
    "veed-lipsync",
)

_PROVIDER_FLAG = re.compile(
    r"^--(?:provider|providers|vendor|backend|engine)(?:=(.*))?$",
    re.IGNORECASE,
)
_URL_RE = re.compile(r"^([a-z][a-z0-9+.-]*)://([^/?#]+)", re.IGNORECASE)
_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_MEDIA_EXTS = frozenset(
    {
        ".wav", ".mp3", ".mp4", ".mov", ".mkv", ".m4a", ".aac", ".flac",
        ".jpg", ".jpeg", ".png", ".webm", ".ogg", ".aiff", ".aif", ".m4v",
        ".json", ".txt", ".webp", ".gif", ".opus", ".wma", ".avi",
    }
)
_COPY_AUDIO_EXTS = frozenset({".wav", ".flac", ".mp3", ".m4a", ".aac", ".mp4", ".mov", ".m4v"})


class ToolError(Exception):
    """Expected CLI failure. main() prints it and exits 1."""


@dataclass(frozen=True)
class Trim:
    start: float
    duration: float | None


@dataclass
class MediaInfo:
    path: Path
    duration: float
    video_codec: str | None = None
    width: int | None = None
    height: int | None = None
    pix_fmt: str | None = None
    profile: str | None = None
    level: int | None = None
    fps: float | None = None
    time_base: str | None = None
    sar: str | None = None
    audio_codec: str | None = None
    sample_rate: int | None = None
    channels: int | None = None

    @property
    def has_video(self) -> bool:
        return self.video_codec is not None

    @property
    def has_audio(self) -> bool:
        return self.audio_codec is not None


@dataclass(frozen=True)
class _FrameJob:
    index: int
    kind: str  # "seek" or "last"
    seek: float | None
    name: str
    clamped_from: float | None


# ---------------------------------------------------------------------------
# Provider guard
# ---------------------------------------------------------------------------

def _match_provider_name(value: str) -> str | None:
    low = value.strip().strip("\"'").lower()
    for provider in FORBIDDEN_PROVIDERS:
        key = provider.lower()
        if low in {key, key.replace("-", "_"), key.replace("-", "")}:
            return provider
    return None


def _forbidden_url(token: str) -> str | None:
    match = _URL_RE.match(token.strip())
    if not match:
        return None
    scheme = match.group(1).lower()
    host = match.group(2).lower().split("@")[-1].split(":")[0]
    labels = host.split(".")
    for provider in FORBIDDEN_PROVIDERS:
        key = provider.lower()
        flat = key.replace("-", "")
        if scheme in {key, flat}:
            return provider
        if key in labels or flat in labels:
            return provider
    return None


def _is_filesystem_token(token: str) -> bool:
    if "://" in token:
        return False
    if token.startswith("-") and not token.startswith(("./", ".\\")):
        return False
    if "/" in token or "\\" in token or token.startswith("."):
        return True
    return Path(token).suffix.lower() in _MEDIA_EXTS


def _env_provider(token: str) -> str | None:
    if "=" not in token or token.startswith("-"):
        return None
    key, value = token.split("=", 1)
    if not _ENV_KEY_RE.fullmatch(key):
        return None
    named = _match_provider_name(value)
    if named:
        return named
    key_l = key.lower()
    key_dash = key_l.replace("_", "-")
    for provider in FORBIDDEN_PROVIDERS:
        key_name = provider.lower()
        if key_name in key_dash or key_name.replace("-", "") in key_l:
            return provider
    return None


def _flag_provider(token: str) -> str | None:
    if not token.startswith("-"):
        return None
    body = token.lstrip("-").lower().replace("_", "-").split("=", 1)[0]
    padded = f"-{body}-"
    for provider in FORBIDDEN_PROVIDERS:
        key = provider.lower()
        if f"-{key}-" in padded:
            return provider
    return None


def assert_no_forbidden_provider(argv: Sequence[str]) -> None:
    """Reject explicit provider selection without flagging innocent file paths.

    Blocked: ``--provider elevenlabs``, a bare ``elevenlabs`` token, provider
    URLs (``https://api.elevenlabs.io/...``), and env assignments such as
    ``ELEVENLABS_API_KEY=...``. A path or filename that merely contains the
    substring (``my_elevenlabs_ref.mp4``) is allowed.
    """
    expect_value = False
    for token in argv:
        if expect_value:
            expect_value = False
            hit = _match_provider_name(token)
            if hit:
                raise ToolError(f"FORBIDDEN provider path: {hit}")
            continue
        flag = _PROVIDER_FLAG.match(token)
        if flag:
            inline = flag.group(1)
            if inline is None:
                expect_value = True
            else:
                hit = _match_provider_name(inline)
                if hit:
                    raise ToolError(f"FORBIDDEN provider path: {hit}")
            continue
        hit = _forbidden_url(token)
        if hit:
            raise ToolError(f"FORBIDDEN provider path: {hit}")
        if _is_filesystem_token(token):
            continue
        hit = _env_provider(token) or _flag_provider(token) or _match_provider_name(token)
        if hit:
            raise ToolError(f"FORBIDDEN provider path: {hit}")


# ---------------------------------------------------------------------------
# Process helpers
# ---------------------------------------------------------------------------

def warn(message: str) -> None:
    print(f"warning: {message}", file=sys.stderr)


def _require_tools() -> None:
    missing = [name for name in ("ffmpeg", "ffprobe") if shutil.which(name) is None]
    if missing:
        raise ToolError("required program(s) not on PATH: " + ", ".join(missing))


def _require_file(path: Path, role: str) -> None:
    if not path.is_file():
        raise ToolError(f"{role} not found: {path}")


def _require_output(path: Path, what: str) -> None:
    if not path.is_file() or path.stat().st_size == 0:
        raise ToolError(f"{what} produced no data: {path}")


def _ffmpeg_cmd(args: Sequence[object], *, stats: bool = False) -> list[str]:
    cmd = ["ffmpeg", "-y", "-nostdin", "-hide_banner", "-loglevel", "error"]
    if stats:
        cmd.append("-stats")
    cmd.extend(str(arg) for arg in args)
    return cmd


def run(cmd: Sequence[object], *, capture: bool = False) -> subprocess.CompletedProcess[str]:
    argv = [str(part) for part in cmd]
    printable = " ".join(shlex.quote(part) for part in argv)
    print("+", printable, flush=True)
    proc = subprocess.run(
        argv,
        check=False,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=capture,
    )
    if proc.returncode != 0:
        detail = ""
        if capture:
            detail = (proc.stderr or proc.stdout or "").strip()
            if len(detail) > 2000:
                detail = detail[-2000:]
        message = f"command failed ({proc.returncode}): {printable}"
        if detail:
            message = f"{message}\n{detail}"
        raise ToolError(message)
    return proc


def _positive_float(value: object) -> float | None:
    if value is None:
        return None
    try:
        number = float(str(value))
    except (TypeError, ValueError):
        return None
    if number > 0:
        return number
    return None


def _positive_int(value: object) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _parse_rate(value: object) -> float | None:
    if value is None:
        return None
    text = str(value)
    if not text or text in {"0/0", "N/A"}:
        return None
    if "/" in text:
        num, den = text.split("/", 1)
        den_f = _positive_float(den)
        num_f = _positive_float(num)
        if den_f and num_f is not None:
            return num_f / den_f
        return None
    return _positive_float(text)


def _normalize_sar(value: object) -> str:
    text = str(value or "").strip()
    if text in {"", "0:1", "N/A", "unknown"}:
        return "1:1"
    return text


def probe(path: Path) -> MediaInfo:
    """One ffprobe call for duration and the stream parameters later decisions need."""
    _require_file(path, "media")
    _require_tools()
    proc = run(
        [
            "ffprobe", "-v", "error",
            "-show_entries",
            "format=duration:stream=codec_type,codec_name,width,height,pix_fmt,"
            "profile,level,avg_frame_rate,r_frame_rate,time_base,sample_aspect_ratio,"
            "sample_rate,channels,duration",
            "-of", "json",
            str(path),
        ],
        capture=True,
    )
    try:
        data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise ToolError(f"ffprobe returned invalid JSON for {path}") from exc

    duration = _positive_float((data.get("format") or {}).get("duration"))
    streams = data.get("streams") or []
    if duration is None:
        for stream in streams:
            duration = _positive_float(stream.get("duration"))
            if duration is not None:
                break
    if duration is None:
        raise ToolError(f"could not read duration of {path}")

    info = MediaInfo(path=path, duration=duration)
    for stream in streams:
        if stream.get("codec_type") == "video" and info.video_codec is None:
            info.video_codec = stream.get("codec_name")
            info.width = _positive_int(stream.get("width"))
            info.height = _positive_int(stream.get("height"))
            info.pix_fmt = stream.get("pix_fmt") or None
            info.profile = stream.get("profile") or None
            info.level = _positive_int(stream.get("level"))
            info.fps = _parse_rate(stream.get("avg_frame_rate")) or _parse_rate(stream.get("r_frame_rate"))
            info.time_base = stream.get("time_base") or None
            info.sar = _normalize_sar(stream.get("sample_aspect_ratio"))
        elif stream.get("codec_type") == "audio" and info.audio_codec is None:
            info.audio_codec = stream.get("codec_name")
            info.sample_rate = _positive_int(stream.get("sample_rate"))
            info.channels = _positive_int(stream.get("channels"))
    return info


def _ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def _fmt_num(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.6f}".rstrip("0").rstrip(".")


def _container_args(path: Path) -> list[str]:
    if path.suffix.lower() in {".mp4", ".mov", ".m4v"}:
        return ["-movflags", "+faststart"]
    return []


def print_output_summary(path: Path) -> None:
    proc = run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "stream=width,height,duration,codec_type",
            "-of", "json",
            str(path),
        ],
        capture=True,
    )
    try:
        payload = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise ToolError(f"ffprobe returned invalid JSON for {path}") from exc
    print(json.dumps(payload, indent=2))


# ---------------------------------------------------------------------------
# Time math
# ---------------------------------------------------------------------------

def clamp_timestamp(timestamp: float, duration: float, fps: float) -> tuple[float, bool]:
    """Return (safe_timestamp, clamped).

    Seeking at or past the container duration yields an empty file, so a time
    past the last frame is pulled back to that frame.
    """
    if timestamp < 0:
        raise ToolError(f"timestamp must be >= 0, got {timestamp}")
    if duration <= 0:
        raise ToolError(f"clip duration must be > 0, got {duration}")
    frame = 1.0 / fps if fps > 0 else 1.0 / TARGET_FPS
    latest = max(0.0, duration - frame)
    if timestamp > latest:
        return latest, True
    return timestamp, False


def parse_time_tokens(text: str) -> list[float | str]:
    tokens: list[float | str] = []
    for part in text.split(","):
        token = part.strip().lower()
        if not token:
            continue
        if token in LAST_FRAME_TOKENS:
            tokens.append("last")
            continue
        try:
            tokens.append(float(token))
        except ValueError as exc:
            raise ToolError(
                f"invalid timestamp {part.strip()!r}; use seconds or 'last'"
            ) from exc
    if not tokens:
        raise ToolError("no timestamps given; use seconds and/or 'last'")
    return tokens


def parse_trim(text: str) -> Trim:
    if ":" not in text:
        raise ToolError(f"trim must be START:DURATION, got {text!r}")
    raw_start, raw_dur = text.split(":", 1)
    try:
        start = float(raw_start) if raw_start.strip() else 0.0
    except ValueError as exc:
        raise ToolError(f"invalid trim start in {text!r}") from exc
    if start < 0:
        raise ToolError(f"trim start must be >= 0, got {text!r}")
    if raw_dur.strip() == "":
        return Trim(start, None)
    try:
        duration = float(raw_dur)
    except ValueError as exc:
        raise ToolError(f"invalid trim duration in {text!r}") from exc
    if duration <= 0:
        raise ToolError(f"trim duration must be > 0, got {text!r}")
    return Trim(start, duration)


def kept_seconds(duration: float, trim: Trim | None) -> tuple[float, bool]:
    """Seconds of a clip to keep, and whether a requested duration was shortened."""
    if duration <= 0:
        raise ToolError(f"clip duration must be > 0, got {duration}")
    if trim is None:
        return duration, False
    if trim.start >= duration:
        raise ToolError(
            f"trim start {trim.start:.3f}s is past the end of a {duration:.3f}s clip"
        )
    remain = duration - trim.start
    if trim.duration is None or trim.duration > remain:
        return remain, trim.duration is not None and trim.duration > remain + 1e-3
    return trim.duration, False


def planned_video_duration(durations: Sequence[float], crossfade: float) -> float:
    if not durations:
        return 0.0
    if crossfade < 0:
        raise ToolError(f"--crossfade must be >= 0, got {crossfade}")
    if crossfade == 0 or len(durations) == 1:
        if crossfade > 0 and len(durations) == 1:
            raise ToolError("crossfade needs at least two clips")
        return float(sum(durations))
    for dur in durations:
        if dur <= crossfade:
            raise ToolError(
                f"crossfade {crossfade:.3f}s is not shorter than a {dur:.3f}s clip; "
                "use a shorter fade"
            )
    return float(sum(durations) - crossfade * (len(durations) - 1))


def _normalize_image_format(fmt: str) -> str:
    value = fmt.lower().lstrip(".")
    if value in {"jpg", "jpeg"}:
        return "jpg"
    if value == "png":
        return "png"
    raise ToolError(f"unsupported image format {fmt!r}; use jpg or png")


def _worker_count(n_jobs: int, requested: int) -> int:
    if n_jobs <= 1:
        return 1
    if requested < 0:
        raise ToolError(f"--jobs must be >= 0, got {requested}")
    if requested > 0:
        return min(n_jobs, requested)
    cpu = os.cpu_count() or 1
    return max(1, min(n_jobs, cpu, 4))


# ---------------------------------------------------------------------------
# prep-audio
# ---------------------------------------------------------------------------

def prep_audio(
    input_path: Path,
    duration_s: float,
    out_path: Path,
    *,
    start_s: float = 0.0,
    normalize: bool = True,
    sample_rate: int | None = None,
    channels: int = AUDIO_CHANNELS,
    media: MediaInfo | None = None,
) -> Path:
    """Trim an audio window and, by default, loudness-normalize it.

    Sample rate is preserved unless ``sample_rate`` is set. Channels default
    to stereo, matching the historical command.
    """
    if duration_s <= 0:
        raise ToolError(f"--duration must be > 0, got {duration_s}")
    if start_s < 0:
        raise ToolError(f"--start must be >= 0, got {start_s}")
    if channels <= 0:
        raise ToolError(f"--channels must be > 0, got {channels}")
    if sample_rate is not None and sample_rate <= 0:
        raise ToolError(f"--sample-rate must be > 0, got {sample_rate}")

    info = media if media is not None else probe(input_path)
    if not info.has_audio:
        raise ToolError(f"no audio stream in {input_path}")
    if start_s >= info.duration:
        raise ToolError(
            f"start {start_s:.3f}s is past the end of {input_path.name} "
            f"({info.duration:.3f}s)"
        )
    available = info.duration - start_s
    if duration_s > available + 0.01:
        warn(
            f"requested {duration_s:.3f}s from {start_s:.3f}s but only "
            f"{available:.3f}s remain in {input_path.name}; using {available:.3f}s"
        )
        duration_s = available

    _ensure_parent(out_path)
    # loudnorm otherwise picks its internal 192 kHz rate. Pin the output rate
    # so "keep the source rate" really keeps it.
    out_rate = sample_rate if sample_rate is not None else info.sample_rate
    can_copy = (
        not normalize
        and sample_rate is None
        and channels == info.channels
        and out_path.suffix.lower() == input_path.suffix.lower()
        and out_path.suffix.lower() in _COPY_AUDIO_EXTS
    )
    if can_copy:
        args: list[object] = []
        if start_s > 0:
            args += ["-ss", _fmt_num(start_s)]
        args += ["-t", _fmt_num(duration_s), "-i", input_path, "-c", "copy", out_path]
        run(_ffmpeg_cmd(args, stats=True))
    else:
        args = []
        if start_s > 0:
            args += ["-ss", _fmt_num(start_s)]
        args += ["-t", _fmt_num(duration_s), "-i", input_path]
        if normalize:
            args += ["-af", "loudnorm=I=-16:TP=-1.5:LRA=11"]
        args += ["-ac", str(channels)]
        if out_rate:
            args += ["-ar", str(out_rate)]
        args.append(out_path)
        run(_ffmpeg_cmd(args, stats=True))

    _require_output(out_path, "prep-audio")
    rate = out_rate or "source"
    print(
        f"prep-audio → {out_path} ({out_path.stat().st_size} bytes, "
        f"{duration_s:.3f}s, {rate} Hz, normalize={'on' if normalize else 'off'})"
    )
    return out_path


# ---------------------------------------------------------------------------
# extract
# ---------------------------------------------------------------------------

def _extract_one(video: Path, job: _FrameJob, dest: Path) -> None:
    if job.kind == "last":
        # -sseof decodes only the tail and -update keeps the final frame.
        args: list[object] = ["-sseof", "-2", "-i", video, "-update", "1"]
    elif job.kind == "seek":
        if job.seek is None:
            raise ToolError("seek frame is missing a timestamp")
        # -ss before -i is accurate while transcoding and still keyframe-seeks.
        args = ["-ss", f"{job.seek:.6f}", "-i", video, "-frames:v", "1", "-update", "1"]
    else:
        raise ToolError(f"unknown frame request {job.kind!r}")
    if dest.suffix.lower() in {".jpg", ".jpeg"}:
        args += ["-q:v", "2"]
    args.append(dest)
    proc = run(_ffmpeg_cmd(args), capture=True)
    if dest.is_file() and dest.stat().st_size > 0:
        return
    detail = (proc.stderr or "").strip()
    message = f"extract wrote no image at {dest}"
    if detail:
        message = f"{message}\n{detail[-1000:]}"
    raise ToolError(message)


def extract_frames(
    video: Path,
    times: Iterable[float | str],
    outdir: Path,
    *,
    image_format: str = "jpg",
    jobs: int = 0,
    media: MediaInfo | None = None,
) -> list[Path]:
    """Extract stills. Out-of-range times become the last frame instead of failing.

    ``times`` accepts seconds or the token ``last``. JPEG is the default;
    ``image_format='png'`` keeps reference frames lossless. Distinct timestamps
    are extracted in parallel.
    """
    info = media if media is not None else probe(video)
    if not info.has_video:
        raise ToolError(f"no video stream in {video}")
    fmt = _normalize_image_format(image_format)
    fps = info.fps or float(TARGET_FPS)
    outdir.mkdir(parents=True, exist_ok=True)

    frame_jobs: list[_FrameJob] = []
    for index, token in enumerate(times):
        if token == "last":
            frame_jobs.append(_FrameJob(index, "last", None, f"frame_{index:02d}_last.{fmt}", None))
            continue
        timestamp = float(token)
        safe, clamped = clamp_timestamp(timestamp, info.duration, fps)
        if clamped:
            warn(
                f"clamped {timestamp:.2f}s -> {safe:.2f}s "
                f"(clip is {info.duration:.2f}s); extracting the last frame"
            )
            frame_jobs.append(
                _FrameJob(index, "last", None, f"frame_{index:02d}_{safe:.2f}s.{fmt}", timestamp)
            )
        else:
            frame_jobs.append(
                _FrameJob(index, "seek", safe, f"frame_{index:02d}_{safe:.2f}s.{fmt}", None)
            )

    groups: dict[tuple[str, float | None], list[_FrameJob]] = {}
    for job in frame_jobs:
        groups.setdefault((job.kind, None if job.kind == "last" else job.seek), []).append(job)

    def run_group(group: list[_FrameJob]) -> None:
        primary = outdir / group[0].name
        _extract_one(video, group[0], primary)
        for extra in group[1:]:
            shutil.copy2(primary, outdir / extra.name)
        for job in group:
            print(f"extract → {outdir / job.name}")

    ordered = list(groups.values())
    workers = _worker_count(len(ordered), jobs)
    if workers == 1:
        for group in ordered:
            run_group(group)
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(run_group, group) for group in ordered]
            for future in futures:
                future.result()

    paths = [outdir / job.name for job in frame_jobs]
    for path in paths:
        _require_output(path, "extract")
    return paths


# ---------------------------------------------------------------------------
# stitch
# ---------------------------------------------------------------------------

def _video_key(info: MediaInfo) -> tuple[object, ...]:
    fps = round(info.fps, 3) if info.fps else None
    return (
        info.video_codec,
        info.width,
        info.height,
        info.pix_fmt,
        info.profile,
        info.level,
        fps,
        info.time_base,
        info.sar or "1:1",
    )


def _same_video_params(infos: Sequence[MediaInfo]) -> bool:
    if not infos or not infos[0].has_video:
        return False
    first = _video_key(infos[0])
    return all(_video_key(info) == first for info in infos)


def _matches_target(info: MediaInfo, width: int, height: int, fps: float) -> bool:
    if info.pix_fmt != "yuv420p":
        return False
    if info.width != width or info.height != height:
        return False
    if info.fps is None or abs(info.fps - fps) > 0.01:
        return False
    return True


def _describe_video(info: MediaInfo) -> str:
    fps = f"{info.fps:.3f}fps" if info.fps else "unknown fps"
    return (
        f"{info.path.name}: {info.video_codec or 'no-video'} "
        f"{info.width}x{info.height} {info.pix_fmt or '?'} {fps} "
        f"profile={info.profile or '?'} level={info.level} tb={info.time_base or '?'}"
    )


def _encode_block_reason(
    trims: Sequence[Trim | None],
    crossfade: float,
    speed: float,
) -> str | None:
    if any(trim is not None for trim in trims):
        return "per-clip trim"
    if crossfade > 0:
        return "crossfade"
    if speed != 1:
        return "speed change"
    return None


def _video_filter(
    n_clips: int,
    width: int,
    height: int,
    fps: float,
    speed: float,
    crossfade: float,
    durations: Sequence[float],
) -> str:
    pts = "PTS-STARTPTS" if speed == 1 else f"(PTS-STARTPTS)/{_fmt_num(speed)}"
    chain = (
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},setsar=1,setpts={pts},fps={_fmt_num(fps)},format=yuv420p"
    )
    parts = [f"[{index}:v]{chain}[v{index}]" for index in range(n_clips)]
    if crossfade > 0:
        prev = "v0"
        elapsed = durations[0]
        for index in range(1, n_clips):
            offset = elapsed - crossfade
            if offset < 0:
                raise ToolError(
                    f"crossfade {crossfade:.3f}s does not fit after clip {index - 1}"
                )
            out = "outv" if index == n_clips - 1 else f"vx{index}"
            parts.append(
                f"[{prev}][v{index}]xfade=transition=fade:"
                f"duration={crossfade:.6f}:offset={offset:.6f}[{out}]"
            )
            prev = out
            elapsed = offset + durations[index]
    else:
        sources = "".join(f"[v{index}]" for index in range(n_clips))
        parts.append(f"{sources}concat=n={n_clips}:v=1:a=0[outv]")
    return ";".join(parts)


def _audio_args(
    codec: str,
    bitrate: str,
    sample_rate: int | None,
    *,
    stereo: bool,
) -> list[str]:
    if codec == "copy":
        if sample_rate is not None:
            raise ToolError("--sample-rate cannot be combined with --audio-codec copy")
        return ["-c:a", "copy"]
    if codec == "aac":
        args = ["-c:a", "aac", "-b:a", bitrate]
    elif codec == "alac":
        args = ["-c:a", "alac"]
    else:
        raise ToolError(f"unsupported audio codec {codec!r}; use aac, copy, or alac")
    if stereo:
        args += ["-ac", str(AUDIO_CHANNELS)]
    if sample_rate is not None:
        args += ["-ar", str(sample_rate)]
    return args


def _input_args(path: Path, trim: Trim | None) -> list[object]:
    args: list[object] = []
    if trim is not None and trim.start > 0:
        args += ["-ss", _fmt_num(trim.start)]
    if trim is not None and trim.duration is not None:
        args += ["-t", _fmt_num(trim.duration)]
    args += ["-i", path]
    return args


def _concat_script(paths: Sequence[Path]) -> str:
    lines = ["ffconcat version 1.0"]
    for path in paths:
        escaped = str(path.resolve()).replace("'", r"'\''")
        lines.append(f"file '{escaped}'")
    return "\n".join(lines) + "\n"


def _warn_length(video_s: float, audio_s: float, shortest: bool) -> None:
    delta = video_s - audio_s
    if abs(delta) <= LENGTH_TOLERANCE_S:
        return
    longer = "video" if delta > 0 else "audio"
    if shortest:
        tail = " --shortest will end at the shorter stream."
    else:
        tail = " Pass --shortest to end at the shorter stream."
    warn(
        f"video is {video_s:.3f}s and audio is {audio_s:.3f}s "
        f"(delta {delta:+.3f}s, {longer} is longer).{tail}"
    )


def stitch(
    clips: Sequence[Path],
    audio: Path,
    out_path: Path,
    *,
    width: int = TARGET_W,
    height: int = TARGET_H,
    fps: float = TARGET_FPS,
    video_mode: str = "auto",
    preset: str = VIDEO_PRESET,
    crf: int = VIDEO_CRF,
    audio_codec: str = "aac",
    audio_bitrate: str = AAC_BITRATE,
    sample_rate: int | None = None,
    shortest: bool = False,
    crossfade: float = 0.0,
    trims: Sequence[Trim | None] | None = None,
    speed: float = 1.0,
) -> Path:
    """Concat performance clips and mux the song.

    When the clips already share codec parameters and match the requested
    frame size and rate, the video is concatenated with the concat demuxer
    and stream-copied. Otherwise it is scaled and encoded. Audio defaults to
    AAC at the source sample rate (no 48 kHz resample). ``audio_codec`` may
    be ``copy`` or ``alac``.
    """
    if not clips:
        raise ToolError("stitch requires at least one video clip")
    if width % 2 or height % 2 or width <= 0 or height <= 0:
        raise ToolError(f"width and height must be positive even numbers, got {width}x{height}")
    if fps <= 0:
        raise ToolError(f"--fps must be > 0, got {fps}")
    if speed <= 0:
        raise ToolError(f"--speed must be > 0, got {speed}")
    if video_mode not in {"auto", "copy", "encode"}:
        raise ToolError(f"unsupported --video-mode {video_mode!r}")
    if audio_codec not in {"aac", "copy", "alac"}:
        raise ToolError(f"unsupported --audio-codec {audio_codec!r}")

    clip_trims: list[Trim | None]
    if trims is None:
        clip_trims = [None] * len(clips)
    else:
        if len(trims) != len(clips):
            raise ToolError(
                f"--trim was given {len(trims)} time(s) for {len(clips)} clip(s); "
                "pass one START:DURATION per clip"
            )
        clip_trims = list(trims)

    infos = [probe(clip) for clip in clips]
    for info in infos:
        if not info.has_video:
            raise ToolError(f"no video stream in {info.path}")
    audio_info = probe(audio)
    if not audio_info.has_audio:
        raise ToolError(f"no audio stream in {audio}")

    kept: list[float] = []
    applied: list[Trim | None] = []
    for info, trim in zip(infos, clip_trims):
        seconds, shortened = kept_seconds(info.duration, trim)
        if shortened and trim is not None and trim.duration is not None:
            warn(
                f"trim {trim.start:g}:{trim.duration:g} on {info.path.name} "
                f"exceeds the clip ({info.duration:.3f}s); keeping {seconds:.3f}s"
            )
        kept.append(seconds)
        if trim is None:
            applied.append(None)
        else:
            applied.append(Trim(trim.start, seconds))
    durations = [seconds / speed for seconds in kept]
    video_seconds = planned_video_duration(durations, crossfade)

    reason = _encode_block_reason(applied, crossfade, speed)
    shared = _same_video_params(infos)
    on_target = shared and _matches_target(infos[0], width, height, fps)
    if video_mode == "copy":
        if reason:
            raise ToolError(
                f"{reason} re-encodes video and cannot be combined with --video-mode copy"
            )
        if not shared:
            details = "\n".join(f"  {_describe_video(info)}" for info in infos)
            raise ToolError(
                "clips do not share codec parameters, so they cannot be stream-copied:\n"
                + details
            )
        do_copy = True
    elif video_mode == "encode":
        do_copy = False
    elif video_mode == "auto":
        do_copy = reason is None and on_target
    else:
        raise ToolError(f"unsupported --video-mode {video_mode!r}")

    _warn_length(video_seconds, audio_info.duration, shortest)
    _ensure_parent(out_path)
    audio_args = _audio_args(audio_codec, audio_bitrate, sample_rate, stereo=audio_codec != "copy")
    copied = False
    if do_copy:
        copied = _stitch_copy(
            clips,
            audio,
            out_path,
            audio_args,
            shortest=shortest,
            allow_fallback=video_mode == "auto",
        )
    if not copied:
        _stitch_encode(
            clips,
            applied,
            audio,
            out_path,
            width=width,
            height=height,
            fps=fps,
            speed=speed,
            crossfade=crossfade,
            durations=durations,
            preset=preset,
            crf=crf,
            audio_args=audio_args,
            shortest=shortest,
        )

    how = "copy" if copied else "encode"
    print(f"stitch → {out_path} (video {how}, audio {audio_codec})")
    print_output_summary(out_path)
    return out_path


def _stitch_copy(
    clips: Sequence[Path],
    audio: Path,
    out_path: Path,
    audio_args: Sequence[str],
    *,
    shortest: bool,
    allow_fallback: bool,
) -> bool:
    try:
        with tempfile.TemporaryDirectory(prefix="lip_sync_concat_") as tmp:
            script = Path(tmp) / "concat.txt"
            script.write_text(_concat_script(clips), encoding="utf-8")
            args: list[object] = [
                "-f", "concat", "-safe", "0", "-i", script,
                "-i", audio,
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy",
                *audio_args,
            ]
            if shortest:
                args.append("-shortest")
            args += _container_args(out_path)
            args.append(out_path)
            run(_ffmpeg_cmd(args, stats=True))
        _require_output(out_path, "stitch")
        return True
    except ToolError as exc:
        if not allow_fallback:
            raise
        warn(f"stream copy failed; re-encoding video.\n{exc}")
        if out_path.exists():
            out_path.unlink()
        return False


def _stitch_encode(
    clips: Sequence[Path],
    trims: Sequence[Trim | None],
    audio: Path,
    out_path: Path,
    *,
    width: int,
    height: int,
    fps: float,
    speed: float,
    crossfade: float,
    durations: Sequence[float],
    preset: str,
    crf: int,
    audio_args: Sequence[str],
    shortest: bool,
) -> None:
    args: list[object] = []
    for clip, trim in zip(clips, trims):
        args += _input_args(clip, trim)
    args += ["-i", audio]
    graph = _video_filter(len(clips), width, height, fps, speed, crossfade, durations)
    args += [
        "-filter_complex", graph,
        "-map", "[outv]",
        "-map", f"{len(clips)}:a:0",
        "-c:v", "libx264",
        "-crf", str(crf),
        "-preset", preset,
        *audio_args,
    ]
    if shortest:
        args.append("-shortest")
    args += _container_args(out_path)
    args.append(out_path)
    run(_ffmpeg_cmd(args, stats=True))
    _require_output(out_path, "stitch")


# ---------------------------------------------------------------------------
# pipeline
# ---------------------------------------------------------------------------

def _remux(
    video: Path,
    audio: Path,
    out_path: Path,
    video_info: MediaInfo,
    *,
    width: int,
    height: int,
    fps: float,
    preset: str,
    crf: int,
) -> str:
    """Mux prepared audio onto the source. Returns 'copy' or 'encode'."""
    copy_video = (
        video_info.video_codec == "h264"
        and _matches_target(video_info, width, height, fps)
    )
    args: list[object] = ["-i", video, "-i", audio, "-map", "0:v:0", "-map", "1:a:0"]
    if copy_video:
        args += ["-c:v", "copy"]
    else:
        vf = (
            f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},setsar=1,fps={_fmt_num(fps)},format=yuv420p"
        )
        args += [
            "-vf", vf,
            "-c:v", "libx264",
            "-crf", str(crf),
            "-preset", preset,
        ]
    args += ["-c:a", "aac", "-b:a", AAC_BITRATE, "-ac", str(AUDIO_CHANNELS), "-shortest"]
    args += _container_args(out_path)
    args.append(out_path)
    run(_ffmpeg_cmd(args, stats=True))
    _require_output(out_path, "pipeline")
    return "copy" if copy_video else "encode"


def pipeline(
    video: Path,
    audio: Path,
    out_path: Path,
    *,
    duration_s: float = 45.0,
    frame_times: Sequence[float | str] | None = None,
    workdir: Path | None = None,
    start_s: float = 0.0,
    normalize: bool = True,
    sample_rate: int | None = None,
    image_format: str = "jpg",
    jobs: int = 0,
    preset: str = VIDEO_PRESET,
    crf: int = VIDEO_CRF,
    width: int = TARGET_W,
    height: int = TARGET_H,
    fps: float = TARGET_FPS,
) -> dict[str, object]:
    """Prep an audio window, extract keyframes, and remux the source video.

    Frame times past the end of a short clip are clamped to the last frame
    so the default 1.5,17,37 timestamps still produce images.
    """
    video_info = probe(video)
    audio_info = probe(audio)
    if not video_info.has_video:
        raise ToolError(f"no video stream in {video}")
    if not audio_info.has_audio:
        raise ToolError(f"no audio stream in {audio}")

    tmp_root = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="lip_sync_"))
    tmp_root.mkdir(parents=True, exist_ok=True)
    frames_dir = tmp_root / "frames"
    audio_out = tmp_root / "audio_window.wav"
    times: Sequence[float | str] = list(frame_times) if frame_times is not None else [1.5, 17.0, 37.0]

    with ThreadPoolExecutor(max_workers=2) as pool:
        audio_future = pool.submit(
            prep_audio,
            audio,
            duration_s,
            audio_out,
            start_s=start_s,
            normalize=normalize,
            sample_rate=sample_rate,
            media=audio_info,
        )
        frames_future = pool.submit(
            extract_frames,
            video,
            times,
            frames_dir,
            image_format=image_format,
            jobs=jobs,
            media=video_info,
        )
        audio_future.result()
        frames = frames_future.result()

    prepared = probe(audio_out)
    _warn_length(video_info.duration, prepared.duration, shortest=True)
    _ensure_parent(out_path)
    video_how = _remux(
        video,
        audio_out,
        out_path,
        video_info,
        width=width,
        height=height,
        fps=fps,
        preset=preset,
        crf=crf,
    )

    meta: dict[str, object] = {
        "tool": "lip_sync",
        "version": TOOL_VERSION,
        "mode": "performance",
        "providers": ["imagine", "ffmpeg"],
        "forbidden": list(FORBIDDEN_PROVIDERS),
        "duration_s": prepared.duration,
        "video": video_how,
        "frames": [str(path) for path in frames],
        "audio_window": str(audio_out),
        "output": str(out_path),
        "note": (
            "Performance lip-sync (mouth motion). "
            "Re-animate frames via Imagine with lip-sync prompts, "
            "then: python3 lip_sync/main.py stitch --audio ... --clips ..."
        ),
    }
    meta_path = out_path.with_suffix(".json")
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(meta, indent=2))
    return meta


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _info_payload() -> dict[str, object]:
    return {
        "tool": "lip_sync",
        "version": TOOL_VERSION,
        "entry": "lip_sync/main.py",
        "mode": "performance",
        "providers": ["imagine", "ffmpeg"],
        "forbidden": list(FORBIDDEN_PROVIDERS),
        "owner_private": True,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lip_sync",
        description=(
            f"lip_sync {TOOL_VERSION} — Imagine + FFmpeg only (no ElevenLabs)."
        ),
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    prep = sub.add_parser("prep-audio", help="Trim and loudness-normalize an audio window")
    prep.add_argument("--input", "-i", type=Path, required=True)
    prep.add_argument("--duration", "-d", type=float, default=45.0)
    prep.add_argument("--out", "-o", type=Path, required=True)
    prep.add_argument(
        "--start",
        type=float,
        default=0.0,
        help="Start offset in seconds (default: 0, the beginning of the file)",
    )
    prep.add_argument(
        "--normalize",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="EBU R128 loudnorm to -16 LUFS (default: on). --no-normalize skips it",
    )
    prep.add_argument(
        "--sample-rate",
        type=int,
        default=None,
        help="Output sample rate. Default: keep the source rate",
    )
    prep.add_argument(
        "--channels",
        type=int,
        default=AUDIO_CHANNELS,
        help=f"Output channels (default: {AUDIO_CHANNELS})",
    )

    extract = sub.add_parser("extract", help="Extract keyframes for re-animation")
    extract.add_argument("--video", "-v", type=Path, required=True)
    extract.add_argument(
        "--times", "-t",
        type=str,
        default="1.5,17,37",
        help="Comma-separated seconds. Use 'last' for the final frame (example: 1.5,last)",
    )
    extract.add_argument("--outdir", type=Path, required=True)
    extract.add_argument(
        "--format",
        choices=("jpg", "jpeg", "png"),
        default="jpg",
        help="Image format (default: jpg). png avoids JPEG loss on reference frames",
    )
    extract.add_argument(
        "--last",
        action="store_true",
        help="Also extract the last frame (the usual start frame for the next clip)",
    )
    extract.add_argument(
        "--jobs",
        type=int,
        default=0,
        help="Parallel ffmpeg jobs (default: up to 4). 1 forces sequential",
    )

    stitch_cmd = sub.add_parser("stitch", help="Concat performance clips and mux audio")
    stitch_cmd.add_argument("--audio", "-a", type=Path, required=True)
    stitch_cmd.add_argument("--clips", "-c", nargs="+", type=Path, required=True)
    stitch_cmd.add_argument("--out", "-o", type=Path, required=True)
    stitch_cmd.add_argument("--width", type=int, default=TARGET_W)
    stitch_cmd.add_argument("--height", type=int, default=TARGET_H)
    stitch_cmd.add_argument("--fps", type=float, default=float(TARGET_FPS))
    stitch_cmd.add_argument(
        "--video-mode",
        choices=("auto", "copy", "encode"),
        default="auto",
        help=(
            "auto stream-copies when clips already match the target size and each other; "
            "copy requires a match and never scales; encode always re-encodes"
        ),
    )
    stitch_cmd.add_argument("--preset", default=VIDEO_PRESET, help="x264 preset when re-encoding")
    stitch_cmd.add_argument("--crf", type=int, default=VIDEO_CRF)
    stitch_cmd.add_argument(
        "--audio-codec",
        choices=("aac", "copy", "alac"),
        default="aac",
        help="aac keeps a high-quality encode at the source rate; copy or alac avoid a lossy resample",
    )
    stitch_cmd.add_argument("--audio-bitrate", default=AAC_BITRATE, help="AAC bitrate (default 192k)")
    stitch_cmd.add_argument(
        "--sample-rate",
        type=int,
        default=None,
        help="Resample audio to this rate. Default: keep the source rate",
    )
    stitch_cmd.add_argument(
        "--shortest",
        action="store_true",
        help="End the output at the shorter of the video and the audio",
    )
    stitch_cmd.add_argument(
        "--crossfade",
        type=float,
        default=0.0,
        help="Video crossfade in seconds between clips (re-encodes; 0 disables)",
    )
    stitch_cmd.add_argument(
        "--trim",
        action="append",
        default=None,
        help="Per-clip START:DURATION (repeat once per clip, in clip order). Re-encodes",
    )
    stitch_cmd.add_argument(
        "--speed",
        type=float,
        default=1.0,
        help="Retime every clip by this factor (2 plays twice as fast). Re-encodes",
    )

    pipe = sub.add_parser("pipeline", help="Prep audio, extract frames, and remux a source video")
    pipe.add_argument("--video", "-v", type=Path, required=True)
    pipe.add_argument("--audio", "-a", type=Path, required=True)
    pipe.add_argument("--duration", "-d", type=float, default=45.0)
    pipe.add_argument("--times", "-t", type=str, default="1.5,17,37")
    pipe.add_argument("--out", "-o", type=Path, required=True)
    pipe.add_argument("--workdir", type=Path, default=None)
    pipe.add_argument("--start", type=float, default=0.0, help="Audio start offset in seconds")
    pipe.add_argument(
        "--normalize",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Loudness-normalize the audio window (default: on)",
    )
    pipe.add_argument("--sample-rate", type=int, default=None)
    pipe.add_argument("--format", choices=("jpg", "jpeg", "png"), default="jpg")
    pipe.add_argument("--last", action="store_true", help="Also extract the last video frame")
    pipe.add_argument("--jobs", type=int, default=0)
    pipe.add_argument("--preset", default=VIDEO_PRESET)
    pipe.add_argument("--crf", type=int, default=VIDEO_CRF)
    pipe.add_argument("--width", type=int, default=TARGET_W)
    pipe.add_argument("--height", type=int, default=TARGET_H)
    pipe.add_argument("--fps", type=float, default=float(TARGET_FPS))

    sub.add_parser("info", help="Show tool policy and version")
    return parser


def _times_from_args(text: str, include_last: bool) -> list[float | str]:
    times = parse_time_tokens(text)
    if include_last and "last" not in times:
        times.append("last")
    return times


def main(argv: Sequence[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    try:
        assert_no_forbidden_provider(raw)
        parser = build_parser()
        args = parser.parse_args(raw)
        if args.cmd == "info":
            print(json.dumps(_info_payload(), indent=2))
            return 0
        if args.cmd == "prep-audio":
            prep_audio(
                args.input,
                args.duration,
                args.out,
                start_s=args.start,
                normalize=args.normalize,
                sample_rate=args.sample_rate,
                channels=args.channels,
            )
            return 0
        if args.cmd == "extract":
            extract_frames(
                args.video,
                _times_from_args(args.times, args.last),
                args.outdir,
                image_format=args.format,
                jobs=args.jobs,
            )
            return 0
        if args.cmd == "stitch":
            parsed_trims = [parse_trim(item) for item in args.trim] if args.trim else None
            stitch(
                args.clips,
                args.audio,
                args.out,
                width=args.width,
                height=args.height,
                fps=args.fps,
                video_mode=args.video_mode,
                preset=args.preset,
                crf=args.crf,
                audio_codec=args.audio_codec,
                audio_bitrate=args.audio_bitrate,
                sample_rate=args.sample_rate,
                shortest=args.shortest,
                crossfade=args.crossfade,
                trims=parsed_trims,
                speed=args.speed,
            )
            return 0
        if args.cmd == "pipeline":
            pipeline(
                args.video,
                args.audio,
                args.out,
                duration_s=args.duration,
                frame_times=_times_from_args(args.times, args.last),
                workdir=args.workdir,
                start_s=args.start,
                normalize=args.normalize,
                sample_rate=args.sample_rate,
                image_format=args.format,
                jobs=args.jobs,
                preset=args.preset,
                crf=args.crf,
                width=args.width,
                height=args.height,
                fps=args.fps,
            )
            return 0
        parser.error(f"unknown command {args.cmd}")
        return 2
    except ToolError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
