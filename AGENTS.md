# Agent job

You are the coding agent in this repo, opened in Cursor. Build the phoneme path. Do not wait for another prompt.

The spec is `docs/phoneme-sync-brief.md`. Implement that file. It is the assignment from the 2026-12-21 Imagine plate: the mouth moves, and it is not locked to the vocal.

## Do not break

- `python3 lip_sync/main.py` commands `info`, `prep-audio`, `extract`, `stitch`, `pipeline`
- `tests/test_cli.py`, `tests/smoke.sh`, `tests/prompts.test.mjs`, and `.github/workflows/ci.yml`
- The provider guard in `lip_sync/main.py`. No ElevenLabs, HeyGen, Aurora, VEED, or Sync Labs. Local models only.
- The browser prompt page in `web/`

The performance stitch path stays. Phoneme sync is a new command beside it, not a replacement.

## Done when

- `python3 lipsync_tool.py --help` matches the brief
- `python3 lip_sync/main.py sync --help` is that same command
- A run with no model weights exits non-zero and prints the install step. It does not invent mouth pixels.
- A plate with the face past 30° or the mouth hidden on more than 10% of frames exits 2 and names the seconds to regenerate in Imagine
- Existing tests still pass
- New tests cover the gate math, the closure log, and argparse. They must pass with no GPU.

When those are true, add one README section for `sync` and stop. Do not widen the tool.
