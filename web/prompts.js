/**
 * Prompt builders for the Lip Sync Prompt Builder.
 * Pure functions: no DOM, no network, no API keys.
 */

export const STORAGE_KEY = "lip-sync-prompt-builder-v1";

export const DEFAULTS = {
  songTitle: "",
  lyricLine: "",
  clipStart: "0",
  clipEnd: "6",
  outfit:
    "hot pink LOVE tank, black cargo pants with chains, layered necklaces, hoop earrings, pink wristbands",
  stageStyle:
    "dramatic curtain entrance, pink and purple stage lights, smoke, cheering crowd, vertical 9:16",
  museAudio: "silent",
  offsetMs: 0,
};

export function parseSeconds(value) {
  const n = Number(String(value).trim());
  return Number.isFinite(n) ? n : NaN;
}

export function clipDuration(start, end) {
  return end - start;
}

export function validateClip(fields) {
  const errors = [];
  const lyric = String(fields.lyricLine ?? "").trim();
  const start = parseSeconds(fields.clipStart);
  const end = parseSeconds(fields.clipEnd);

  if (!lyric) errors.push("Add the lyric line for this clip.");
  if (!Number.isFinite(start) || start < 0) {
    errors.push("Clip start must be a time in seconds, zero or greater.");
  }
  if (!Number.isFinite(end) || end < 0) {
    errors.push("Clip end must be a time in seconds, zero or greater.");
  }
  if (Number.isFinite(start) && Number.isFinite(end) && end <= start) {
    errors.push("Clip end must be after clip start.");
  }

  const duration =
    Number.isFinite(start) && Number.isFinite(end) && end > start ? end - start : NaN;
  const warnings = [];
  if (Number.isFinite(duration) && (duration < 4 || duration > 8)) {
    warnings.push(
      "Lip sync holds best when the clip is 4 to 8 seconds. This window is " +
        duration.toFixed(2) +
        " seconds."
    );
  }

  return { errors, warnings, start, end, duration, lyric };
}

function quoted(text) {
  return '"' + String(text).trim().replace(/"/g, "'") + '"';
}

function songLabel(fields) {
  const title = String(fields.songTitle ?? "").trim();
  return title ? title : "untitled song";
}

function outfitLabel(fields) {
  const outfit = String(fields.outfit ?? "").trim();
  return outfit ? outfit : DEFAULTS.outfit;
}

function stageLabel(fields) {
  const stage = String(fields.stageStyle ?? "").trim();
  return stage ? stage : DEFAULTS.stageStyle;
}

function identityLock() {
  return [
    "Keep the exact face, hair, and identity from the reference photo unchanged.",
    "Do not morph the face, swap in a different person, or add another singer.",
  ].join(" ");
}

function lipSyncBlock(lyric) {
  return [
    "Lip sync this exact line with clear mouth movement for every syllable: " + quoted(lyric),
    "Mouth closed before the first word, opens on the first syllable.",
    "Lips close naturally on m, b, and p sounds.",
    "Brief natural pause and breath between phrases.",
    "Expressive eyes looking at camera, confident stage performance, small head nods on the beat.",
    "Hands never cover the mouth. Never turn to profile during the lyric.",
  ].join(" ");
}

function entranceBlock() {
  return [
    "Dramatic stage entrance from 0 to 2 seconds: curtains part, silhouette in spotlight and smoke, then walk toward camera.",
    "Before the first word, the camera pushes in to a medium close-up, chest up, face centered.",
  ].join(" ");
}

function cleanFrame() {
  return "No subtitles, no on-screen text, no watermark.";
}

export function buildGrokImaginePrompt(fields) {
  const check = validateClip(fields);
  if (check.errors.length) {
    throw new Error(check.errors.join(" "));
  }
  const lyric = check.lyric;
  return [
    "Animate the person in the reference photo. " + identityLock(),
    "Song: " + songLabel(fields) + ". Clip window: " + check.start + "s to " + check.end + "s (" + check.duration.toFixed(2) + "s).",
    "Outfit: " + outfitLabel(fields) + ".",
    "Stage style: " + stageLabel(fields) + ".",
    "",
    entranceBlock(),
    "From 2 seconds on, the performer lip syncs the line. " + lipSyncBlock(lyric),
    "",
    "If audio can be attached, use the trimmed clip for this window. If not, perform this timing, then replace the audio later and line up the first mouth opening with the first word.",
    cleanFrame(),
  ].join("\n");
}

export function buildMusePrompt(fields) {
  const check = validateClip(fields);
  if (check.errors.length) {
    throw new Error(check.errors.join(" "));
  }
  const lyric = check.lyric;
  const silent = fields.museAudio !== "sung";
  const audioLine = silent
    ? "Audio: instrumental beat and crowd only, no singing voice and no spoken words. The mouth still performs the lyric timing exactly so a vocal track can be added later."
    : "Audio: upbeat beat, crowd cheering, a clear singing voice sings only " +
      quoted(lyric) +
      " in time with the mouth.";

  return [
    "Create a vertical video from the reference photo: a dramatic stage entrance, then lip sync to camera. " +
      identityLock(),
    "Song: " + songLabel(fields) + ". Clip window: " + check.start + "s to " + check.end + "s (" + check.duration.toFixed(2) + "s).",
    "Outfit: " + outfitLabel(fields) + ".",
    "Stage style: " + stageLabel(fields) + ".",
    "",
    "0 to 2 seconds: curtains part, silhouette in a spotlight with stage smoke, then walk confidently toward camera as the stage lights hit.",
    "2 seconds to end: camera pushes in to a medium close-up, chest up. " + lipSyncBlock(lyric),
    "",
    audioLine,
    cleanFrame(),
  ].join("\n");
}

export function buildGrokBotPrompt(fields) {
  const outfit = outfitLabel(fields);
  const stage = stageLabel(fields);
  const song = songLabel(fields);
  const lyric = String(fields.lyricLine ?? "").trim();
  const start = String(fields.clipStart ?? "").trim();
  const end = String(fields.clipEnd ?? "").trim();

  const lines = [
    "You are my lip sync music video director. I will give you a reference photo of the singer, a song title, and lyrics with timestamps.",
    "",
    "Song: " + song,
    "Outfit and look to keep in every clip: " + outfit,
    "Stage style: " + stage,
    "",
    "For each lyric line I give you, output:",
    "1. Clip number and timestamp range",
    "2. The exact lyric for that clip, one line only, 4 to 8 seconds maximum",
    "3. One paste-ready Grok Imagine image-to-video prompt",
    "4. One paste-ready Muse video prompt",
    "5. Camera direction: entrance wide shot first, then push in to medium close-up before the first word",
    "6. Lip sync direction: mouth closed before the first word, opens on the first syllable, syllable by syllable mouth movement, natural pauses, face centered, mouth never covered, no profile turn during the lyric",
    "7. Identity lock repeated in every prompt: same person as the reference photo, exact face unchanged, same hair, same outfit",
    "",
    "Do not combine two lyric lines into one clip. Do not add subtitles or on-screen text. Keep every prompt copy-paste ready in its own code block.",
  ];

  if (lyric) {
    lines.push(
      "",
      "Current clip to write first:",
      "Timestamp: " + (start || "?") + "s to " + (end || "?") + "s",
      "Lyric: " + quoted(lyric)
    );
  } else {
    lines.push("", "Start by asking me for the first lyric line and its timestamp if I have not given it.");
  }

  return lines.join("\n");
}

export function buildAllPrompts(fields) {
  return {
    grokImagine: buildGrokImaginePrompt(fields),
    muse: buildMusePrompt(fields),
    grokBot: buildGrokBotPrompt(fields),
  };
}
