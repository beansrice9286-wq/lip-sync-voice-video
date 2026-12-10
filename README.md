# lip-sync-voice-video

**Performance lip-sync toolkit** for music videos and talking heads.

Turn character performance clips + a song/voice track into a stitched music video with continuous mouth motion.  
Local FFmpeg CLI + prompt library. **No ElevenLabs / paid phoneme APIs.**

```
song/voice  +  character clips  →  lip_sync/main.py  →  final.mp4
```

## Install

```bash
git clone https://github.com/<you>/lip-sync-voice-video.git
cd lip-sync-voice-video
# needs: python3, ffmpeg, ffprobe
python3 lip_sync/main.py info
```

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
| `info` | Print tool policy |
| `prep-audio` | Trim/normalize audio window |
| `extract` | Pull keyframes for re-animation |
| `stitch` | Concat clips + mux audio → 1280×720 |
| `pipeline` | Audio prep + frames + remux from one source |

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
