# lip-sync-voice-video

**Performance lip-sync toolkit** for music videos and talking heads.

Turn character performance clips + a song/voice track into a stitched music video with continuous mouth motion.  
Local FFmpeg CLI + prompt library. **No ElevenLabs / paid phoneme APIs.**

```
song/voice  +  character clips  →  lip_sync/main.py  →  final.mp4
```

## Install

```bash
git clone https://github.com/beansrice9286-wq/lip-sync-voice-video.git
cd lip-sync-voice-video
# needs: python3, ffmpeg, ffprobe
python3 lip_sync/main.py info
```

`info` prints the policy and the tool version.

## Quick start

```bash
# 1) Prep a 45s audio window
python3 lip_sync/main.py prep-audio -i song.wav -d 45 -o /tmp/audio45.wav

# 2) Generate 15s performance clips in your video tool
#    (see docs/prompt-library.md for mouth-motion prompts)

# 3) Stitch + mux
python3 lip_sync/main.py stitch \
  -a /tmp/audio45.wav \
  -c clip1.mp4 clip2.mp4 clip3.mp4 \
  -o final.mp4

# Or remux an existing cut + extract keyframes for re-animation
python3 lip_sync/main.py pipeline \
  -v source.mp4 -a song.wav -d 45 -o out.mp4
```

## Commands

| Command | Purpose |
|---------|---------|
| `info` | Print tool policy and version |
| `prep-audio` | Trim a window and loudness-normalize it |
| `extract` | Pull keyframes, including the last frame, as JPEG or PNG |
| `stitch` | Concat clips and mux audio (stream-copy when the clips already match) |
| `pipeline` | Audio prep + frames + remux from one source |

Timestamps past the end of a clip are clamped to the last frame, so the default `1.5,17,37` extract still works on clips shorter than 37s.

### Flags you will actually use

```bash
# Window starting 30s in. Loudness-normalized. Source sample rate kept.
python3 lip_sync/main.py prep-audio -i song.wav -d 45 --start 30 -o audio45.wav

# Force the old 44.1 kHz resample, or skip normalize.
python3 lip_sync/main.py prep-audio -i song.wav -d 45 --sample-rate 44100 -o audio45.wav
python3 lip_sync/main.py prep-audio -i song.wav -d 15 --no-normalize -o clip.wav

# Last frame as PNG (the usual start frame for the next clip).
python3 lip_sync/main.py extract -v clip.mp4 -t last --format png --outdir frames/
python3 lip_sync/main.py extract -v clip.mp4 -t 1.5,last --format png --outdir frames/

# Stream-copy video when every clip is already 1280×720 / 24fps / yuv420p H.264.
# Audio stays at the source sample rate instead of being resampled to 48 kHz.
python3 lip_sync/main.py stitch -a audio45.wav -c c1.mp4 c2.mp4 -o final.mp4

# Lossless audio, or copy the audio bitstream, and cut to the shorter stream.
python3 lip_sync/main.py stitch -a audio45.wav -c c1.mp4 c2.mp4 -o final.mp4 \
  --audio-codec alac --shortest

# Per-clip trim (START:DURATION, one per clip) or a short video crossfade.
# Both re-encode. A length mismatch prints a warning either way.
python3 lip_sync/main.py stitch -a audio45.wav -c c1.mp4 c2.mp4 -o final.mp4 \
  --trim 0:15 --trim 0.2:14.5
python3 lip_sync/main.py stitch -a audio45.wav -c c1.mp4 c2.mp4 -o final.mp4 \
  --crossfade 0.4
```

`--speed 2` plays every clip twice as fast (this also re-encodes).

`stitch --video-mode copy` refuses to scale and will not re-encode. `encode` always re-encodes to the requested size (default 1280×720). `auto` (the default) copies only when that would not change the picture.

Shell wrappers `lip_sync/prep_audio.sh` and `lip_sync/stitch_voice_Video.sh` call this CLI. Extra flags on the prep script are forwarded.

## Prompt builder

A browser page builds one Grok Imagine prompt and one Muse prompt per lyric line, then lets you play the generated clip against the song and nudge sync by up to one second.

```bash
python3 -m http.server 4173 --directory web
# open http://127.0.0.1:4173
```

Photo, audio, and video stay in the browser. Form fields and the sync offset are saved in local storage. There is no API key in the page. `Try generation` returns a mock result until a server-side generator is wired.

```bash
node --test tests/prompts.test.mjs
```

## Docs

- [code-entry.md](docs/code-entry.md) — architecture & entry points  
- [prompt-library.md](docs/prompt-library.md) — mouth-motion prompts  

## What this is / isn't

| Is | Isn't |
|----|--------|
| Continuous mouth-motion performance lip-sync | Phoneme-accurate word lock |
| Local, free, FFmpeg-based | ElevenLabs / Sync / Aurora / HeyGen |
| Works with any model that animates a still | A full cloud SaaS |

## License

MIT — see [LICENSE](LICENSE).

## Related

Built for use with character-consistent video generation (e.g. music videos of a fixed avatar). Swap in your own face references and prompts.
