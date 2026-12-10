#!/usr/bin/env python3
"""
lip_sync/main.py — private owner tool (Imagine + FFmpeg only, NO ElevenLabs)

CLI:
  python main.py prep-audio  --input song.wav --duration 45 --out out.wav
  python main.py extract     --video clip.mp4 --times 1.5,17,37 --outdir frames/
  python main.py stitch      --audio song.wav --clips a.mp4 b.mp4 c.mp4 --out final.mp4
  python main.py pipeline    --video source.mp4 --audio song.wav --duration 45 --out final.mp4

Performance lip-sync path only. Phoneme vendors (ElevenLabs Sync, Aurora, etc.) are forbidden.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Iterable, List, Optional, Sequence


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

TARGET_W = 1280
TARGET_H = 720
TARGET_FPS = 24
AUDIO_RATE = 44100
AUDIO_CHANNELS = 2
VIDEO_CRF = 18
AAC_BITRATE = "192k"

# Owner private: never call these
FORBIDDEN_PROVIDERS = (
    "elevenlabs",
    "sync-lipsync",
    "creatify-aurora",
    "heygen-avatar",
    "veed-lipsync",
)


# ---------------------------------------------------------------------------
# Shell helpers
# ---------------------------------------------------------------------------

def run(cmd: Sequence[str], *, check: bool = True, capture: bool = False) -> subprocess.CompletedProcess:
    print("+", " ".join(str(c) for c in cmd), flush=True)
    return subprocess.run(
        list(cmd),
        check=check,
        text=True,
        capture_output=capture,
    )


def ffprobe_duration(path: Path) -> float:
    r = run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture=True,
    )
    return float(r.stdout.strip())


def ffprobe_summary(path: Path) -> dict:
    r = run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "stream=width,height,duration,codec_type",
            "-of", "json",
            str(path),
        ],
        capture=True,
    )
    return json.loads(r.stdout)


def ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# Core operations
# ---------------------------------------------------------------------------

def prep_audio(input_path: Path, duration_s: float, out_path: Path) -> Path:
    """Trim/normalize audio for a lip-sync window."""
    ensure_parent(out_path)
    run(
        [
            "ffmpeg", "-y",
            "-i", str(input_path),
            "-t", str(duration_s),
            "-ac", str(AUDIO_CHANNELS),
            "-ar", str(AUDIO_RATE),
            str(out_path),
        ]
    )
    size = out_path.stat().st_size
    print(f"prep-audio → {out_path} ({size} bytes, {duration_s}s)")
    return out_path


def extract_frames(video: Path, times: Iterable[float], outdir: Path) -> List[Path]:
    """Extract stills at given timestamps (seconds)."""
    outdir.mkdir(parents=True, exist_ok=True)
    paths: List[Path] = []
    for i, t in enumerate(times):
        out = outdir / f"frame_{i:02d}_{t:.2f}s.jpg"
        run(
            [
                "ffmpeg", "-y",
                "-ss", str(t),
                "-i", str(video),
                "-vframes", "1",
                "-update", "1",
                str(out),
            ]
        )
        paths.append(out)
        print(f"extract → {out}")
    return paths


def stitch(
    clips: Sequence[Path],
    audio: Path,
    out_path: Path,
    *,
    width: int = TARGET_W,
    height: int = TARGET_H,
) -> Path:
    """
    Concat silent performance clips + mux owner audio.
    Performance lip-sync only (mouth motion), not phoneme-locked.
    """
    if not clips:
        raise SystemExit("stitch requires at least one video clip")
    ensure_parent(out_path)

    n = len(clips)
    inputs: List[str] = []
    filter_parts: List[str] = []

    for i, clip in enumerate(clips):
        inputs.extend(["-i", str(clip)])
        filter_parts.append(
            f"[{i}:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},setsar=1,fps={TARGET_FPS},format=yuv420p[v{i}]"
        )

    inputs.extend(["-i", str(audio)])
    concat_in = "".join(f"[v{j}]" for j in range(n))
    filter_parts.append(f"{concat_in}concat=n={n}:v=1:a=0[outv]")
    filter_parts.append(
        f"[{n}:a]aresample=48000,aformat=channel_layouts=stereo[outa]"
    )
    filter_complex = ";".join(filter_parts)

    run(
        [
            "ffmpeg", "-y",
            *inputs,
            "-filter_complex", filter_complex,
            "-map", "[outv]",
            "-map", "[outa]",
            "-c:v", "libx264",
            "-crf", str(VIDEO_CRF),
            "-preset", "medium",
            "-c:a", "aac",
            "-b:a", AAC_BITRATE,
            str(out_path),
        ]
    )

    summary = ffprobe_summary(out_path)
    print(f"stitch → {out_path}")
    print(json.dumps(summary, indent=2))
    return out_path


def pipeline(
    video: Path,
    audio: Path,
    out_path: Path,
    *,
    duration_s: float = 45.0,
    frame_times: Optional[Sequence[float]] = None,
    workdir: Optional[Path] = None,
) -> dict:
    """
    End-to-end local prep for performance lip-sync:
      1) prep audio window
      2) extract keyframes (for Imagine re-animation outside this CLI)
      3) if source already has multiple 15s segments elsewhere, stitch is separate

    This CLI does NOT call Imagine (chat agent owns generation).
    It prepares assets + stitches clips the agent (or you) produce.
    """
    for bad in FORBIDDEN_PROVIDERS:
        # hard guard — refuse if someone tries to wire forbidden env
        if bad in (sys.argv and " ".join(sys.argv).lower() or ""):
            raise SystemExit(f"FORBIDDEN provider path: {bad}")

    tmp_root = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="lip_sync_"))
    tmp_root.mkdir(parents=True, exist_ok=True)
    frames_dir = tmp_root / "frames"
    audio_out = tmp_root / "audio_window.wav"

    times = list(frame_times) if frame_times else [1.5, 17.0, 37.0]
    # clamp audio to duration
    audio_len = ffprobe_duration(audio)
    use_dur = min(float(duration_s), audio_len)

    prep_audio(audio, use_dur, audio_out)
    frames = extract_frames(video, times, frames_dir)

    # If the input video is already the full performance cut, re-mux audio cleanly
    remuxed = tmp_root / "remux.mp4"
    run(
        [
            "ffmpeg", "-y",
            "-i", str(video),
            "-i", str(audio_out),
            "-map", "0:v:0",
            "-map", "1:a:0",
            "-c:v", "libx264",
            "-crf", str(VIDEO_CRF),
            "-preset", "medium",
            "-c:a", "aac",
            "-b:a", AAC_BITRATE,
            "-shortest",
            "-vf",
            f"scale={TARGET_W}:{TARGET_H}:force_original_aspect_ratio=increase,"
            f"crop={TARGET_W}:{TARGET_H},setsar=1,fps={TARGET_FPS},format=yuv420p",
            str(remuxed),
        ]
    )
    ensure_parent(out_path)
    shutil.copy2(remuxed, out_path)

    meta = {
        "mode": "performance",
        "providers": ["imagine", "ffmpeg"],
        "forbidden": list(FORBIDDEN_PROVIDERS),
        "duration_s": use_dur,
        "frames": [str(p) for p in frames],
        "audio_window": str(audio_out),
        "output": str(out_path),
        "note": (
            "Performance lip-sync (mouth motion). "
            "Re-animate frames via Imagine with lip-sync prompts, "
            "then: python main.py stitch --audio ... --clips ..."
        ),
    }
    meta_path = out_path.with_suffix(".json")
    meta_path.write_text(json.dumps(meta, indent=2))
    print(json.dumps(meta, indent=2))
    return meta


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="lip_sync",
        description="Private lip_sync tool — Imagine + FFmpeg only (no ElevenLabs).",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    pa = sub.add_parser("prep-audio", help="Trim/normalize audio window")
    pa.add_argument("--input", "-i", type=Path, required=True)
    pa.add_argument("--duration", "-d", type=float, default=45.0)
    pa.add_argument("--out", "-o", type=Path, required=True)

    pe = sub.add_parser("extract", help="Extract keyframes for re-animation")
    pe.add_argument("--video", "-v", type=Path, required=True)
    pe.add_argument("--times", "-t", type=str, default="1.5,17,37",
                    help="Comma-separated seconds")
    pe.add_argument("--outdir", type=Path, required=True)

    ps = sub.add_parser("stitch", help="Concat performance clips + mux audio")
    ps.add_argument("--audio", "-a", type=Path, required=True)
    ps.add_argument("--clips", "-c", nargs="+", type=Path, required=True)
    ps.add_argument("--out", "-o", type=Path, required=True)
    ps.add_argument("--width", type=int, default=TARGET_W)
    ps.add_argument("--height", type=int, default=TARGET_H)

    pp = sub.add_parser("pipeline", help="Prep audio + frames + remux from source video")
    pp.add_argument("--video", "-v", type=Path, required=True)
    pp.add_argument("--audio", "-a", type=Path, required=True)
    pp.add_argument("--duration", "-d", type=float, default=45.0)
    pp.add_argument("--times", "-t", type=str, default="1.5,17,37")
    pp.add_argument("--out", "-o", type=Path, required=True)
    pp.add_argument("--workdir", type=Path, default=None)

    sub.add_parser("info", help="Show tool policy + version")

    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.cmd == "info":
        print(
            json.dumps(
                {
                    "tool": "lip_sync",
                    "entry": "lip_sync/main.py",
                    "mode": "performance",
                    "providers": ["imagine", "ffmpeg"],
                    "forbidden": list(FORBIDDEN_PROVIDERS),
                    "owner_private": True,
                },
                indent=2,
            )
        )
        return 0

    if args.cmd == "prep-audio":
        prep_audio(args.input, args.duration, args.out)
        return 0

    if args.cmd == "extract":
        times = [float(x) for x in args.times.split(",") if x.strip()]
        extract_frames(args.video, times, args.outdir)
        return 0

    if args.cmd == "stitch":
        stitch(args.clips, args.audio, args.out, width=args.width, height=args.height)
        return 0

    if args.cmd == "pipeline":
        times = [float(x) for x in args.times.split(",") if x.strip()]
        pipeline(
            args.video,
            args.audio,
            args.out,
            duration_s=args.duration,
            frame_times=times,
            workdir=args.workdir,
        )
        return 0

    parser.error(f"unknown command {args.cmd}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
