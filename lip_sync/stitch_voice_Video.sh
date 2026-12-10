#!/usr/bin/env bash
# stitch_voice_Video.sh <out_mp4> <audio> <clip1> [clip2 ...]
# Delegates to the Python CLI (stream-copy when clips match, source audio rate).
# For trim, crossfade, --shortest, or --audio-codec, call lip_sync/main.py stitch directly.
set -euo pipefail
OUT="${1:?output}"
shift
AUDIO="${1:?audio}"
shift
if [[ $# -lt 1 ]]; then
  echo "need clips" >&2
  exit 1
fi
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
exec python3 "$ROOT/lip_sync/main.py" stitch -o "$OUT" -a "$AUDIO" -c "$@"
