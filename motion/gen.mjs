// Render AI-written scenes (Editor "generated" shots): node gen.mjs job.json
// job.json: {"dir": "src/gen/<job>", "public": "/abs/public", "width": 1920, "height": 1080, "fps": 30,
//            "concurrency": 4, "scenes": [{"id": "S0", "seconds": 5.2, "out": "/abs/S0.mp4"}]}
// Each scene is <dir>/<id>.tsx exporting `default` (a React component). A scene with a syntax error, or one
// that breaks the bundle or the render, is reported in "failed" with the error, and the others still render.
// While rendering, prints progress lines {"progress": id, "n": k, "of": total, "frames": done, "total": frames}.
// Prints {"done": [ids], "failed": [{"id", "error"}]} at the end.
import { bundle } from "@remotion/bundler";
import { renderMedia, selectComposition } from "@remotion/renderer";
import { transform } from "esbuild";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const job = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const dir = path.resolve(here, job.dir);
// own entry + bundle per job file, so two renders of one scene folder (main GPU + worker) never collide
const tag = path.basename(process.argv[2], ".json");
const done = [], failed = [];
const fail = (id, e) => failed.push({ id, error: String(e?.message ?? e).replace(/\x1b\[[0-9;]*m/g, "").slice(0, 1500) });

// 1) syntax check each scene on its own
let ok = [];
for (const s of job.scenes) {
  try {
    await transform(fs.readFileSync(path.join(dir, `${s.id}.tsx`), "utf8"), { loader: "tsx", jsx: "automatic" });
    ok.push(s);
  } catch (e) { fail(s.id, e); }
}

// 2) one bundle for all scenes; if it breaks, find the scenes that break it
const entry = (scenes) => {
  const f = path.join(dir, `index_${tag}.tsx`);
  fs.writeFileSync(f, `import React from "react";
import { Composition, registerRoot } from "remotion";
${scenes.map(s => `import ${s.id} from "./${s.id}";`).join("\n")}
const Root = () => <>
${scenes.map(s => `  <Composition id="${s.id}" component={${s.id}} fps={${job.fps}} width={${job.width}} height={${job.height}} durationInFrames={${Math.max(1, Math.round(s.seconds * job.fps))}} />`).join("\n")}
</>;
registerRoot(Root);
`);
  return f;
};
const pack = (scenes) => bundle({ entryPoint: entry(scenes), publicDir: job.public, outDir: path.join(dir, `_bundle_${tag}`) });
let serveUrl = null;
if (ok.length) {
  try { serveUrl = await pack(ok); } catch (e) {
    const good = [];
    for (const s of ok) {
      try { await pack([s]); good.push(s); } catch (e2) { fail(s.id, e2); }
    }
    ok = good;
    serveUrl = ok.length ? await pack(ok) : null;
  }
}

// 3) render each scene (muted H.264; audio is added later by the editor). The file is re-encoded by the editor
//    anyway, so encode it the cheapest way (ultrafast, high quality) and spend the CPU on drawing frames
const todo = serveUrl ? ok : [];
for (const [n, s] of todo.entries()) {
  try {
    const composition = await selectComposition({ serveUrl, id: s.id, inputProps: {} });
    let last = -1;
    await renderMedia({
      onProgress: ({ renderedFrames }) => {
        if (renderedFrames - last >= 15 || renderedFrames === composition.durationInFrames) {
          last = renderedFrames;
          console.log(JSON.stringify({ progress: s.id, n: n + 1, of: todo.length, frames: renderedFrames, total: composition.durationInFrames }));
        }
      },
      composition, serveUrl, inputProps: {}, outputLocation: s.out, codec: "h264", crf: 16, x264Preset: "ultrafast", muted: true,
      imageFormat: "jpeg", jpegQuality: 92, pixelFormat: "yuv420p", concurrency: job.concurrency ?? 4,
      timeoutInMilliseconds: 120000, chromiumOptions: { gl: process.env.MOTION_GL || "swangle" },
    });
    done.push(s.id);
  } catch (e) { fail(s.id, e); }
}
console.log(JSON.stringify({ done, failed }));
