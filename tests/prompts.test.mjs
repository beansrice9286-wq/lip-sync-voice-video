import assert from "node:assert/strict";
import test from "node:test";

import {
  buildAllPrompts,
  buildGrokImaginePrompt,
  buildMusePrompt,
  validateClip,
  DEFAULTS,
} from "../web/prompts.js";
import { requestVideoGeneration } from "../web/generation.js";

const sample = {
  ...DEFAULTS,
  songTitle: "Night Window",
  lyricLine: "Hold the light until morning",
  clipStart: "12",
  clipEnd: "18",
};

test("rejects a missing lyric and a backwards clip", () => {
  const missing = validateClip({ ...sample, lyricLine: "  " });
  assert.equal(missing.errors.length > 0, true);

  const backwards = validateClip({ ...sample, clipStart: "9", clipEnd: "4" });
  assert.match(backwards.errors.join(" "), /after clip start/);
});

test("warns when the clip is outside 4 to 8 seconds", () => {
  const short = validateClip({ ...sample, clipStart: "0", clipEnd: "2" });
  assert.equal(short.errors.length, 0);
  assert.match(short.warnings.join(" "), /4 to 8 seconds/);
});

test("Grok Imagine and Muse prompts lock identity and the exact lyric", () => {
  const prompts = buildAllPrompts(sample);

  for (const text of [prompts.grokImagine, prompts.muse, prompts.grokBot]) {
    assert.match(text, /exact face/i);
    assert.doesNotMatch(text, /api[_-]?key/i);
    assert.doesNotMatch(text, /exotic dancer|twerk/i);
  }

  assert.match(prompts.grokImagine, /"Hold the light until morning"/);
  assert.match(prompts.grokImagine, /0 to 2 seconds/);
  assert.match(prompts.grokImagine, /medium close-up/);
  assert.match(prompts.grokImagine, /opens on the first syllable/);
  assert.match(prompts.grokImagine, /Hands never cover the mouth/);
  assert.match(prompts.grokImagine, /No subtitles/);
  assert.match(prompts.grokImagine, /hot pink LOVE tank/);

  assert.match(prompts.muse, /"Hold the light until morning"/);
  assert.match(prompts.muse, /instrumental beat and crowd only/);
  assert.match(prompts.grokBot, /Night Window/);
  assert.match(prompts.grokBot, /Hold the light until morning/);
});

test("Muse sung mode asks for the lyric in the generated audio", () => {
  const sung = buildMusePrompt({ ...sample, museAudio: "sung" });
  assert.match(sung, /sings only "Hold the light until morning"/);
  assert.doesNotMatch(sung, /instrumental beat and crowd only/);
});

test("generation stays a mock and needs no key", async () => {
  const empty = await requestVideoGeneration("");
  assert.equal(empty.status, "mock");
  assert.equal(empty.ok, false);

  const prompt = buildGrokImaginePrompt(sample);
  const result = await requestVideoGeneration(prompt);
  assert.equal(result.status, "mock");
  assert.equal(result.ok, true);
  assert.match(result.message, /mock result/);
});
