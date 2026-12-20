/**
 * Placeholder generation service.
 *
 * TODO: when a video generation API is available, call it from a server route
 * that reads the key from the environment. Never put an API key in frontend code.
 * This mock keeps the prompt builder usable with no key.
 */

export async function requestVideoGeneration(prompt) {
  const text = String(prompt ?? "").trim();
  if (!text) {
    return {
      status: "mock",
      ok: false,
      message: "Generate a prompt first. Nothing was sent to a video API.",
    };
  }

  return {
    status: "mock",
    ok: true,
    message:
      "No generation API is configured, so this is a mock result. Copy the prompt into Grok Imagine or Muse, then upload the finished video in Sync Preview.",
  };
}
