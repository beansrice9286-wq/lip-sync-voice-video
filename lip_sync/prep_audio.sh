#!/usr/bin/env bash
# prep_audio.sh <input> <duration_s> <output_wav>
set -euo pipefail
IN="${1:?}"; DUR="${2:?}"; OUT="${3:?}"
mkdir -p "$(dirname "$OUT")"
ffmpeg -y -i "$IN" -t "$DUR" -ac 2 -ar 44100 "$OUT" 2>/dev/null
echo "voice_Video audio ready: $OUT ($(stat -c%s "$OUT") bytes)"
