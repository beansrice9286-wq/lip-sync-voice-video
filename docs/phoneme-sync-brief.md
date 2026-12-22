# Phoneme sync — build this

Imagine is the performance plate. It makes plausible singing. It does not lock the mouth to a vocal. Do not ask it to.

Split the job.

1. **Plate.** A 5–8s Imagine clip. Face mostly front, head movement small, mouth visible, no hands over the mouth, no fast turns. The plate prompt is performance, not lyrics: "mouth gently moving as if singing, lips visible, head mostly still, no dialogue."
2. **Audio is the source of truth.** Final Suno vocal stem if it exists. Otherwise separate vocals. Trim to the clip before anything else.
3. **Lip sync is a model, after Imagine.** Not a text prompt.
4. **Composite only the mouth.** Face-crop models soften the mouth. Blend the mouth and jaw back onto the original plate. Hair, light, and effects stay untouched.
5. **Check timing.** Phoneme alignment picks the clip start on a phrase boundary and checks closures. Viewers catch P/B/M first.

## Command

Both of these call one implementation:

```bash
python3 lipsync_tool.py \
  --video imagine.mp4 \
  --audio song.wav \
  --start 12.5 \
  --duration 8 \
  --out final.mp4

python3 lip_sync/main.py sync \
  --video imagine.mp4 \
  --audio song.wav \
  --start 12.5 \
  --duration 8 \
  --out final.mp4
```

`lipsync_tool.py` at the repo root is a thin entry. The code lives under `lip_sync/phoneme/`.

### Flags

| Flag | Default | Meaning |
|------|---------|---------|
| `--video` | required | Imagine plate |
| `--audio` | required | Full mix or stem |
| `--stem` | off | This audio is already a vocal stem. Skip separation. |
| `--start` | `0` | Seconds into the **audio** where the phrase begins |
| `--plate-start` | `0` | Seconds into the video. The plate is often already the clip. |
| `--duration` | `8` | Seconds. Warn on stderr when it is outside 5–8. Still run. |
| `--out` | required | Master mp4. Same resolution and aspect as the plate. |
| `--nudge-ms` | `0` | Shift the vocal relative to the picture, clamped to ±200. Positive means the vocal hits later. |
| `--strength` | `0.65` | How hard the model may rewrite the mouth. `0` leaves the plate. |
| `--held-vowel-strength` | `0.45` | Lower pull on a vowel held longer than 280ms. Singing is not speech. Speech models close too early. |
| `--backend` | `latentsync` | `latentsync`, then `musetalk`. `wav2lip` only if explicitly asked. |
| `--download-weights` | off | Do not fetch multi-GB weights unless this is set. |

`--start` is the phrase in the song. `--plate-start` is the in-point on the video. They are not the same clock.

## Pipeline

Stop on the first hard failure. Do not spend GPU time on a plate that already failed the gate.

1. **Trim with ffmpeg.** Cut audio to `--start` + `--nudge-ms` for `--duration`. Write a 16 kHz mono wav for the model and the aligner. Keep a 48 kHz (or source-rate) master for the final mux. Cut the video from `--plate-start` for the same duration. Reuse `probe` and the ffmpeg helpers already in `lip_sync/main.py`. Do not resample the master to a new rate if the source is already fine.
2. **Vocals.** If `--stem` is absent, run Demucs two-stem (`htdemucs`, vocals only) on the trimmed audio. If Demucs is not installed, exit 1 with the pip install line. Do not sync against a full mix and pretend it was a stem.
3. **Face gate.** MediaPipe Face Landmarker, image mode, one face, blendshapes on. Sample at least every 100ms.
   - Yaw from the cheeks and the nose tip (landmark yaw is enough; the transformation matrix may confirm it). Absolute yaw over 30° is a bad frame.
   - No face, mouth landmarks out of frame, or mean mouth visibility under 0.5 is occluded.
   - If bad frames are more than 10% of samples: exit **2**. Stderr names the ranges, merged when gaps are under 0.35s:
     ```
     FAIL plate
     face turned past 30° or mouth occluded on 18% of frames (limit 10%)
     regenerate in Imagine: 1.0–1.4s, 6.8–7.2s
     ```
   - Wide smile plus a dropped jaw is a laugh frame. Warn with the times. Do not fail the plate for that alone. Those frames sync badly; say so.
4. **Model on the face crop, not the full frame.**
   - Preferred: LatentSync, directory from `LATENTSYNC_DIR`.
   - Fallback: MuseTalk, directory from `MUSETALK_DIR`, when LatentSync is missing or `--backend musetalk`.
   - Wav2Lip only when `--backend wav2lip`. It is the blurriest mouth. Never upscale a full-frame Wav2Lip output. Sync the crop, then composite.
   - Missing weights: exit 1. Print which env var is unset and the upstream repo to clone. Do not download unless `--download-weights`. Do not draw a fake mouth.
   - Pass `--strength`. On held vowels, pass `--held-vowel-strength` when the model exposes a scale. If it does not, document that in the log line and continue at `--strength`.
5. **Composite.** Feathered mask around the mouth and jaw only. Match color to the plate (mean and variance inside the mask is enough; Poisson if you already have a small implementation). Match grain by leaving plate pixels outside the mask untouched. Hair, ribbons, background, and eyes stay the original frames.
6. **Mux.** Map the 48 kHz master, not the 16 kHz analysis wav. `-movflags +faststart`. Also write siblings next to `--out`:
   - `*-9x16.mp4` center crop or pad, no upscale
   - `*-16x9.mp4` the same way
   The master file keeps the plate's own frame size.
7. **QA.** Next to `--out`:
   - `*.qa.jpg` contact sheet, one frame every 0.5s, time burned in, pass/fail from the gate
   - `*.closures.txt` P/B/M times from WhisperX forced alignment on the vocal stem
   - `*.waveform.png` is optional. The contact sheet must be real frames, not a diagram.

WhisperX is required for the closure log, not for the pixels. If it is missing, still write the video when the gate passed, put `closures: SKIPPED (whisperx not installed)` in the txt, and warn on stderr. A missing aligner is not a plate failure.

Closure lines, seconds from the start of the cut:

```
0.420  p
1.180  b
2.005  m
```

Map aligned words to letters. A closure is each `p`, `b`, or `m`. Log the letter, not the word.

## Rules that actually change the result

- Short clips. 5–8s, cut on a phrase, stitch with the existing `stitch` command. Long takes drift. The tool warns. It does not refuse.
- Front face, mouth clear, even light on the lips. Extreme smile and laugh frames confuse the model. Teeth especially.
- Sustained vowels stay open. Do not let a speech model slam them shut. That is what `--held-vowel-strength` is for.
- If closures miss, the next run is `--nudge-ms` of about 40–80, not a new Imagine plate.
- Generate the plate at full resolution. Sync the face crop. Composite. Never upscale a full-frame Wav2Lip render and call it the shot.

## Layout

```
lip_sync/phoneme/__init__.py
lip_sync/phoneme/cli.py        # argparse shared by both entry points
lip_sync/phoneme/audio.py      # trim, 16 kHz copy, 48 kHz master
lip_sync/phoneme/separate.py   # demucs
lip_sync/phoneme/face.py       # gate, yaw, occlusion, laugh warning
lip_sync/phoneme/sync_model.py # LatentSync, MuseTalk, Wav2Lip
lip_sync/phoneme/composite.py  # feathered mouth, color match
lip_sync/phoneme/align.py      # WhisperX P/B/M
lip_sync/phoneme/qa.py         # contact sheet
lipsync_tool.py                # calls lip_sync.phoneme.cli:main
requirements-phoneme.txt       # extra. Not imported by the ffmpeg CLI.
```

Wire `sync` in `lip_sync/main.py` by delegating to `lip_sync.phoneme.cli`. Do not fold phoneme imports into the module top of `main.py`. The ffmpeg tool has to run on a machine with no torch.

`requirements-phoneme.txt` may list `mediapipe`, `openai-whisper` or `whisperx`, `demucs`, and the note that LatentSync and MuseTalk are git installs via `LATENTSYNC_DIR` and `MUSETALK_DIR`. Do not add those packages to `pyproject.toml` required dependencies. Do not install them in `.github/workflows/ci.yml`.

## Tests

New tests under `tests/`, no GPU, no network:

- Argparse accepts the brief's command and rejects a missing `--out`.
- Yaw over 30° and an occluded run over 10% produce exit-style messages with merged second ranges. Feed synthetic landmark samples. Do not load MediaPipe in the unit test.
- Closure formatting turns word timings plus letters into `p` / `b` / `m` lines.
- Held-vowel strength drops only when the vowel is longer than 280ms. A `p` keeps full strength.

Existing tests stay green. Run `python3 -m pytest tests/test_cli.py` or the repo's current runner, plus `bash tests/smoke.sh` if ffmpeg is present, plus `node --test tests/prompts.test.mjs`.

## Out of scope

- Replacing `stitch`, `prep-audio`, `extract`, or `pipeline`
- Paid vendors. The brief names Sync Labs, Hedra, and Runway as quality references. They are not dependencies. Do not add API keys, webhooks, or `--provider`.
- A new web app. `web/` already builds Imagine prompts and a one-second nudge. Leave it.
- Downloading weights during tests or CI

## Plate prompt, if you touch `docs/prompt-library.md`

One phrase per clip. Mouth visible. Head still. Camera locked. Do not paste a whole lyric and expect the mouth to match it. Three takes, then pick the one whose closures land nearest the beat, then nudge. That reverse-sync note can be a short paragraph. It is not a second tool.
