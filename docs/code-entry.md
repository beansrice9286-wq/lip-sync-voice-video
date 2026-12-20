# Code entry

CLI for the **lip_sync / voice_Video** performance pipeline:

```bash
python3 lip_sync/main.py info
python3 lip_sync/main.py prep-audio -i song.wav -d 45 --start 30 -o audio45.wav
python3 lip_sync/main.py extract -v source.mp4 -t 1.5,last --format png --outdir frames/
python3 lip_sync/main.py stitch -a audio45.wav -c c1.mp4 c2.mp4 c3.mp4 -o final.mp4
python3 lip_sync/main.py pipeline -v source.mp4 -a song.wav -d 45 -o out.mp4
```

`info` prints JSON including `version`. The default extract times are still `1.5,17,37`. Times past the end of the file become the last frame (and a warning) instead of an empty image.

```bash
# lossless reference frame for the next clip
python3 lip_sync/main.py extract -v clip.mp4 -t last --format png --outdir frames/

# keep source sample rate; --sample-rate 44100 opts back into a resample
python3 lip_sync/main.py prep-audio -i song.wav -d 15 --no-normalize -o clip.wav

# copy video when clips already match; keep or copy audio; warn if lengths differ
python3 lip_sync/main.py stitch -a audio.wav -c c1.mp4 c2.mp4 -o final.mp4 \
  --audio-codec alac --shortest
python3 lip_sync/main.py stitch -a audio.wav -c c1.mp4 c2.mp4 -o final.mp4 \
  --trim 0:15 --trim 0:15 --crossfade 0.3
```

Bash helpers delegate to the same CLI:

```bash
bash lip_sync/prep_audio.sh song.wav 45 audio45.wav --start 30
bash lip_sync/stitch_voice_Video.sh final.mp4 audio45.wav c1.mp4 c2.mp4
```

## Architecture

| Layer | Responsibility |
|--------|----------------|
| Character + mouth-motion video | Your image/video model (e.g. Grok Imagine `image_to_video` with lip-sync prompts) |
| Lyric-line prompts and sync preview | **`web/`** (browser only; no API key) |
| Audio trim · frame extract · stitch · remux | **`lip_sync/main.py`** (FFmpeg) |

## Policy

- **Mode:** performance lip-sync (continuous mouth motion), not phoneme-locked
- **Providers:** your video model + FFmpeg
- **Not included:** ElevenLabs Sync, Aurora, HeyGen avatar lip-sync, or any paid phoneme vendor

Phoneme-accurate lip-sync needs a dedicated audio-driven model; this repo intentionally stays on the free/local FFmpeg path.

The provider guard blocks an explicit provider token, `--provider <name>`, a provider URL, or an env assignment such as `ELEVENLABS_API_KEY=...`. A file path that only contains that word (`my_elevenlabs_ref.mp4`) is a normal input.

## What runs once

Each input is probed once. `prep-audio` and `extract` overlap inside `pipeline`. Frames at different timestamps are extracted in parallel (`--jobs`). `stitch` uses the concat demuxer and `-c:v copy` when every clip already shares codec parameters and matches the requested size and frame rate; trim, crossfade, and `--speed` re-encode so the cut stays frame-accurate. Audio is not resampled to 48 kHz. `--audio-codec copy` keeps the source bitstream, `alac` is lossless in the mp4, and `aac` (the default) stays at the source rate.
