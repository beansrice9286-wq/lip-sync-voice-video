import { requestVideoGeneration } from "./generation.js";
import {
  DEFAULTS,
  STORAGE_KEY,
  buildAllPrompts,
  parseSeconds,
  validateClip,
} from "./prompts.js";

const els = {
  photoInput: document.querySelector("#photo-input"),
  photoPreview: document.querySelector("#photo-preview"),
  photoEmpty: document.querySelector("#photo-empty"),
  audioInput: document.querySelector("#audio-input"),
  audio: document.querySelector("#audio-player"),
  audioMeta: document.querySelector("#audio-meta"),
  markStart: document.querySelector("#mark-start"),
  markEnd: document.querySelector("#mark-end"),
  songTitle: document.querySelector("#song-title"),
  lyricLine: document.querySelector("#lyric-line"),
  clipStart: document.querySelector("#clip-start"),
  clipEnd: document.querySelector("#clip-end"),
  outfit: document.querySelector("#outfit"),
  stageStyle: document.querySelector("#stage-style"),
  clipStatus: document.querySelector("#clip-status"),
  generate: document.querySelector("#generate"),
  promptGrok: document.querySelector("#prompt-grok"),
  promptMuse: document.querySelector("#prompt-muse"),
  promptBot: document.querySelector("#prompt-bot"),
  mockGenerate: document.querySelector("#mock-generate"),
  mockStatus: document.querySelector("#mock-status"),
  videoInput: document.querySelector("#video-input"),
  video: document.querySelector("#video-player"),
  syncPlay: document.querySelector("#sync-play"),
  syncPause: document.querySelector("#sync-pause"),
  offset: document.querySelector("#offset"),
  offsetValue: document.querySelector("#offset-value"),
  syncStatus: document.querySelector("#sync-status"),
};

const state = {
  photoUrl: "",
  audioUrl: "",
  videoUrl: "",
  prompts: null,
  syncing: false,
  raf: 0,
};

function museAudio() {
  const checked = document.querySelector('input[name="muse-audio"]:checked');
  return checked ? checked.value : DEFAULTS.museAudio;
}

function readFields() {
  return {
    songTitle: els.songTitle.value,
    lyricLine: els.lyricLine.value,
    clipStart: els.clipStart.value,
    clipEnd: els.clipEnd.value,
    outfit: els.outfit.value,
    stageStyle: els.stageStyle.value,
    museAudio: museAudio(),
    offsetMs: Number(els.offset.value),
  };
}

function saveFields() {
  const fields = readFields();
  localStorage.setItem(
    STORAGE_KEY,
    JSON.stringify({
      songTitle: fields.songTitle,
      lyricLine: fields.lyricLine,
      clipStart: fields.clipStart,
      clipEnd: fields.clipEnd,
      outfit: fields.outfit,
      stageStyle: fields.stageStyle,
      museAudio: fields.museAudio,
      offsetMs: fields.offsetMs,
    })
  );
}

function loadFields() {
  let saved = {};
  try {
    saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}") || {};
  } catch {
    saved = {};
  }
  const fields = { ...DEFAULTS, ...saved };
  els.songTitle.value = fields.songTitle;
  els.lyricLine.value = fields.lyricLine;
  els.clipStart.value = fields.clipStart;
  els.clipEnd.value = fields.clipEnd;
  els.outfit.value = fields.outfit;
  els.stageStyle.value = fields.stageStyle;
  const mode = fields.museAudio === "sung" ? "sung" : "silent";
  const radio = document.querySelector('input[name="muse-audio"][value="' + mode + '"]');
  if (radio) radio.checked = true;
  const offset = Number(fields.offsetMs);
  els.offset.value = String(Number.isFinite(offset) ? Math.min(1000, Math.max(-1000, offset)) : 0);
  renderOffset();
}

function renderOffset() {
  const ms = Number(els.offset.value);
  const sign = ms > 0 ? "+" : "";
  els.offsetValue.textContent = sign + ms + " ms";
}

function setStatus(node, text, kind) {
  node.textContent = text;
  node.classList.remove("bad", "warn", "ok");
  if (kind) node.classList.add(kind);
}

function showClipStatus() {
  const check = validateClip(readFields());
  if (check.errors.length) {
    setStatus(els.clipStatus, check.errors.join(" "), "bad");
    return check;
  }
  if (check.warnings.length) {
    setStatus(els.clipStatus, check.warnings.join(" "), "warn");
    return check;
  }
  setStatus(
    els.clipStatus,
    "Clip length " + check.duration.toFixed(2) + " seconds.",
    "ok"
  );
  return check;
}

function revoke(url) {
  if (url) URL.revokeObjectURL(url);
}

function bindPhoto() {
  els.photoInput.addEventListener("change", () => {
    const file = els.photoInput.files && els.photoInput.files[0];
    revoke(state.photoUrl);
    state.photoUrl = "";
    if (!file) {
      els.photoPreview.hidden = true;
      els.photoPreview.removeAttribute("src");
      els.photoEmpty.hidden = false;
      return;
    }
    state.photoUrl = URL.createObjectURL(file);
    els.photoPreview.src = state.photoUrl;
    els.photoPreview.hidden = false;
    els.photoEmpty.hidden = true;
  });
}

function bindAudio() {
  els.audioInput.addEventListener("change", () => {
    const file = els.audioInput.files && els.audioInput.files[0];
    revoke(state.audioUrl);
    state.audioUrl = "";
    els.audio.removeAttribute("src");
    if (!file) {
      els.audioMeta.textContent = "Upload the song, then set the clip window from the playhead.";
      return;
    }
    state.audioUrl = URL.createObjectURL(file);
    els.audio.src = state.audioUrl;
    els.audioMeta.textContent = file.name;
  });

  els.audio.addEventListener("loadedmetadata", () => {
    if (Number.isFinite(els.audio.duration)) {
      els.audioMeta.textContent =
        (els.audioInput.files && els.audioInput.files[0] ? els.audioInput.files[0].name + " · " : "") +
        els.audio.duration.toFixed(2) +
        "s";
    }
  });

  els.markStart.addEventListener("click", () => {
    els.clipStart.value = els.audio.currentTime.toFixed(2);
    saveFields();
    showClipStatus();
  });

  els.markEnd.addEventListener("click", () => {
    els.clipEnd.value = els.audio.currentTime.toFixed(2);
    saveFields();
    showClipStatus();
  });
}

function renderPrompts(prompts) {
  els.promptGrok.textContent = prompts.grokImagine;
  els.promptMuse.textContent = prompts.muse;
  els.promptBot.textContent = prompts.grokBot;
}

function generatePrompts() {
  const check = showClipStatus();
  if (check.errors.length) {
    state.prompts = null;
    renderPrompts({ grokImagine: "", muse: "", grokBot: "" });
    return;
  }
  state.prompts = buildAllPrompts(readFields());
  renderPrompts(state.prompts);
  saveFields();
}

async function copyPrompt(which) {
  const map = {
    grok: els.promptGrok,
    muse: els.promptMuse,
    bot: els.promptBot,
  };
  const node = map[which];
  const text = node ? node.textContent.trim() : "";
  if (!text) {
    setStatus(els.clipStatus, "Generate prompts before copying.", "bad");
    return;
  }
  try {
    await navigator.clipboard.writeText(text);
    setStatus(els.clipStatus, "Copied.", "ok");
  } catch {
    const range = document.createRange();
    range.selectNodeContents(node);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    setStatus(els.clipStatus, "Select the prompt and copy it.", "warn");
  }
}

function clipBounds() {
  const start = parseSeconds(els.clipStart.value);
  const end = parseSeconds(els.clipEnd.value);
  return {
    start: Number.isFinite(start) ? start : 0,
    end: Number.isFinite(end) ? end : 0,
  };
}

function songTimeForVideo(videoTime) {
  const { start } = clipBounds();
  const offsetSec = Number(els.offset.value) / 1000;
  return start + videoTime - offsetSec;
}

function stopSyncLoop() {
  state.syncing = false;
  if (state.raf) cancelAnimationFrame(state.raf);
  state.raf = 0;
}

function tickSync() {
  if (!state.syncing) return;
  const { start, end } = clipBounds();
  const videoTime = els.video.currentTime;
  const target = songTimeForVideo(videoTime);

  if (!els.audio.src) {
    els.syncStatus.textContent = "Upload the song audio to play it with the video.";
  } else if (target < start - 0.02) {
    if (!els.audio.paused) els.audio.pause();
  } else if (end > start && target >= end) {
    els.audio.pause();
    els.video.pause();
    stopSyncLoop();
    els.syncStatus.textContent = "Reached the end of the clip window.";
    return;
  } else {
    const clamped = Math.max(0, target);
    if (Math.abs(els.audio.currentTime - clamped) > 0.08) {
      els.audio.currentTime = clamped;
    }
    if (els.audio.paused) {
      els.audio.play().catch(() => {
        els.syncStatus.textContent = "Press play again so the browser can start the song.";
      });
    }
  }

  if (els.video.ended) {
    els.audio.pause();
    stopSyncLoop();
    els.syncStatus.textContent = "Video ended.";
    return;
  }

  state.raf = requestAnimationFrame(tickSync);
}

async function playTogether() {
  if (!els.video.src) {
    els.syncStatus.textContent = "Upload the generated video first.";
    return;
  }
  if (!els.audio.src) {
    els.syncStatus.textContent = "Upload the song audio first.";
    return;
  }

  stopSyncLoop();
  els.video.muted = true;
  els.video.currentTime = 0;
  const startTarget = songTimeForVideo(0);
  if (startTarget >= 0) els.audio.currentTime = startTarget;

  state.syncing = true;
  els.syncStatus.textContent = "Playing. Offset " + els.offsetValue.textContent + ".";
  try {
    await els.video.play();
    if (startTarget >= clipBounds().start - 0.02) await els.audio.play();
    tickSync();
  } catch {
    stopSyncLoop();
    els.syncStatus.textContent = "Playback was blocked. Tap Play together again.";
  }
}

function pauseTogether() {
  stopSyncLoop();
  els.video.pause();
  els.audio.pause();
  els.syncStatus.textContent = "Paused. Offset " + els.offsetValue.textContent + ".";
}

function bindSync() {
  els.videoInput.addEventListener("change", () => {
    const file = els.videoInput.files && els.videoInput.files[0];
    pauseTogether();
    revoke(state.videoUrl);
    state.videoUrl = "";
    els.video.removeAttribute("src");
    if (!file) return;
    state.videoUrl = URL.createObjectURL(file);
    els.video.src = state.videoUrl;
    els.video.muted = true;
    els.syncStatus.textContent = file.name;
  });

  els.syncPlay.addEventListener("click", () => {
    playTogether();
  });
  els.syncPause.addEventListener("click", () => {
    pauseTogether();
  });
  els.offset.addEventListener("input", () => {
    renderOffset();
    saveFields();
    if (state.syncing) {
      els.syncStatus.textContent = "Playing. Offset " + els.offsetValue.textContent + ".";
    }
  });
}

function bindForm() {
  const fields = [
    els.songTitle,
    els.lyricLine,
    els.clipStart,
    els.clipEnd,
    els.outfit,
    els.stageStyle,
  ];
  for (const field of fields) {
    field.addEventListener("input", () => {
      saveFields();
      showClipStatus();
    });
  }
  for (const radio of document.querySelectorAll('input[name="muse-audio"]')) {
    radio.addEventListener("change", () => {
      saveFields();
    });
  }
  els.generate.addEventListener("click", generatePrompts);
  for (const button of document.querySelectorAll(".copy")) {
    button.addEventListener("click", () => {
      copyPrompt(button.getAttribute("data-copy"));
    });
  }
  els.mockGenerate.addEventListener("click", async () => {
    const prompt = state.prompts ? state.prompts.grokImagine : "";
    const result = await requestVideoGeneration(prompt);
    els.mockStatus.textContent = result.message;
  });
}

loadFields();
bindPhoto();
bindAudio();
bindForm();
bindSync();
showClipStatus();
