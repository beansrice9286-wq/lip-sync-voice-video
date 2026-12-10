#!/usr/bin/env bash
# stitch_voice_Video.sh <out_mp4> <audio> <clip1> [clip2 ...]
set -euo pipefail
OUT="${1:?}"; shift
AUDIO="${1:?}"; shift
[[ $# -ge 1 ]] || { echo "need clips"; exit 1; }
N=$#
i=0
INPUTS=()
FILTER=""
for clip in "$@"; do
  INPUTS+=(-i "$clip")
  FILTER+="[${i}:v]scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,setsar=1,fps=24,format=yuv420p[v${i}];"
  i=$((i+1))
done
INPUTS+=(-i "$AUDIO")
CIN=""
for ((j=0;j<N;j++)); do CIN+="[v${j}]"; done
FILTER+="${CIN}concat=n=${N}:v=1:a=0[outv];[${N}:a]aresample=48000,aformat=channel_layouts=stereo[outa]"
ffmpeg -y "${INPUTS[@]}" -filter_complex "$FILTER" \
  -map "[outv]" -map "[outa]" \
  -c:v libx264 -crf 18 -preset medium -c:a aac -b:a 192k \
  "$OUT" 2>/dev/null
ffprobe -v error -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 "$OUT"
echo "voice_Video out: $OUT"
