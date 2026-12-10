#!/usr/bin/env bash
# End-to-end smoke test with tiny lavfi media. No network, no real footage.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

ff() {
  ffmpeg -y -nostdin -hide_banner -loglevel error "$@"
}

echo "generate tiny media"
ff -f lavfi -i testsrc=size=320x240:rate=24:duration=3 \
  -pix_fmt yuv420p -c:v libx264 -preset ultrafast "$TMP/short.mp4"
ff -f lavfi -i testsrc=size=160x120:rate=24:duration=20 \
  -pix_fmt yuv420p -c:v libx264 -preset ultrafast "$TMP/long.mp4"
ff -f lavfi -i testsrc=size=1280x720:rate=24:duration=1 \
  -pix_fmt yuv420p -c:v libx264 -preset ultrafast -g 24 "$TMP/hd1.mp4"
ff -f lavfi -i testsrc=size=1280x720:rate=24:duration=1 \
  -pix_fmt yuv420p -c:v libx264 -preset ultrafast -g 24 "$TMP/hd2.mp4"
ff -f lavfi -i "sine=frequency=440:sample_rate=48000:duration=3" \
  -c:a pcm_s16le "$TMP/tone48.wav"
ff -f lavfi -i "sine=frequency=440:sample_rate=44100:duration=3" \
  -c:a pcm_s16le "$TMP/tone44.wav"
ff -f lavfi -i "sine=frequency=440:sample_rate=48000:duration=2,volume=-30dB" \
  -c:a pcm_s16le "$TMP/quiet.wav"

CLI=(python3 "$ROOT/lip_sync/main.py")

echo "info includes version"
"${CLI[@]}" info | grep -q '"version": "1.1.0"'

echo "short-clip pipeline (default times 1.5,17,37)"
"${CLI[@]}" pipeline \
  -v "$TMP/short.mp4" -a "$TMP/tone48.wav" -d 45 \
  -o "$TMP/pipe.mp4" --workdir "$TMP/work" --preset ultrafast \
  >"$TMP/pipe.out" 2>"$TMP/pipe.err"
test -s "$TMP/pipe.mp4"
test -s "$TMP/pipe.json"
# 17s and 37s are past a 3s clip; 1.5s is not.
grep -q "clamped 17.00s" "$TMP/pipe.err"
grep -q "clamped 37.00s" "$TMP/pipe.err"
if grep -q "clamped 1.50s" "$TMP/pipe.err"; then
  echo "1.5s was clamped on a 3s clip" >&2
  exit 1
fi
mapfile -t frames < <(find "$TMP/work/frames" -type f -size +1k | sort)
if [[ ${#frames[@]} -ne 3 ]]; then
  echo "expected 3 non-empty frames, got ${#frames[@]}" >&2
  exit 1
fi

echo "pipeline accepts a filename that merely contains elevenlabs"
cp "$TMP/short.mp4" "$TMP/my_elevenlabs_ref.mp4"
"${CLI[@]}" pipeline \
  -v "$TMP/my_elevenlabs_ref.mp4" -a "$TMP/tone48.wav" -d 2 \
  -o "$TMP/named.mp4" --workdir "$TMP/work-named" --preset ultrafast \
  >"$TMP/named.out" 2>"$TMP/named.err"
test -s "$TMP/named.mp4"
if grep -q "FORBIDDEN" "$TMP/named.err"; then
  echo "innocent filename was rejected" >&2
  cat "$TMP/named.err" >&2
  exit 1
fi

echo "explicit provider is still rejected"
set +e
msg="$("${CLI[@]}" pipeline --provider elevenlabs -v "$TMP/short.mp4" -a "$TMP/tone48.wav" -o "$TMP/nope.mp4" 2>&1)"
code=$?
set -e
if [[ $code -eq 0 ]]; then
  echo "provider flag should fail" >&2
  exit 1
fi
grep -q "FORBIDDEN provider path: elevenlabs" <<<"$msg"

echo "last-frame png extract"
"${CLI[@]}" extract -v "$TMP/short.mp4" -t last --format png --outdir "$TMP/last" \
  >"$TMP/last.out" 2>"$TMP/last.err"
python3 - "$TMP/last" <<'PY'
import sys
from pathlib import Path
root = Path(sys.argv[1])
files = list(root.glob("*.png"))
if len(files) != 1:
    raise SystemExit(f"expected 1 png, got {files}")
data = files[0].read_bytes()
if not data.startswith(b"\x89PNG") or len(data) < 500:
    raise SystemExit(f"bad png {files[0]} size={len(data)}")
print("last frame", files[0].name, len(data))
PY
# The last frame should match a seek to duration - 1/fps, not an earlier frame.
ff -ss 2.958333 -i "$TMP/short.mp4" -frames:v 1 -update 1 "$TMP/ref-last.png"
ff -ss 1.5 -i "$TMP/short.mp4" -frames:v 1 -update 1 "$TMP/ref-mid.png"
python3 - "$TMP/last" "$TMP/ref-last.png" "$TMP/ref-mid.png" <<'PY'
import subprocess
import sys
from pathlib import Path

def raw(path: str) -> bytes:
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        check=True, capture_output=True,
    )
    return proc.stdout

last = raw(str(next(Path(sys.argv[1]).glob("*.png"))))
ref = raw(sys.argv[2])
mid = raw(sys.argv[3])
if last != ref:
    raise SystemExit("last-frame extract does not match the final frame")
if last == mid:
    raise SystemExit("last frame unexpectedly matches the 1.5s frame")
print("last frame matches duration-1/fps")
PY

echo "long clip keeps 1.5s and clamps 37s"
"${CLI[@]}" extract -v "$TMP/long.mp4" -t 1.5,37 --outdir "$TMP/longf" \
  >"$TMP/long.out" 2>"$TMP/long.err"
grep -q "clamped 37.00s" "$TMP/long.err"
if grep -q "clamped 1.50s" "$TMP/long.err"; then
  echo "1.5s was clamped on a 20s clip" >&2
  exit 1
fi
test -s "$TMP/longf/frame_00_1.50s.jpg"
find "$TMP/longf" -type f -size +1k | grep -q .

echo "prep-audio normalizes, preserves rate, and honors --start"
"${CLI[@]}" prep-audio -i "$TMP/quiet.wav" -d 2 -o "$TMP/norm.wav"
rate="$(ffprobe -v error -select_streams a:0 -show_entries stream=sample_rate -of csv=p=0 "$TMP/norm.wav")"
channels="$(ffprobe -v error -select_streams a:0 -show_entries stream=channels -of csv=p=0 "$TMP/norm.wav")"
test "$rate" = "48000"
test "$channels" = "2"
mean="$(ffmpeg -hide_banner -i "$TMP/norm.wav" -af volumedetect -f null - 2>&1 | awk -F': ' '/mean_volume/ {print $2}' | tr -d ' dB')"
python3 - "$mean" <<'PY'
import sys
mean = float(sys.argv[1])
if mean < -25:
    raise SystemExit(f"loudnorm did not raise a -30 dB sine (mean {mean} dB)")
print("normalized mean", mean)
PY

"${CLI[@]}" prep-audio -i "$TMP/tone48.wav" -d 1 --start 1 --no-normalize -o "$TMP/win.wav" \
  >"$TMP/win.out" 2>"$TMP/win.err"
rate="$(ffprobe -v error -select_streams a:0 -show_entries stream=sample_rate -of csv=p=0 "$TMP/win.wav")"
dur="$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$TMP/win.wav")"
test "$rate" = "48000"
python3 - "$dur" <<'PY'
import sys
dur = float(sys.argv[1])
if not 0.9 <= dur <= 1.1:
    raise SystemExit(f"window duration {dur}")
print("window", dur)
PY

"${CLI[@]}" prep-audio -i "$TMP/tone48.wav" -d 1 --sample-rate 44100 --no-normalize -o "$TMP/forced.wav"
rate="$(ffprobe -v error -select_streams a:0 -show_entries stream=sample_rate -of csv=p=0 "$TMP/forced.wav")"
test "$rate" = "44100"

echo "stitch re-encodes mismatched clips, warns on length, keeps 44.1 kHz"
"${CLI[@]}" stitch -a "$TMP/tone44.wav" -c "$TMP/short.mp4" "$TMP/short.mp4" \
  -o "$TMP/enc.mp4" --preset ultrafast \
  >"$TMP/enc.out" 2>"$TMP/enc.err"
grep -q "warning:" "$TMP/enc.err"
grep -q -- "-c:v libx264" "$TMP/enc.out"
width="$(ffprobe -v error -select_streams v:0 -show_entries stream=width -of csv=p=0 "$TMP/enc.mp4")"
arate="$(ffprobe -v error -select_streams a:0 -show_entries stream=sample_rate -of csv=p=0 "$TMP/enc.mp4")"
test "$width" = "1280"
test "$arate" = "44100"

echo "pipeline stream-copies a clip that is already 1280x720"
"${CLI[@]}" pipeline -v "$TMP/hd1.mp4" -a "$TMP/tone44.wav" -d 1 \
  -o "$TMP/pipecopy.mp4" --workdir "$TMP/work-copy" --preset ultrafast \
  >"$TMP/pipecopy.out" 2>"$TMP/pipecopy.err"
grep -q -- "-c:v copy" "$TMP/pipecopy.out"
if grep -q "libx264" "$TMP/pipecopy.out"; then
  echo "pipeline re-encoded a matching clip" >&2
  exit 1
fi
test -s "$TMP/pipecopy.mp4"

echo "stitch stream-copies matching clips"
"${CLI[@]}" stitch -a "$TMP/tone44.wav" -c "$TMP/hd1.mp4" "$TMP/hd2.mp4" \
  -o "$TMP/copy.mp4" \
  >"$TMP/copy.out" 2>"$TMP/copy.err"
grep -q -- "-c:v copy" "$TMP/copy.out"
if grep -q -- "-c:v libx264" "$TMP/copy.out"; then
  echo "matching clips were re-encoded" >&2
  cat "$TMP/copy.out" >&2
  exit 1
fi
vdur="$(ffprobe -v error -select_streams v:0 -show_entries stream=duration -of csv=p=0 "$TMP/copy.mp4")"
python3 - "$vdur" <<'PY'
import sys
dur = float(sys.argv[1])
if not 1.8 <= dur <= 2.2:
    raise SystemExit(f"copied video duration {dur}")
print("copied", dur)
PY

echo "stitch --shortest, alac, trim, crossfade, speed"
"${CLI[@]}" stitch -a "$TMP/tone44.wav" -c "$TMP/hd1.mp4" "$TMP/hd2.mp4" \
  -o "$TMP/short-out.mp4" --shortest --audio-codec alac \
  >"$TMP/short-out.out" 2>"$TMP/short-out.err"
acodec="$(ffprobe -v error -select_streams a:0 -show_entries stream=codec_name -of csv=p=0 "$TMP/short-out.mp4")"
test "$acodec" = "alac"
adur="$(ffprobe -v error -select_streams a:0 -show_entries stream=duration -of csv=p=0 "$TMP/short-out.mp4")"
python3 - "$adur" <<'PY'
import sys
dur = float(sys.argv[1])
# Video is 2s and --shortest must not keep the whole 3s song.
if dur > 2.3:
    raise SystemExit(f"--shortest left audio at {dur}s")
print("shortest audio", dur)
PY

"${CLI[@]}" stitch -a "$TMP/tone44.wav" -c "$TMP/hd1.mp4" \
  -o "$TMP/audiocopy.mp4" --audio-codec copy --video-mode copy \
  >"$TMP/audiocopy.out"
copied_audio="$(ffprobe -v error -select_streams a:0 -show_entries stream=codec_name -of csv=p=0 "$TMP/audiocopy.mp4")"
test "$copied_audio" = "pcm_s16le"

"${CLI[@]}" stitch -a "$TMP/tone44.wav" -c "$TMP/short.mp4" "$TMP/short.mp4" \
  --trim 0:0.4 --trim 0.2:0.4 --preset ultrafast -o "$TMP/trim.mp4" \
  >"$TMP/trim.out"
tdur="$(ffprobe -v error -select_streams v:0 -show_entries stream=duration -of csv=p=0 "$TMP/trim.mp4")"
python3 - "$tdur" <<'PY'
import sys
dur = float(sys.argv[1])
if not 0.7 <= dur <= 1.05:
    raise SystemExit(f"trimmed duration {dur}")
print("trimmed", dur)
PY

"${CLI[@]}" stitch -a "$TMP/tone44.wav" -c "$TMP/short.mp4" "$TMP/short.mp4" \
  --crossfade 0.25 --preset ultrafast -o "$TMP/fade.mp4" \
  >"$TMP/fade.out"
fdur="$(ffprobe -v error -select_streams v:0 -show_entries stream=duration -of csv=p=0 "$TMP/fade.mp4")"
python3 - "$fdur" <<'PY'
import sys
dur = float(sys.argv[1])
# 3s + 3s - 0.25s
if not 5.5 <= dur <= 6.0:
    raise SystemExit(f"crossfade duration {dur}")
print("crossfade", dur)
PY

"${CLI[@]}" stitch -a "$TMP/tone44.wav" -c "$TMP/short.mp4" \
  --speed 2 --preset ultrafast -o "$TMP/fast.mp4" \
  >"$TMP/fast.out"
sdur="$(ffprobe -v error -select_streams v:0 -show_entries stream=duration -of csv=p=0 "$TMP/fast.mp4")"
python3 - "$sdur" <<'PY'
import sys
dur = float(sys.argv[1])
if not 1.3 <= dur <= 1.7:
    raise SystemExit(f"speed duration {dur}")
print("speed", dur)
PY

echo "prep-audio stream-copies a matching wav window"
ff -f lavfi -i "sine=frequency=440:sample_rate=48000:duration=3" -ac 2 -c:a pcm_s16le "$TMP/stereo.wav"
"${CLI[@]}" prep-audio -i "$TMP/stereo.wav" -d 1 --no-normalize -o "$TMP/copywav.wav" \
  >"$TMP/copywav.out"
grep -q -- "-c copy" "$TMP/copywav.out"

echo "bash helpers delegate to the CLI"
bash "$ROOT/lip_sync/prep_audio.sh" "$TMP/tone48.wav" 1 "$TMP/sh.wav" --no-normalize --start 0.5
test -s "$TMP/sh.wav"
bash "$ROOT/lip_sync/stitch_voice_Video.sh" "$TMP/sh.mp4" "$TMP/tone44.wav" "$TMP/hd1.mp4" "$TMP/hd2.mp4" \
  >"$TMP/sh-stitch.out" 2>"$TMP/sh-stitch.err"
test -s "$TMP/sh.mp4"
grep -q -- "-c:v copy" "$TMP/sh-stitch.out"
vcode="$(ffprobe -v error -select_streams v:0 -show_entries stream=codec_name -of csv=p=0 "$TMP/sh.mp4")"
test "$vcode" = "h264"

echo "smoke ok"
