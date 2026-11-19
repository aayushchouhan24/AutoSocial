// Batch-render motion overlays for one video: node render.mjs job.json
// job.json: {"items": [{"id": "LowerThird", "props": {...}, "out": "/abs/path.mov"}, ...]}
// Bundles once, then renders each overlay (transparent ProRes 4444). Prints {"done": [...], "failed": [...]}.
import { bundle } from "@remotion/bundler";
import { renderMedia, selectComposition } from "@remotion/renderer";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const job = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const serveUrl = await bundle({ entryPoint: path.join(here, "src/index.ts"), publicDir: path.join(here, "public") });
const done = [], failed = [];
for (const it of job.items) {
  try {
    const composition = await selectComposition({ serveUrl, id: it.id, inputProps: it.props });
    await renderMedia({
      composition, serveUrl, inputProps: it.props, outputLocation: it.out,
      codec: "prores", proResProfile: "4444", imageFormat: "png", pixelFormat: "yuva444p10le",
      concurrency: job.concurrency ?? 4, chromiumOptions: { gl: process.env.MOTION_GL || "swangle" },   // angle-egl on the server = GPU
    });
    done.push(it.out);
  } catch (e) {
    failed.push({ out: it.out, error: String(e).slice(0, 300) });
  }
}
console.log(JSON.stringify({ done, failed }));
