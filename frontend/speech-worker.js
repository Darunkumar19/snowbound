// Speech to text on this device: Whisper (tiny, fine-tuned for Hindi) running in the browser
// through transformers.js (WebAssembly). The audio never leaves the browser; only the text is sent.
// Model: ARTPARK-IISc/whisper-tiny-vaani-hindi (Apache-2.0), ONNX conversion pinned to one commit.
// The first use downloads about 120 MB; the browser caches it for later visits.
import { pipeline, env } from "https://cdn.jsdelivr.net/npm/@huggingface/transformers@4.3.2";

const MODEL = "astronova001/whisper-tiny-hindi-ONNX";
const REVISION = "f354b8ea9dae180dd2d08f8e74b6dbb1abfb01f5";
env.allowLocalModels = false;

let asr = null;
function load() {
  if (!asr) {
    const files = {};
    asr = pipeline("automatic-speech-recognition", MODEL, {
      revision: REVISION,
      dtype: "q8",
      device: "wasm",
      progress_callback: (p) => {
        if (p.status !== "progress" || !p.total) return;
        files[p.file] = [p.loaded, p.total];
        const [loaded, total] = Object.values(files).reduce((a, [l, t]) => [a[0] + l, a[1] + t], [0, 0]);
        self.postMessage({ type: "progress", loaded, total });
      },
    }).catch((err) => { asr = null; throw err; });
  }
  return asr;
}

self.onmessage = async ({ data }) => {
  try {
    if (data.type === "load") {
      await load();
      self.postMessage({ type: "ready" });
    } else if (data.type === "transcribe") {
      const run = await load();
      self.postMessage({ type: "ready" });
      const out = await run(data.audio, { language: "hindi", task: "transcribe" });
      self.postMessage({ type: "text", id: data.id, text: (out.text || "").trim() });
    }
  } catch (err) {
    self.postMessage({ type: "error", id: data.id, message: String(err && err.message || err).slice(0, 200) });
  }
};
