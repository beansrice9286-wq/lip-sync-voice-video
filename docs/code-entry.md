# Code entry

CLI for the **lip_sync / voice_Video** performance pipeline:

```bash
python3 lip_sync/main.py info
python3 lip_sync/main.py prep-audio -i song.wav -d 45 -o audio45.wav
python3 lip_sync/main.py extract -v source.mp4 -t 1.5,17,37 --outdir frames/
python3 lip_sync/main.py stitch -a audio45.wav -c c1.mp4 c2.mp4 c3.mp4 -o final.mp4
python3 lip_sync/main.py pipeline -v source.mp4 -a song.wav -d 45 -o out.mp4
```

## Architecture

| Layer | Responsibility |
|--------|----------------|
| Character + mouth-motion video | Your image/video model (e.g. Grok Imagine `image_to_video` with lip-sync prompts) |
| Audio trim · frame extract · stitch · remux | **`lip_sync/main.py`** (FFmpeg) |

## Policy

- **Mode:** performance lip-sync (continuous mouth motion), not phoneme-locked
- **Providers:** your video model + FFmpeg
- **Not included:** ElevenLabs Sync, Aurora, HeyGen avatar lip-sync, or any paid phoneme vendor

Phoneme-accurate lip-sync needs a dedicated audio-driven model; this repo intentionally stays on the free/local FFmpeg path.
