#!/usr/bin/env bash
# prep_audio.sh <input> <duration_s> <output_wav> [extra lip_sync flags...]
# Delegates to the Python CLI so normalize, --start, and sample-rate stay in one place.
# Extra flags are forwarded, for example: --no-normalize --start 30 --sample-rate 44100
set -euo pipefail
IN="${1:?input}"
DUR="${2:?duration_s}"
OUT="${3:?output}"
shift 3
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
exec python3 "$ROOT/lip_sync/main.py" prep-audio -i "$IN" -d "$DUR" -o "$OUT" "$@"
